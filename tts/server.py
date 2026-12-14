"""Голос комментаторов с интонацией: Chatterbox-Turbo на видеокарте.

POST /say {"text": ..., "voice": "norman"} → ogg (vorbis), длина в заголовке X-Ms.
Голос — клон по образцу ref/<voice>.wav (снят с их прежнего голоса в Kokoro).
Интонацию задают метки в тексте: стиль в начале реплики ([happy], [surprised],
[sarcastic], [angry], [fear]) и звуки по месту ([laugh], [chuckle], [sigh],
[gasp]); какие метки ставить — решает арена (banter.EMO_TAG и будка).
GET /health — 200, когда модель на карте и прогрета.

Русская дорожка эфира: {"text", "voice": "ru_norman", "lang": "ru", "emo": "joy"} —
Silero v4 (/models/silero/v4_ru.pt, 40 МБ; голоса SILERO_VOICE, эмоция — темп и
высота SSML): реплика за ~0.1 с. Многоязычный Chatterbox (TTS_RU=multilingual,
веса в /models/mtl — fetch-models.sh mtl, голоса по образцам ref/ru/<имя>.wav,
чтецы LibriVox) звучит живее, но на этой карте медленнее реального времени
(RTF ~1.1, замер 24.09) и путает слова — для эфира выключен, пока его декодер не
ускорен, как у Turbo (fast_t3). Меток стиля он не знает: эмоция — exaggeration и
cfg_weight (EMO_RU), сбой — скажет Silero. Нет ни того ни другого — русская
реплика получает 404, и эфир идёт субтитрами.

Одна реплика за раз на модель (замок у каждой): английская реплика не ждёт,
пока договорится долгая русская, — карта делится между ними, а не стоит в очереди.
"""
import html
import io
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from chatterbox.tts_turbo import ChatterboxTurboTTS

import fast_t3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tts")

REF = Path(__file__).with_name("ref")
MTL = Path("/models/mtl")
MTL_T3 = MTL / "t3_mtl23ls_v2.safetensors"
MTL_T3_SIZE = 2143989752  # недокачанный файл не грузим: сервис жив и без русского
TARGET_DBFS = -21.5
MAX_CHARS = 600  # у будки ~40 слов; длиннее — ошибка вызывающего, скажет Kokoro
# Подача русского голоса по эмоции реплики: exaggeration — насколько ярко, cfg_weight —
# насколько держаться образца (ниже — живее и быстрее темп).
SILERO = Path("/models/silero/v4_ru.pt")
SILERO_VOICE = {"ru_norman": "aidar", "ru_kara": "xenia"}
SILERO_EMO = {"joy": ("fast", "high"), "shock": ("fast", "high"), "angry": ("fast", "medium"),
              "nervous": ("fast", "medium"), "happy": ("medium", "high"), "smug": ("medium", "low"),
              "bored": ("medium", "low"), "sad": ("medium", "low")}
EMO_RU = {"joy": (0.8, 0.35), "shock": (0.85, 0.35), "angry": (0.75, 0.4), "nervous": (0.7, 0.4),
          "happy": (0.65, 0.45), "smug": (0.55, 0.5), "think": (0.45, 0.5), "bored": (0.35, 0.55),
          "sad": (0.4, 0.5), "": (0.5, 0.5)}

model = ChatterboxTurboTTS.from_local("/models/turbo", device="cuda")
fast_t3.install(model)  # шаг декодера CUDA-графом: реплика в ~3 раза быстрее
conds = {}
for wav in sorted(REF.glob("*.wav")):
    model.prepare_conditionals(str(wav))
    conds[wav.stem] = model.conds
lock = threading.Lock()

mtl, mtl_conds = None, {}
lock_ru = threading.Lock()
if os.environ.get("TTS_RU") == "multilingual":
    if MTL_T3.exists() and MTL_T3.stat().st_size == MTL_T3_SIZE and (MTL / "s3gen.pt").exists():
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        mtl = ChatterboxMultilingualTTS.from_local(MTL, device="cuda")
        for wav in sorted((REF / "ru").glob("*.wav")):
            mtl.prepare_conditionals(str(wav), exaggeration=0.5)
            mtl_conds[f"ru_{wav.stem}"] = mtl.conds
    else:
        log.warning("TTS_RU=multilingual, but no weights in %s: russian voice from silero", MTL)
silero = None
if SILERO.exists():
    silero = torch.package.PackageImporter(str(SILERO)).load_pickle("tts_models", "model")
    silero.to(torch.device("cuda"))
ru_voices = set(mtl_conds) | (set(SILERO_VOICE) if silero else set())


def level(x: np.ndarray) -> np.ndarray:
    """Громкость как у прежнего Kokoro (~−21.5 dBFS): Chatterbox тише на ~5 дБ, а /tv
    сводит голос с музыкой одним микшером. Пики не выше −1 дБ."""
    rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
    if rms < 1e-5:
        return x
    gain = min(10 ** ((TARGET_DBFS - 20 * np.log10(rms)) / 20), 0.89 / float(np.abs(x).max()))
    return (x * gain).astype(np.float32)


def synth(text: str, voice: str) -> tuple[bytes, int]:
    with lock, torch.inference_mode():
        model.conds = conds[voice]
        wav = model.generate(text)
    return ogg(wav, model.sr)


def synth_ru(text: str, voice: str, emo: str) -> tuple[bytes, int]:
    with lock_ru, torch.inference_mode():
        if voice in mtl_conds:
            ex, cfg = EMO_RU.get(emo, EMO_RU[""])
            try:
                mtl.conds = mtl_conds[voice]
                return ogg(mtl.generate(text, language_id="ru", exaggeration=ex, cfg_weight=cfg), mtl.sr)
            except Exception as e:  # noqa: BLE001 — скажет Silero
                if not silero:
                    raise
                log.warning("multilingual failed, silero instead: %s", e)
        rate, pitch = SILERO_EMO.get(emo, ("medium", "medium"))
        ssml = f"<speak><prosody rate='{rate}' pitch='{pitch}'>{html.escape(text)}</prosody></speak>"
        wav = silero.apply_tts(ssml_text=ssml, speaker=SILERO_VOICE[voice], sample_rate=48000,
                               put_accent=True, put_yo=True)
        return ogg(wav, 48000)


def ogg(wav: torch.Tensor, sr: int) -> tuple[bytes, int]:
    samples = level(wav.squeeze().cpu().numpy())
    buf = io.BytesIO()
    sf.write(buf, samples, sr, format="OGG", subtype="VORBIS")
    return buf.getvalue(), int(len(samples) / sr * 1000)


t = time.time()
for v in conds:
    synth("Warming up the booth.", v)
for v in ru_voices:
    synth_ru("Разминаемся перед эфиром.", v, "")
log.info("ready: voices %s, ru %s (%s), warm-up %.1fs, vram %.1f GB", list(conds), sorted(ru_voices),
         "multilingual" if mtl_conds else "silero" if silero else "none", time.time() - t,
         torch.cuda.max_memory_allocated() / 2**30)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def reply(self, code: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.reply(200, json.dumps({"voices": list(conds) + sorted(ru_voices)}).encode(), "application/json")
        else:
            self.reply(404, b"", "text/plain")

    def do_POST(self) -> None:
        if self.path != "/say":
            return self.reply(404, b"", "text/plain")
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            text, voice = str(req["text"]).strip(), str(req["voice"])
            lang, emo = str(req.get("lang") or "en"), str(req.get("emo") or "")
            if lang == "ru" and voice not in ru_voices:
                return self.reply(404, b"no russian voice", "text/plain")  # весов нет — реплика уйдёт субтитром
            if not text or len(text) > MAX_CHARS or voice not in (ru_voices if lang == "ru" else conds):
                raise ValueError(f"bad text or voice {voice!r}")
        except (ValueError, KeyError, TypeError) as e:
            return self.reply(400, str(e).encode(), "text/plain")
        t = time.time()
        try:
            audio, ms = synth_ru(text, voice, emo) if lang == "ru" else synth(text, voice)
        except Exception as e:  # noqa: BLE001 — арена тогда говорит голосом Kokoro
            log.warning("synth failed: %s", e)
            return self.reply(500, str(e).encode(), "text/plain")
        log.info("%s %dms audio in %.2fs: %s", voice, ms, time.time() - t, text[:80])
        self.reply(200, audio, "audio/ogg", {"X-Ms": str(ms)})


ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
