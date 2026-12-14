#!/usr/bin/env python3
"""Эфир по ссылке: страница с плеером и HLS из MediaMTX того же контейнера.

  /             страница просмотра (live.html; язык — TV_LANG)
  /hls/<файл>   плейлисты и сегменты HLS (MediaMTX, 127.0.0.1:8888/<путь>/)
  /poster.jpg   кадр эфира для превью ссылки, снимается раз в 5 минут, пока эфир идёт
  /api/status   идёт ли эфир, сколько смотрят ссылку, куда ретранслируем; при
                постоянном эфире — и что в нём слышно и видно (поле air)
  /healthz      MediaMTX жив; при постоянном эфире — и поток идёт

Первый же запрос плейлиста будит захват (runOnDemand в MediaMTX), поэтому
страница сначала пишет «запускаем эфир» и терпеливо переспрашивает.

Поле air — слушатель эфира: при постоянном эфире два ffmpeg непрерывно читают
выход MediaMTX (ровно то, что уходит площадкам) — звук и ключевые кадры, — а
здесь из них сводка: когда последний раз звучал голос, громкость, яркость и
движение кадра. Судит сторож моста (`app/health.py`, проба раз в 30 с).
"""
import array
import collections
import json
import math
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.environ.get("MTX_PATH", "tv")
HLS = f"http://127.0.0.1:8888/{PATH}/"
API = "http://127.0.0.1:9997/v3"
LANG = "ru" if os.environ.get("TV_LANG", "en").startswith("ru") else "en"
ALWAYS = os.environ.get("TV_ALWAYS") == "1"
PLATFORMS = [name for name, env in (("YouTube", "YOUTUBE_STREAM_KEY"), ("Twitch", "TWITCH_STREAM_KEY"),
                                    ("Kick", "KICK_STREAM_KEY")) if os.environ.get(env)]
POSTER = "/tmp/poster.jpg"
STARTED = time.time()

viewers: dict[str, float] = {}           # адрес зрителя -> когда последний раз брал плейлист
viewers_lock = threading.Lock()


TEXT = {
    "en": {"title": "AI Poker Night — Live",
           "about": "Six AI players, two AI commentators, a live Texas hold'em tournament. Watch with sound.",
           "starting": "Starting the broadcast…", "tap": "Tap for sound",
           "offline": "The broadcast dropped — reconnecting…",
           "nohls": "This browser can't play the stream."},
    "ru": {"title": "Покерная ночь ИИ — эфир",
           "about": "Шесть ИИ-игроков, два ИИ-комментатора, живой турнир по холдему. Смотреть со звуком.",
           "starting": "Запускаем эфир…", "tap": "Включить звук",
           "offline": "Эфир прервался — переподключаемся…",
           "nohls": "Этот браузер не умеет играть эфир."},
}


def page(host: str) -> bytes:
    with open(os.path.join(HERE, "live.html"), encoding="utf-8") as f:
        html = f.read()
    text = TEXT[LANG]
    fill = {"lang": LANG, "origin": f"https://{host}" if host else "", "strings": json.dumps(text, ensure_ascii=False)}
    fill.update({k: v.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;") for k, v in text.items()})
    for k, v in fill.items():
        html = html.replace("{{" + k + "}}", v)
    return html.encode()


def path_state() -> dict | None:
    """Состояние пути в MediaMTX; None — пути нет (никто не смотрит, захват спит)."""
    try:
        with urllib.request.urlopen(f"{API}/paths/get/{PATH}", timeout=3) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


# MediaMTX выдаёт каждому зрителю свою сессию и вписывает её в адреса сегментов —
# тогда у каждого свой URL и Cloudflare не может раздавать один сегмент всем.
# Поэтому к MediaMTX ходим как CDN (hlsCDNSecret): одна общая сессия, адреса чистые.
CDN_AUTH = {"Authorization": "Bearer " + os.environ.get("TV_CDN_SECRET", "")}


def upstream(name: str) -> tuple[int, bytes, str]:
    try:
        # Первый плейлист ждёт, пока проснётся захват (до ~40 с).
        with urllib.request.urlopen(urllib.request.Request(HLS + name, headers=CDN_AUTH), timeout=60) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "application/octet-stream")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "text/plain")
    except Exception:
        return 502, b"hls unavailable\n", "text/plain"


def watching() -> int:
    now = time.time()
    with viewers_lock:
        for ip in [ip for ip, t in viewers.items() if now - t > 30]:
            del viewers[ip]
        return len(viewers)


def poster_loop() -> None:
    while True:
        try:
            state = path_state()
            if state and state.get("ready"):
                subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                                "-rtsp_transport", "tcp", "-i", f"rtsp://127.0.0.1:8554/{PATH}",
                                "-frames:v", "1", "-q:v", "4", POSTER + ".tmp.jpg"],
                               timeout=30, check=True)
                os.replace(POSTER + ".tmp.jpg", POSTER)
                time.sleep(300)
                continue
        except Exception:
            pass
        time.sleep(20)


# ---- слушатель эфира ------------------------------------------------------ #
# Голос отличаем от музыки по громкости в полосе речи 300–3400 Гц: у музыки там
# −30…−45 dBFS (она басовая и приседает под голос), у реплики комментатора пики
# −15…−25 (замер эфира 26.09). Секунда с голосом — в ней хотя бы 5 кадров по 50 мс
# громче VOICE_DB; голос звучал — две такие секунды подряд: щелчок фишки или
# карты короче, и за голос его не считаем.
VOICE_DB = float(os.environ.get("TV_VOICE_DB", "-28"))
VOICE_FRAMES = 5
PAUSE = 20                                # паузу от стольких секунд считаем (для кабинета)
RATE, STEP = 8000, 400                    # 8 кГц, кадр 50 мс
WINDOW = 600                              # сводка «за 10 минут»
THUMB_W, THUMB_H = 160, 90
# Пиксель «изменился», если сдвинулся больше шума кодека; кадр «другой» —
# если таких хотя бы 0.1 % (бегущая строка и кольцо-таймер дают больше). Кадр
# пустой — почти чёрный или однотонный: у стола яркость 25–51, разброс от 16.
MOVE_LEVEL, MOVE_SHARE = 12, 0.001
BLANK_LUMA, BLANK_CONTRAST = 12, 6
RTSP = f"rtsp://127.0.0.1:8554/{PATH}"
# Левый канал — весь звук, правый — полоса речи. aformat после фильтров: ffmpeg 5.1
# (Debian 12) без него не сводит каналы в amerge.
MONO = "aformat=sample_fmts=s16:sample_rates=8000:channel_layouts=mono"
AUDIO_FILTER = (f"[0:a:0]aresample=8000,{MONO},asplit[f][s];[s]highpass=f=300,lowpass=f=3400,{MONO}[b];"
                "[f][b]amerge=inputs=2,aformat=sample_fmts=s16:channel_layouts=stereo[out]")

air_lock = threading.Lock()
ear = {"since": None, "at": None, "voice_at": None, "pauses": 0, "loud": collections.deque(maxlen=10),
       "secs": collections.deque(maxlen=WINDOW)}
eye = {"since": None, "at": None, "luma": None, "contrast": None, "changed_at": None,
       "blank_at": None, "prev": None}


def _db(squares: float, n: int) -> float:
    return 10 * math.log10(squares / n / 32768 ** 2 + 1e-10)


def hear_second(chunk: bytes, now: float) -> None:
    """Одна секунда звука: левый канал — весь звук, правый — полоса речи."""
    pcm = array.array("h", chunk)
    full, band = pcm[0::2], pcm[1::2]
    loud = _db(sum(x * x for x in full), len(full))
    voiced = sum(1 for i in range(0, len(band), STEP)
                 if _db(sum(x * x for x in band[i:i + STEP]), STEP) > VOICE_DB) >= VOICE_FRAMES
    with air_lock:
        secs = ear["secs"]
        if voiced and secs and secs[-1][1]:
            # Заговорили после паузы — в счётчик (растёт с запуска; кабинет берёт разницу).
            if ear["voice_at"] and now - ear["voice_at"] > PAUSE:
                ear["pauses"] += 1
            ear["voice_at"] = now
        secs.append((now, voiced))
        ear["loud"].append(loud)
        ear["at"] = now


def see_frame(frame: bytes, now: float) -> None:
    """Ключевой кадр 160×90 в оттенках серого (раз в 2 с)."""
    n = len(frame)
    luma = sum(frame) / n
    contrast = math.sqrt(max(sum(v * v for v in frame) / n - luma * luma, 0.0))
    with air_lock:
        prev = eye["prev"]
        if prev is None or len(prev) != n or \
                sum(1 for a, b in zip(frame, prev) if abs(a - b) > MOVE_LEVEL) > n * MOVE_SHARE:
            eye["changed_at"] = now
        blank = luma < BLANK_LUMA or contrast < BLANK_CONTRAST
        eye["blank_at"] = (eye["blank_at"] or now) if blank else None
        eye.update(prev=frame, luma=luma, contrast=contrast, at=now)


def _watch(args: list[str], size: int, take, state: dict) -> None:
    """Держит один ffmpeg на выходе MediaMTX и кормит `take` кусками по `size` байт."""
    while True:
        try:
            if not (path_state() or {}).get("ready"):
                time.sleep(10)
                continue
            proc = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *args],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            with air_lock:
                state["since"] = state["since"] or time.time()
            try:
                while True:
                    chunk = proc.stdout.read(size)
                    if len(chunk) < size:
                        break
                    take(chunk, time.time())
            finally:
                proc.kill()
                proc.wait()
        except Exception:
            pass
        time.sleep(5)


def listen_loop() -> None:
    _watch(["-rtsp_transport", "tcp", "-i", RTSP, "-vn", "-filter_complex", AUDIO_FILTER,
            "-map", "[out]", "-f", "s16le", "pipe:1"], RATE * 2 * 2, hear_second, ear)


def look_loop() -> None:
    _watch(["-skip_frame", "nokey", "-rtsp_transport", "tcp", "-i", RTSP, "-map", "0:v:0",
            "-vf", f"scale={THUMB_W}:{THUMB_H},format=gray", "-fps_mode", "passthrough",
            "-f", "rawvideo", "pipe:1"], THUMB_W * THUMB_H, see_frame, eye)


def air() -> dict | None:
    """Сводка слушателя для /api/status: секунды — от текущего момента назад."""
    now = time.time()
    ago = lambda t: round(now - t, 1) if t else None     # noqa: E731
    with air_lock:
        if not ear["since"] and not eye["since"]:
            return None
        secs = list(ear["secs"])
        # Самая длинная тишина за окно: промежуток между секундами голоса (секунда
        # с голосом в паре с соседней — как и voice_at).
        voiced = [t for i, (t, v) in enumerate(secs)
                  if v and ((i and secs[i - 1][1]) or (i + 1 < len(secs) and secs[i + 1][1]))]
        edges = [secs[0][0]] + voiced + [now] if secs else []
        quiet_max = max((b - a for a, b in zip(edges, edges[1:])), default=None)
        out = {
            "listening": ago(ear["since"]),
            "heard_ago": ago(ear["at"]),
            "sound_db": round(max(ear["loud"]), 1) if ear["loud"] else None,
            "voice_ago": ago(ear["voice_at"] or ear["since"]),
            "voice_heard": ear["voice_at"] is not None,
            "voice_share": round(len(voiced) / len(secs), 3) if secs else None,
            "quiet_max": round(quiet_max, 1) if quiet_max is not None else None,
            "window": round(now - secs[0][0]) if secs else 0,
            "pauses": ear["pauses"],
            "watching": ago(eye["since"]),
            "seen_ago": ago(eye["at"]),
            "luma": round(eye["luma"], 1) if eye["luma"] is not None else None,
            "contrast": round(eye["contrast"], 1) if eye["contrast"] is not None else None,
            "still_for": ago(eye["changed_at"]),
            "blank_for": ago(eye["blank_at"]) or 0.0,
        }
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "poker-tv"

    def log_message(self, fmt, *args):     # заходы считает дверь моста
        pass

    def send(self, code: int, body: bytes, ctype: str, cache: str = "no-cache") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
            return self.send(200, page(host.split(",")[0].strip()), "text/html; charset=utf-8")
        if path.startswith("/hls/"):
            return self.hls(self.path[len("/hls/"):])
        if path == "/poster.jpg" and os.path.exists(POSTER):
            with open(POSTER, "rb") as f:
                return self.send(200, f.read(), "image/jpeg", "public, max-age=300")
        if path == "/api/status":
            try:
                state = path_state()
            except Exception:
                return self.send(503, b'{"error":"mediamtx"}', "application/json")
            live = bool(state and state.get("ready"))
            body = {"live": live, "always": ALWAYS, "platforms": PLATFORMS, "watching": watching(),
                    "since": state.get("readyTime") if live else None, "lang": LANG, "air": air()}
            return self.send(200, json.dumps(body).encode(), "application/json")
        if path == "/healthz":
            try:
                state = path_state()
            except Exception:
                return self.send(503, b"mediamtx down\n", "text/plain")
            if ALWAYS and not (state and state.get("ready")) and time.time() - STARTED > 90:
                return self.send(503, b"no stream\n", "text/plain")
            return self.send(200, b"ok\n", "text/plain")
        return self.send(404, b"not found\n", "text/plain")

    def hls(self, rest: str) -> None:
        name = rest.split("?", 1)[0]
        if not name or "/" in name or ".." in name:
            return self.send(404, b"not found\n", "text/plain")
        if name.endswith(".m3u8"):
            ip = self.headers.get("CF-Connecting-IP") or self.client_address[0]
            with viewers_lock:
                viewers[ip] = time.time()
        code, body, ctype = upstream(name)
        if name == "hls.min.js":                        # плеер лежит в MediaMTX, эфир не будит
            return self.send(code, body, ctype, "public, max-age=86400" if code == 200 else "no-cache")
        # Сегменты с неповторимыми именами пусть держит Cloudflare: зрителей много,
        # а канал вверх у дома один. Плейлисты и ошибки — всегда свежие.
        cache = "public, max-age=120" if code == 200 and not name.endswith(".m3u8") else "no-cache"
        return self.send(code, body, ctype, cache)


def main() -> None:
    threading.Thread(target=poster_loop, daemon=True).start()
    # Только при постоянном эфире: у эфира по требованию слушатель был бы вечным
    # зрителем, и захват никогда бы не засыпал.
    if ALWAYS:
        threading.Thread(target=listen_loop, daemon=True).start()
        threading.Thread(target=look_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("TV_WEB_PORT", "8080"))), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
