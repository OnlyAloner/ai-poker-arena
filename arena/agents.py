"""Раннер арены: шесть персонажей-шаржей на звёзд покера, за каждого решает Jev.

Каждый ход: берём у покера, что видит персонаж (только свои карты), и задаём
Jev (TypeSafe через OpenRouter, typesafe/jev-1.13) вопрос-выбор «как сыграл бы
он сейчас» — с характером, манерой игры и описанием соперников в состоянии.
Ход выбираем по вероятностям Jev (чуть заострив их). Перед ходом персонаж
«думает» — от 2.5 до ~20 секунд, смотря насколько решение трудное и какой у
него темп (think_time в commentary.py).

Сами персонажи в эфире молчат. Их ход объясняет комментатор со стороны:
намерение хода (intent), карты и характер → фраза вроде «Moneytaker had
nothing left to lose, so he shoved» (explain в commentary.py).

Раннер же режиссёр трансляции: по снимку зрителя видит все карты и события
стола, и комментаторы говорят о больших моментах: Norman Chatt ведёт игру,
Kara Spott разбирает и откликается, иногда они переговариваются. Что именно
сказать, решает Claude (booth.py, по подписке): объяснение хода пишется, пока
персонаж думает, итог раздачи и отклики — по снимку, тишину добивает filler.py.
Шаблоны (commentary.py, banter.py, CAST) — запасной путь, если будка молчит.
Голоса — Chatterbox на видеокарте (сервис tts, интонация по эмоции и звуки
вроде [laugh]), запасной — Kokoro локально на процессоре; звук (ogg) уходит в
покер вместе с текстом, страница /tv играет его в порядке очереди и пишет субтитры.

Деньги: Jev стоит ~$0.00003 за ход. Потолок ARENA_DAY_USD и неприкосновенный
остаток ARENA_RESERVE_USD на счёте OpenRouter (с того же счёта живёт Jev моста)
оставлены — упёрлись, стол встаёт на паузу с объяснением на экране.

Окружение:
  POKER_URL              где покер (по умолчанию http://poker:8080)
  POKER_ARENA_KEY        ключ ручек /api/arena/*
  POKER_OPENROUTER_KEY   ключ OpenRouter (для Jev)
  ARENA_DAY_USD          потолок трат в сутки (UTC), по умолчанию 1
  ARENA_RESERVE_USD      ниже этого остатка на счёте не играем, по умолчанию 1.5
  ARENA_MIN_THINK        нижняя граница раздумий, секунд, по умолчанию 2
  ARENA_VOICE            0 — без озвучки
  ARENA_TTS_URL          сервис голоса с интонацией (tts/server.py); пусто — только Kokoro
  ARENA_DATA             куда писать траты и пульс, /data
  ARENA_BOOTH*           будка комментаторов на Claude — см. booth.py

Проверка без стола: python agents.py --probe (ход каждого персонажа, фраза
комментатора о нём и пробный звук обоих голосов в $ARENA_DATA/probe-caster.ogg и probe-cohost.ogg).
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import io
import json
import logging
import os
import random
import re
import sys
import time
from collections import deque
from pathlib import Path

import httpx

import hands
from banter import EMO_TAG, emotion, react, speed, untag
from booth import Booth
from characters import CAST, CAST_QUIPS, CASTER, CHARACTERS, COHOST
from commentary import explain, think_time, worth
from filler import Filler
from hands import draws
from lang import LANG, SHARED
from mood import Mood
from show import Show
from spirit import Spirit

log = logging.getLogger("arena")

POKER_URL = os.environ.get("POKER_URL", "http://poker:8080")
ARENA_KEY = os.environ.get("POKER_ARENA_KEY", "")
OR_KEY = os.environ.get("POKER_OPENROUTER_KEY", "")
DAY_USD = float(os.environ.get("ARENA_DAY_USD", "1"))
RESERVE_USD = float(os.environ.get("ARENA_RESERVE_USD", "1.5"))
MIN_THINK = float(os.environ.get("ARENA_MIN_THINK", "2"))
VOICE_ON = os.environ.get("ARENA_VOICE", "1") != "0"
DATA = Path(os.environ.get("ARENA_DATA", "/data"))
KOKORO_MODEL = os.environ.get("KOKORO_MODEL", "/models/kokoro.onnx")
KOKORO_VOICES = os.environ.get("KOKORO_VOICES", "/models/voices.bin")
TTS_THREADS = int(os.environ.get("TTS_THREADS", "12"))
TTS_URL = os.environ.get("ARENA_TTS_URL", "").rstrip("/")
TTS_TIMEOUT = 20.0   # самая длинная реплика (~40 слов) озвучивается за ~8 с
TTS_REST = 30.0      # сервис упал или опоздал — столько говорим голосом Kokoro

JEV_URL = "https://openrouter.ai/api/alpha/decisions"
JEV_MODEL = "typesafe/jev-1.13"
OR_URL = "https://openrouter.ai/api/v1"

POLL = 0.35
BALANCE_EVERY = 300     # как часто смотреть остаток на счёте, секунд
SHARPEN = 0.7           # вероятности Jev в степени 1/SHARPEN: чаще главный выбор, но не всегда
MAX_BACKLOG = 7.0       # дольше этого очередь речи не копим: необязательное молчит
HOLD_WRITING = 2.0      # олл-ин: пока будка пишет, стол ждёт ещё столько (и раннер продлевает)
CUT_LAG = 0.5           # карта раскрута выходит в эфир через столько (голос), и если тогда ещё говорят
LET_FINISH = 1.5        # не дольше этого — карта ждёт конца фразы, дольше — Norman перебивает вслух
BB = 100

CHARS = {c["key"]: c for c in CHARACTERS}
# Тильт персонажей (mood.py): строка для Jev, сдвиг ходов, лица и реплики на /tv.
MOOD = Mood(SHARED / "mood.json", CHARACTERS, BB)
MOOD_RESEND = 60       # как часто повторять настроение серверу (после его рестарта), секунд
# Настроение на турнир (spirit.py): разыгрывается в начале перерыва, двигает ходы, темп и тильт.
SPIRIT = Spirit(SHARED / "spirit.json", CHARACTERS)
MOOD.spirit = SPIRIT
BY_NAME = {c["name"]: c for c in CHARACTERS}
# Ход, который персонаж обдумывает (и сделан ли он), — для русской дорожки (dub.py): её
# комментатор пишет объяснение хода заранее, как и наш. Её эфир — в DATA/ru/air.json.
TURN_FILE = SHARED / "turn.json"
OTHER_AIR = DATA / "ru" / "air.json"
BOOTH_VOICE = {"n": CASTER, "k": COHOST}  # кто есть кто в ответе будки

# ------------------------------------------------------------------- карты

RANK_WORD = {"2": "deuce", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight",
             "9": "nine", "T": "ten", "J": "jack", "Q": "queen", "K": "king", "A": "ace"}
RANK_PLURAL = {"6": "sixes"}
RANK_ORDER = "23456789TJQKA"
SUIT_WORD = {"s": "spades", "h": "hearts", "d": "diamonds", "c": "clubs"}
SUIT_SIGN = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}


def plural(rank: str) -> str:
    return RANK_PLURAL.get(rank, RANK_WORD[rank] + "s")


def pretty(card: str) -> str:
    if not card or card == "xx":
        return "??"
    return ("10" if card[0] == "T" else card[0]) + SUIT_SIGN.get(card[1], card[1])


def hole_words(cards: list[str]) -> str:
    """«pocket kings», «ace-king suited», «seven-deuce offsuit»."""
    if len(cards) != 2 or "xx" in cards:
        return "these cards"
    a, b = sorted(cards, key=lambda c: RANK_ORDER.index(c[0]), reverse=True)
    if a[0] == b[0]:
        return "pocket " + plural(a[0])
    return f"{RANK_WORD[a[0]]}-{RANK_WORD[b[0]]} {'suited' if a[1] == b[1] else 'offsuit'}"


def board_words(cards: list[str]) -> str:
    """Борд для голоса: «king, seven, deuce, rainbow»."""
    if not cards:
        return ""
    ranks = ", ".join(RANK_WORD[c[0]] for c in cards)
    suits = [c[1] for c in cards]
    top = max(set(suits), key=suits.count)
    n = suits.count(top)
    if len(cards) >= 3 and n >= 3:
        return f"{ranks}, {n} {SUIT_WORD[top]}"
    if len(cards) == 3 and n == 1:
        return f"{ranks}, rainbow"
    return ranks


# ------------------------------------------------------------------ деньги

class Budget:
    def __init__(self) -> None:
        self.path = DATA / "spend.json"
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}
        self.balance: float | None = None
        self.checked = 0.0

    @staticmethod
    def today() -> str:
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    def spent(self) -> float:
        return float(self.data.get(self.today(), {}).get("usd", 0.0))

    def add(self, key: str, usd: float, seconds: float, ok: bool) -> None:
        day = self.data.setdefault(self.today(), {"usd": 0.0, "calls": 0, "models": {}})
        day["usd"] = round(day["usd"] + usd, 6)
        day["calls"] += 1
        m = day["models"].setdefault(key, {"usd": 0.0, "calls": 0, "errors": 0, "seconds": 0.0})
        m["usd"] = round(m["usd"] + usd, 6)
        m["calls"] += 1
        m["errors"] += 0 if ok else 1
        m["seconds"] = round(m["seconds"] + seconds, 2)
        for old in sorted(self.data)[:-14]:
            self.data.pop(old, None)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1))
        tmp.replace(self.path)

    async def refresh_balance(self, client: httpx.AsyncClient) -> None:
        if time.monotonic() - self.checked < BALANCE_EVERY:
            return
        self.checked = time.monotonic()
        try:
            r = await client.get(f"{OR_URL}/credits", headers={"Authorization": f"Bearer {OR_KEY}"})
            d = r.json()["data"]
            self.balance = float(d["total_credits"]) - float(d["total_usage"])
        except Exception as e:  # noqa: BLE001 — остаток не узнали, играем по дневному потолку
            log.warning("balance check failed: %s", e)

    def pause_reason(self) -> str:
        if not OR_KEY:
            return "no OpenRouter key yet"
        if self.spent() >= DAY_USD:
            return "the daily budget is spent, back after midnight UTC"
        if self.balance is not None and self.balance < RESERVE_USD:
            return "the players' brains are out of credit"
        return ""


# ------------------------------------------------------------------- голос

class Voice:
    """Chatterbox на видеокарте (сервис tts), запасной — Kokoro на процессоре.

    Один синтез за раз: карта и ядра одни на всех. Chatterbox получает эмоцию
    меткой стиля в начале реплики (banter.EMO_TAG) и звуки будки в тексте;
    Kokoro — реплику без меток и темп по эмоции. Сервис не ответил — полминуты
    говорим голосом Kokoro и пробуем снова.
    """

    def __init__(self, lang: str = "en") -> None:
        self.lang = lang           # у русской дорожки только Chatterbox: Kokoro по-русски не говорит
        self.kokoro = None
        self.tts = TTS_URL if VOICE_ON else ""
        self.tts_rest_until = 0.0
        self.http = httpx.AsyncClient(timeout=TTS_TIMEOUT) if self.tts else None
        self.lock = asyncio.Lock()
        self.urgent = 0  # сколько срочных реплик ждёт голоса: необязательное им уступает
        if self.tts:
            log.info("voice: chatterbox at %s, kokoro as backup", self.tts)
        if lang != "en" or not VOICE_ON or not Path(KOKORO_MODEL).exists():
            log.warning("kokoro off (lang %s, ARENA_VOICE=%s, model %s)", lang, VOICE_ON, Path(KOKORO_MODEL).exists())
            return
        import onnxruntime as rt
        from kokoro_onnx import Kokoro
        opts = rt.SessionOptions()
        opts.intra_op_num_threads = TTS_THREADS
        opts.inter_op_num_threads = 1
        session = rt.InferenceSession(KOKORO_MODEL, opts, providers=["CPUExecutionProvider"])
        self.kokoro = Kokoro.from_session(session, KOKORO_VOICES)
        log.info("voice on: %d voices", len(self.kokoro.get_voices()))

    @property
    def on(self) -> bool:
        """Есть чем говорить. У дорожки без Kokoro (русской), пока сервис отдыхает, — нечем: реплики идут субтитрами."""
        return bool(self.kokoro) or bool(self.tts) and time.monotonic() >= self.tts_rest_until

    def _synth(self, text: str, voice: str, speed: float) -> tuple[bytes, int]:
        import soundfile as sf
        text = untag(text).replace("...", ", ").replace("—", ",")
        samples, rate = self.kokoro.create(text, voice=voice, speed=speed, lang="en-us")
        buf = io.BytesIO()
        sf.write(buf, samples, rate, format="OGG", subtype="VORBIS")
        return buf.getvalue(), int(len(samples) / rate * 1000)

    async def _chatterbox(self, text: str, who: dict, emo: str) -> tuple[bytes, int] | None:
        if not self.tts or not who.get("tts") or time.monotonic() < self.tts_rest_until:
            return None
        if self.lang == "en":
            body = {"text": f"{EMO_TAG[emo]} {text}" if emo in EMO_TAG else text, "voice": who["tts"]}
        else:
            # Многоязычная модель меток стиля не знает: эмоцию сервис переводит в подачу сам.
            body = {"text": untag(text), "voice": who["tts"], "lang": self.lang, "emo": emo}
        try:
            r = await self.http.post(f"{self.tts}/say", json=body)
            if r.status_code == 400 and self.lang == "en":  # реплика не по нему (слишком длинная) — скажет Kokoro
                log.warning("chatterbox refused: %s", r.text[:200])
                return None
            if r.status_code in (400, 404):  # голоса этого языка у сервиса нет (не докачаны веса): пока субтитрами
                log.warning("no %s voice at tts, subtitles only for %.0fs", self.lang, TTS_REST * 10)
                self.tts_rest_until = time.monotonic() + TTS_REST * 10
                return None
            r.raise_for_status()
            return r.content, int(r.headers["X-Ms"])
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log.warning("chatterbox failed, kokoro for %.0fs: %s", TTS_REST, e or type(e).__name__)
            self.tts_rest_until = time.monotonic() + TTS_REST
            return None

    async def say(self, text: str, who: dict, emo: str, urgent: bool = False) -> tuple[bytes, int] | None:
        if not self.on:
            return None
        self.urgent += urgent
        try:
            async with self.lock:
                got = await self._chatterbox(text, who, emo)
                if got or not self.kokoro:
                    return got
                try:
                    return await asyncio.to_thread(self._synth, text, who["voice"], speed(who, emo))
                except Exception as e:  # noqa: BLE001 — без звука реплика всё равно уйдёт текстом
                    log.warning("tts failed: %s", e)
                    return None
        finally:
            self.urgent -= urgent


def speak_text(text: str) -> str:
    """Текст для голоса: масти словами (многоточия и тире Chatterbox играет паузами)."""
    for sign, word in (("♠", " of spades"), ("♥", " of hearts"), ("♦", " of diamonds"), ("♣", " of clubs")):
        text = text.replace(sign, word)
    return text


class Director:
    """Очередь речи трансляции: кто говорит, когда освободится эфир.

    Реплики уходят в эфир строго в порядке постановки (queue), но пишутся и
    озвучиваются сразу, параллельно с теми, что стоят раньше: будка (booth.py)
    думает над следующей репликой, пока звучит предыдущая. Необязательное
    (реплика в тишину, optional) никого не задерживает: выходит, только когда
    впереди пусто, и снимается, если стол успел уйти дальше. Карта раскрута
    олл-ина (cut) идёт мимо очереди и перебивает эфир: что поставлено раньше
    и не вышло, снимается, а стол на раскруте ждёт, пока договорят (hold).
    """

    def __init__(self, poker: httpx.AsyncClient, voice: Voice, booth: Booth, lang: str = "en") -> None:
        self.poker = poker
        self.voice = voice
        self.booth = booth
        self.lang = lang       # дорожка эфира: /tv?lang=ru слышит только свои реплики
        self.muted = False     # дорожку никто не смотрит: ни голоса, ни будки
        self.air_file: Path | None = None  # куда писать, до когда занят эфир (русская дорожка — для стола)
        self.busy_until = 0.0
        self.tail: asyncio.Task | None = None
        self.optional: set[asyncio.Future] = set()
        self.cuts = 0          # сколько раз карта раскрута перебила эфир: всё, что старше, — снято
        self.aired: deque[tuple[float, float, str]] = deque(maxlen=8)  # (начало, конец, кто) — расписание /tv
        self.held_until = 0.0  # до какого момента уже попросили стол подождать

    def backlog(self) -> float:
        return max(0.0, self.busy_until - time.monotonic())

    # ------------------------------------------------------------ голос

    async def prepare(self, lines: list[tuple], scene: str = "", whole: bool = True, urgent: bool = False,
                      polite: bool = False) -> list[dict]:
        """Озвучить заранее: [(кто, текст, эмоция[, сцена]), …] → готовые клипы.

        whole — связка звучит целиком или никак: перепалка с дырой посередине хуже молчания.
        Одиночная реплика без голоса уходит текстом (субтитром). Голос один на всех
        (по реплике за раз): urgent — объяснение хода и обязательное; polite —
        необязательное, уступает срочному и тогда молчит целиком.
        """
        if self.muted:
            return []
        clips = []
        mark = self.cuts
        for line in lines:
            who, text, emo = line[:3]
            if not text:
                continue
            got = None
            if self.voice.on:
                if polite and self.voice.urgent or mark != self.cuts:
                    return []  # срочное впереди или вышла карта раскрута — голос нужнее им
                got = await self.voice.say(speak_text(text), who, emo, urgent=urgent)
                if not got and whole:
                    return []
            audio, ms = got or (None, 0)
            clips.append({"who": who, "text": untag(text), "emo": emo, "scene": (line[3] if len(line) > 3 else "") or scene,
                          "audio": audio, "ms": ms})
        return clips

    async def lines(self, kind: str, task: str, timeout: float, *, max_lines: int = 4, optional: bool = False,
                    scenes: set[str] | None = None) -> list[tuple] | None:
        """Реплики от будки [(кто, текст, эмоция, сцена), …]; None — будка не смогла (пусть звучит шаблон)."""
        got = await self.booth.write(kind, task, timeout, max_lines=max_lines, optional=optional, scenes=scenes)
        if got is None:
            return None
        return [(BOOTH_VOICE[l["who"]], l["text"], l["emo"], l["scene"]) for l in got]

    async def write(self, kind: str, task: str, timeout: float, *, max_lines: int = 4, scenes: set[str] | None = None,
                    scene: str = "", urgent: bool = False) -> list[dict] | None:
        """Реплики от будки, уже озвученные; None — будка не смогла (пусть звучит шаблон)."""
        got = await self.lines(kind, task, timeout, max_lines=max_lines, scenes=scenes)
        if got is None:
            return None
        return await self.prepare(got, scene, urgent=urgent)

    # ------------------------------------------------------------ очередь

    def queue(self, make, *, must: bool = False, valid=None) -> asyncio.Task:
        """Поставить связку в эфир. make() — корутина, дающая клипы; пишется и озвучивается она сразу,
        а в эфир выходит после всего, что поставлено раньше. valid() проверяется перед самым эфиром:
        стол ушёл дальше или вышла карта раскрута — связка молчит."""
        gen = asyncio.ensure_future(make())
        prev = self.tail
        mark = self.cuts

        async def run() -> None:
            try:
                clips = await gen or []
            except asyncio.CancelledError:
                clips = []
            except Exception as e:  # noqa: BLE001 — реплика не должна ронять раннер
                log.warning("speech failed: %s", e)
                clips = []
            if prev is not None and not prev.done():
                await asyncio.wait([prev])
            if clips and mark == self.cuts and (valid is None or valid()):
                await self._air(clips, must, mark)
        self.tail = asyncio.create_task(run())
        return self.tail

    def later(self, write, *, valid=None, scene: str = "", room: float = 3.0) -> asyncio.Task:
        """Необязательное (реплика в тишину) никого не задерживает: текст пишется сразу, а голос —
        только когда впереди пусто, эфир почти свободен (room секунд) и стол не ушёл дальше."""
        gen = asyncio.ensure_future(write())
        self.optional.add(gen)
        gen.add_done_callback(self.optional.discard)
        mark = self.cuts

        async def run() -> None:
            try:
                lines = await gen
            except asyncio.CancelledError:
                return
            except Exception as e:  # noqa: BLE001
                log.warning("speech failed: %s", e)
                return
            while not self.idle():
                await asyncio.wait([self.tail])
            if not lines or (valid and not valid()) or self.backlog() >= room:
                return
            clips = await self.prepare(lines, scene, polite=True)
            if clips and (valid is None or valid()) and self.idle() and mark == self.cuts:
                await self._air(clips, must=False, mark=mark)
        return asyncio.create_task(run())

    def idle(self) -> bool:
        """Впереди в очереди пусто: ничего не пишется и не ждёт эфира."""
        return self.tail is None or self.tail.done()

    def drop_optional(self) -> None:
        """Снять недописанное необязательное: случился ход, говорить будем о нём."""
        for gen in list(self.optional):
            gen.cancel()

    def beat(self, kind: str, task: str, fallback, *, timeout: float, must: bool = False, optional: bool = False,
             valid=None, max_lines: int = 4, scenes: set[str] | None = None, scene: str = "") -> asyncio.Task:
        """Момент эфира: реплики пишет будка, не вышло — шаблон fallback ([(кто, текст, эмоция), …] или функция)."""
        async def write() -> list[tuple]:
            got = None
            if task and self.booth.usable(optional):
                got = await self.lines(kind, task, timeout, max_lines=max_lines, optional=optional, scenes=scenes)
            if got is None:
                got = fallback() if callable(fallback) else fallback
            return got or []
        if optional:
            return self.later(write, valid=valid, scene=scene)

        async def make() -> list[dict]:
            return await self.prepare(await write(), scene, urgent=must)
        return self.queue(make, must=must, valid=valid)

    async def settle(self, early: asyncio.Task | None, grace: float, fallback) -> list[dict]:
        """Дождаться реплики, начатой заранее (объяснение хода), не дольше grace; иначе — шаблон."""
        if early is not None:
            try:
                clips = await asyncio.wait_for(asyncio.shield(early), grace)
                if clips is not None:
                    return clips
            except asyncio.TimeoutError:
                early.cancel()
                log.info("booth move line late, template instead")
            except Exception as e:  # noqa: BLE001
                log.warning("booth move line failed: %s", e)
        lines = fallback()
        return await self.prepare(lines, whole=False, urgent=True) if lines else []

    # ------------------------------------------------------------ раскрут олл-ина

    def cut(self, who: dict, text: str, *, emo: str = "", interrupt: bool = False) -> asyncio.Task:
        """Карта раскрута — в эфир мимо очереди: всё, что стояло раньше и не вышло, снимается — оно уже
        про прошлую улицу. interrupt — говорящего обрываем на полуслове (текст это признаёт: on_air),
        иначе он договаривает последние слова. Что поставят после, выйдет после карты."""
        self.cuts += 1
        self.held_until = 0.0  # у стола новая пауза — просить о ней заново
        mark = self.cuts

        async def run() -> None:
            clips = await self.prepare([(who, text, emo)], whole=False, urgent=True)
            if not interrupt:
                # Прийти чуть до конца фразы: /tv даст её договорить и не начнёт то, что стоит следом.
                now = time.monotonic()
                end = max((e for start, e, _ in self.aired if start <= now), default=now)
                await asyncio.sleep(min(LET_FINISH, max(0.0, end - now - 0.3)))
            for c in clips:
                if mark != self.cuts:
                    return  # следующая карта уже вышла
                await self._post(c["who"], "cast", c["text"], c["audio"], c["ms"], c["scene"], c["emo"], cut=True)
        self.tail = asyncio.create_task(run())
        return self.tail

    def on_air(self) -> str:
        """Кого карта раскрута перебьёт на полуслове (ключ комментатора), или пусто — эфир будет свободен."""
        at = time.monotonic() + CUT_LAG
        return next((who for start, end, who in self.aired if start <= at < end - LET_FINISH), "")

    async def hold(self) -> None:
        """Раскрут олл-ина: следующей карте подождать, пока в эфире договорят. Сервер держит не дольше
        runout_hold_max сверх своей паузы; пока будка ещё пишет — просим HOLD_WRITING и продлеваем."""
        left = self.backlog() + (0.0 if self.idle() else HOLD_WRITING)
        until = time.monotonic() + left
        if left < 0.3 or until < self.held_until + 0.25:
            return
        self.held_until = until
        try:
            await self.poker.post("/api/arena/hold", json={"ms": int(left * 1000)})
        except httpx.HTTPError as e:
            log.warning("hold failed: %s", e)

    # ------------------------------------------------------------ шаблонные реплики

    def post(self, who: dict, text: str, *, must: bool = False, scene: str = "", emo: str = "") -> asyncio.Task | None:
        """Шаблонная реплика в очередь, не дожидаясь эфира. Необязательная при длинной очереди молчит."""
        if not text:
            return None

        async def make() -> list[dict]:
            if not must and self.backlog() >= MAX_BACKLOG:
                return []  # комментарий без голоса никому не нужен
            return await self.prepare([(who, text, emo, scene)], whole=False, urgent=must)
        return self.queue(make, must=must)

    async def say(self, who: dict, kind: str, text: str, *, must: bool = False, voiced: bool = True,
                  scene: str = "", emo: str = "") -> None:
        """Реплика в эфир и дождаться, пока уйдёт (scene — сцена экрана перерыва, emo — лицо и темп)."""
        task = self.post(who, text, must=must, scene=scene, emo=emo)
        if task:
            await task

    async def dialogue(self, lines: list[tuple[dict, str, str]], scene: str = "") -> None:
        """Перепалка комментаторов [(кто, текст, эмоция), …]: голоса синтезируем
        заранее, в эфир — подряд, чтобы объяснение хода не влезло посередине разговора."""
        if lines:
            await self.queue(lambda: self.prepare(lines, scene), must=True)

    async def play(self, clips: list[dict], must: bool = True) -> None:
        """Готовые клипы в эфир по очереди и дождаться."""
        async def ready() -> list[dict]:
            return clips
        await self.queue(ready, must=must)

    # ------------------------------------------------------------ эфир

    async def _air(self, clips: list[dict], must: bool, mark: int | None = None) -> None:
        if not must and self.backlog() > MAX_BACKLOG:
            return  # момент прошёл, пока очередь стояла
        for c in clips:
            if mark is not None and mark != self.cuts:
                return  # вышла карта раскрута — хвост связки уже не к месту
            await self._post(c["who"], "cast", c["text"], c["audio"], c["ms"], c["scene"], c["emo"])

    async def _post(self, who: dict, kind: str, text: str, audio: bytes | None, ms: int, scene: str,
                    emo: str = "", cut: bool = False) -> None:
        body = {"who": who["key"], "kind": kind, "text": text, "ms": ms, "scene": scene, "emo": emo,
                "audio": base64.b64encode(audio).decode() if audio else "", "cut": cut, "lang": self.lang}
        try:
            await self.poker.post("/api/arena/speech", json=body)
        except httpx.HTTPError as e:
            log.warning("speech post failed: %s", e)
            return
        self.booth.heard(who["key"], text)
        if ms:
            # Перебивка обрывает всё, что звучало и ждало на /tv: эфир свободен с неё.
            now = time.monotonic()
            if cut:
                self.aired.clear()
            # /tv играет реплики встык; busy_until — с запасом, расписание — без.
            start = max([now] + [end + 0.1 for _, end, _ in list(self.aired)[-1:]])
            self.aired.append((start, start + ms / 1000, who["key"]))
            self.busy_until = (now if cut else max(self.busy_until, now)) + ms / 1000 + 0.35
            if self.air_file:
                try:
                    self.air_file.write_text(json.dumps({"until": time.time() + self.backlog()}))
                except OSError:
                    pass

    async def wait_air(self, cap: float, other: float = 0.0) -> None:
        """Дать договорить, но не дольше cap секунд; other — сколько ещё говорит другая дорожка эфира."""
        await asyncio.sleep(min(cap, max(0.0, max(self.backlog(), other) - 0.4)))


# ------------------------------------------------------------------ решение

POSITIONS = {
    2: ["BTN/SB", "BB"], 3: ["BTN", "SB", "BB"], 4: ["BTN", "SB", "BB", "CO"],
    5: ["BTN", "SB", "BB", "UTG", "CO"], 6: ["BTN", "SB", "BB", "UTG", "HJ", "CO"],
    7: ["BTN", "SB", "BB", "UTG", "MP", "HJ", "CO"], 8: ["BTN", "SB", "BB", "UTG", "UTG+1", "MP", "HJ", "CO"],
    9: ["BTN", "SB", "BB", "UTG", "UTG+1", "MP", "LJ", "HJ", "CO"],
    10: ["BTN", "SB", "BB", "UTG", "UTG+1", "UTG+2", "MP", "LJ", "HJ", "CO"],
}


def positions(view: dict) -> dict[int, str]:
    seats = view["seats"]
    n = len(seats)
    dealt = [i for i in range(n) if seats[i] and seats[i].get("inHand")]
    names = POSITIONS.get(len(dealt), [])
    button = view.get("button", -1)
    if button not in dealt or not names:
        return {}
    order = sorted(dealt, key=lambda i: (i - button) % n)
    return {seat: names[k] for k, seat in enumerate(order)}


def hand_log(view: dict) -> list[str]:
    lines = [entry["text"] for entry in view.get("log", [])]
    marker = f"Hand #{view.get('hand')}"
    for k in range(len(lines) - 1, -1, -1):
        if lines[k] == marker:
            return lines[k + 1:]
    return lines[-12:]


def villain_of(view: dict, me: int) -> str:
    """Главный соперник: последний, кто ставил, иначе любой, кто ещё в раздаче."""
    best, best_bet = "", -1
    for s in view["seats"]:
        if not s or s["seat"] == me or not s.get("inHand") or s.get("folded"):
            continue
        if s.get("bet", 0) > best_bet:
            best, best_bet = s["name"], s.get("bet", 0)
    char = BY_NAME.get(best)
    return char["short"] if char else (best or "the table")


def options(view: dict) -> dict[str, tuple[str, int, str]]:
    """Допустимые ходы: ключ → (действие стола, сумма, описание для Jev)."""
    you = view["you"]
    street = view.get("street")
    pot = int(view.get("pot", 0))
    to_call = int(you.get("toCall", 0))
    stack = int(you.get("stack", 0))
    lo, hi = int(you.get("minRaiseTo", 0)), int(you.get("maxRaiseTo", 0))
    current = max((s.get("bet", 0) for s in view["seats"] if s), default=0)
    out: dict[str, tuple[str, int, str]] = {}
    if to_call > 0:
        out["fold"] = ("fold", 0, "fold and give up the hand")
    if you.get("canCheck"):
        out["check"] = ("check", 0, "check")
    else:
        out["call"] = ("call", 0, f"call {to_call}" + (" (that puts you all-in)" if to_call >= stack else ""))
    if you.get("canRaise"):
        if street == "preflop":
            first = current <= BB
            sizes = {"raise_small": current * 2.5 if first else current * 3,
                     "raise_big": current * 3.5 if first else current * 4.5}
            verbs = {"raise_small": "raise to {} (standard)", "raise_big": "raise to {} (big raise)"}
        else:
            after_call = pot + to_call
            sizes = {"bet_small": after_call / 3, "bet_medium": after_call * 2 / 3,
                     "bet_pot": after_call, "overbet": after_call * 1.6}
            word = "bet" if current == 0 else "raise to"
            verbs = {"bet_small": word + " {} (about a third of the pot)",
                     "bet_medium": word + " {} (about two thirds of the pot)",
                     "bet_pot": word + " {} (pot-sized)", "overbet": word + " {} (overbet, bigger than the pot)"}
            sizes = {k: current + v for k, v in sizes.items()}
        seen = set()
        for key, raw in sizes.items():
            amount = int(round(max(lo, raw) / 10) * 10)
            amount = max(amount, lo)
            if amount >= hi or amount in seen:
                continue
            seen.add(amount)
            out[key] = ("raise", amount, verbs[key].format(amount))
        out["allin"] = ("allin", 0, f"go all-in ({hi} total this street)")
    return out


def situation(char: dict, turn: dict, view: dict, opts: dict) -> str:
    you = view["you"]
    me = view["seats"][you["seat"]]
    pos = positions(view)
    board = view.get("board", [])
    made = turn.get("made") or ""
    drawing = draws(me["cards"], board)
    alive = sum(1 for s in view["seats"] if s and s.get("inHand") and not s.get("folded")) - 1
    pot = int(view.get("pot", 0))
    to_call = int(you.get("toCall", 0))
    seated = sum(1 for s in view["seats"] if s and (s.get("stack") or s.get("inHand")))

    lines = [
        f"You are role-playing {char['name']}, nicknamed \"{char['nickname']}\", at a "
        f"{'heads-up' if seated == 2 else f'{seated}-handed'} No-Limit Hold'em freezeout tournament "
        f"(no rebuys: lose your chips and you are out; blinds go up every few hands).",
        f"Who {char['name']} is: {char['bio']}",
        f"How {char['name']} plays: {char['style']}",
        "",
        "Opponents at the table:",
    ]
    for s in view["seats"]:
        if s and s["seat"] != you["seat"] and s["name"] in BY_NAME:
            o = BY_NAME[s["name"]]
            lines.append(f"- {o['name']} (\"{o['nickname']}\"): {o['style'].split('. ')[0]}.")
    lines += [
        "",
        f"Hand #{view.get('hand')}, {view.get('street')}. Position: {pos.get(you['seat'], '?')}.",
        f"Cards: {' '.join(pretty(c) for c in me['cards'])} ({hole_words(me['cards'])}). "
        f"Board: {' '.join(pretty(c) for c in board) or 'none yet'}.",
    ]
    if made:
        lines.append(f"Made hand: {made}." + (f" Draws: {', '.join(drawing)}." if drawing else ""))
    lines.append(f"Chance to win against {alive} opponent(s) holding random hands: {round(turn.get('strength', 0) * 100)}%.")
    odds = f" (pot odds {round(to_call / (pot + to_call) * 100)}%)" if to_call else ""
    lines.append(f"Pot: {pot}. To call: {to_call}{odds}. Your stack: {you['stack']}.")
    lines += ["", "Players:"]
    for s in view["seats"]:
        if not s:
            continue
        mark = ("not in hand" if not s.get("inHand") else "folded" if s.get("folded")
                else "all-in" if s.get("allIn") else "in hand")
        bet = f", bet {s['bet']} this street" if s.get("bet") else ""
        lines.append(f"- {s['name']} ({pos.get(s['seat'], '-')}): stack {s['stack']}{bet}, {mark}"
                     + (" <- you" if s["seat"] == you["seat"] else ""))
    history = [h for h in hand_log(view)]
    lines += ["", "Action so far this hand:"] + ([f"  {h}" for h in history] or ["  (nobody has acted yet)"])
    chat = view.get("chat", [])[-4:]
    if chat:
        lines += ["", "Recent table talk:"] + [f"  {c['name']}: \"{c['text']}\"" for c in chat]
    spirit = SPIRIT.line(char["key"])
    if spirit:
        lines += ["", spirit]
    mood = MOOD.line(char["key"])
    if mood:
        lines += ["", mood]
    return "\n".join(lines)


def sample(probs: dict[str, float], allowed: set[str]) -> str | None:
    weights = {k: max(0.0, v) ** (1 / SHARPEN) for k, v in probs.items() if k in allowed}
    total = sum(weights.values())
    if total <= 0:
        return None
    r = random.random() * total
    for k, w in weights.items():
        r -= w
        if r <= 0:
            return k
    return max(weights, key=weights.get)


def fallback(char: dict, turn: dict, view: dict, opts: dict) -> str:
    """Jev молчит — простое правило силы руки против шансов банка."""
    strength = turn.get("strength", 0.3)
    you = view["you"]
    pot = int(view.get("pot", 0))
    to_call = int(you.get("toCall", 0))
    need = to_call / (pot + to_call) if to_call else 0
    raises = [k for k in opts if k.startswith(("raise", "bet", "overbet"))]
    if strength > 0.65 and raises:
        return raises[0]
    if "check" in opts:
        return "check"
    return "call" if strength >= need + 0.05 else "fold"


async def jev(client: httpx.AsyncClient, budget: Budget, char: dict, state: str,
              questions: dict) -> dict | None:
    started = time.monotonic()
    try:
        r = await client.post(JEV_URL, json={"state": state, "model": JEV_MODEL, "questions": questions},
                              headers={"Authorization": f"Bearer {OR_KEY}"}, timeout=12)
        ok = r.status_code == 200
        data = r.json() if ok else {}
    except (httpx.HTTPError, ValueError) as e:
        log.warning("jev %s failed: %s", char["key"], e)
        budget.add(char["key"], 0.0, time.monotonic() - started, False)
        return None
    cost = float((data.get("usage") or {}).get("cost") or 0.0)
    budget.add(char["key"], cost, time.monotonic() - started, ok)
    if not ok:
        log.warning("jev %s: HTTP %s %s", char["key"], r.status_code, r.text[:200])
        return None
    return data.get("answers") or None


def intent_of(action: str, key: str, strength: float, alive: int, view: dict, drawing: list[str]) -> str:
    rel = strength * (alive + 1)  # 1.0 — середняк против стольких соперников
    street = view.get("street")
    if action == "fold":
        return "fold"
    if action == "allin":
        return "allin"
    if action == "check":
        return "trap" if rel >= 1.7 else "check"
    if action == "call":
        return "trap" if rel >= 1.8 else "draw" if drawing else "call"
    if street == "preflop":
        return "value" if rel >= 1.6 else "open"
    if rel >= 1.3:
        return "value"
    return "semibluff" if drawing else "bluff"


class Lines:
    """Фразы без повторов подряд у одного персонажа."""

    def __init__(self) -> None:
        self.last: dict[tuple[str, str], str] = {}

    def pick(self, bank: dict, char_key: str, topic: str, **fill) -> str:
        options_ = bank.get(topic) or []
        if not options_:
            return ""
        fresh = [line for line in options_ if line != self.last.get((char_key, topic))] or options_
        line = random.choice(fresh)
        self.last[(char_key, topic)] = line
        try:
            line = line.format(**fill)
        except (KeyError, IndexError):
            pass
        return line[:1].upper() + line[1:]


LINES = Lines()


async def decide(client: httpx.AsyncClient, budget: Budget, char: dict, turn: dict, view: dict) -> dict:
    opts = options(view)
    state = situation(char, turn, view, opts)
    questions = {
        "move": {"type": "choice",
                 "instructions": f"What does {char['name']} do now? Pick the move he or she would really make "
                                 f"here, true to the personality and playing style above, given the cards and "
                                 f"the situation.",
                 "criteria": {k: v[2] for k, v in opts.items()}},
    }
    answers = await jev(client, budget, char, state, questions)
    pick = None
    if answers:
        probs = (answers.get("move") or {}).get("probabilities") or {}
        probs = MOOD.bias(char["key"], SPIRIT.bias(char["key"], probs, villain_of(view, view["you"]["seat"])))
        pick = sample(probs, set(opts))
        pick = pick or (answers.get("move") or {}).get("choice")
    if pick not in opts:
        pick = fallback(char, turn, view, opts)
    action, amount, _ = opts[pick]

    you = view["you"]
    me = view["seats"][you["seat"]]
    board = view.get("board", [])
    drawing = draws(me["cards"], board)
    alive = sum(1 for s in view["seats"] if s and s.get("inHand") and not s.get("folded")) - 1
    intent = intent_of(action, pick, turn.get("strength", 0.3), max(alive, 1), view, drawing)
    made = (turn.get("made") or "").lower()
    hand = hole_words(me["cards"]) if not board else (made or hole_words(me["cards"]))
    if intent == "draw" and drawing:
        hand = "a " + drawing[0]
    shown = amount if action == "raise" else (you["maxRaiseTo"] if action == "allin" else you.get("toCall", 0))
    # Что комментатор скажет о ходе и сколько персонаж «думает» — из того же положения.
    ctx = {
        "intent": intent, "action": action, "hand": hand, "villain": villain_of(view, you["seat"]),
        "amount": shown, "to_call": int(you.get("toCall", 0)), "pot": int(view.get("pot", 0)),
        "stack_before": int(you.get("stack", 0)) + int(me.get("bet", 0)), "street": view.get("street"), "bb": BB,
        "strong": turn.get("strength", 0.3) * (max(alive, 1) + 1) >= 1.3,
        "facing_allin": any(s and s.get("allIn") and not s.get("folded") for s in view["seats"]),
    }
    log.info("%s #%s %s: %s %s (%s, %s)", char["key"], view.get("hand"), view.get("street"), action,
             amount or "", pick, intent)
    return {"action": action, "amount": amount, "intent": intent, "ctx": ctx}


# ------------------------------------------------------------- комментатор

def matchup(table: dict) -> str:
    live = [s for s in table["seats"] if s and s.get("inHand") and not s.get("folded")
            and isinstance(s.get("equity"), (int, float))]
    if len(live) < 2:
        return ""
    live.sort(key=lambda s: -s["equity"])
    name = lambda s: BY_NAME[s["name"]]["short"] if s["name"] in BY_NAME else s["name"]  # noqa: E731
    if len(live) == 2:
        a, b = live
        return f"{name(a)} {round(a['equity'] * 100)} percent, {name(b)} {round(b['equity'] * 100)}"
    return f"{name(live[0])} leads with {round(live[0]['equity'] * 100)} percent"


def runout(table: dict) -> bool:
    """Олл-ин и раскрут: торговли больше нет, борд докладывается сам."""
    if table.get("street") not in ("preflop", "flop", "turn", "river") or table.get("actor", -1) >= 0 \
            or table.get("results"):
        return False
    live = [s for s in table.get("seats") or [] if s and s.get("inHand") and not s.get("folded")]
    return len(live) >= 2 and sum(not s.get("allIn") for s in live) <= 1 and any(s.get("allIn") for s in live)


def short(name: str) -> str:
    return BY_NAME[name]["short"] if name in BY_NAME else name


def seat_named(table: dict, name: str) -> dict | None:
    return next((s for s in table.get("seats") or [] if s and s.get("name") == name), None)


class Caster:
    """Смотрит снимок зрителя и говорит о больших моментах.

    Отсчёт игры (олл-ин и колл, карты улиц на раскруте) — мгновенный шаблон
    Norman: тут важна секунда, а не слова. Всё, где есть что сказать, — итог
    раздачи, отклик на олл-ин, заход в эфир — пишет будка, шаблон подстрахует.
    Сам раннер ничего не ждёт: реплики встают в очередь Director.

    Всё, что звучит шаблоном, — через CAST/QUIPS/GO и методы ниже: у русской
    дорожки (dub.CasterRu) они свои, а что и когда сказать — общее.
    """

    CAST = CAST
    QUIPS = CAST_QUIPS
    GO = "Here we go"

    def __init__(self, director: Director) -> None:
        self.director = director
        self.booth = director.booth
        self.seen_log = 0
        self.hand = None
        self.start: dict[int, int] = {}
        self.eq_before_river: dict[int, float] = {}
        self.raises = 0
        self.street = ""
        self.results_done = False
        self.biggest = 0
        self.hands_seen = 0
        self.shoved = False
        self.tour_hand = 0  # номер раздачи в турнире — его и называем в эфире

    # ------------------------------------------------------------ слова дорожки

    def name(self, name: str) -> str:
        return short(name)

    def board(self, table: dict, street: str) -> str:
        return board_words(table.get("board", [])[-1:] if street != "flop" else table.get("board", [])[:3])

    def versus(self, table: dict) -> str:
        return matchup(table)

    def react(self, topic: str) -> list[tuple]:
        return react(topic)

    def intro_line(self, n: int, leader: str, trailer: str) -> str:
        return LINES.pick(self.CAST, "caster", "intro", n=n, leader=self.name(leader), trailer=self.name(trailer))

    def result_lines(self, table: dict, winner: dict, hand_name: str, pot: int, suckout: bool, before: float | None,
                     bigpot: bool) -> list[tuple[dict, str, str]]:
        """Итог раздачи шаблоном — на случай, если будка не ответит."""
        wname = self.name(winner["name"])
        wkey = BY_NAME.get(winner["name"], {}).get("key", "")
        lines: list[tuple[dict, str, str]] = []
        if suckout:
            lines.append((CASTER, LINES.pick(self.CAST, "caster", "suckout", winner=wname, pct=round(before * 100)),
                          emotion("suckout")))
        elif hand_name:
            bank = self.QUIPS.get(wkey, {})
            if "win" in bank and random.random() < 0.2:
                lines.append((CASTER, LINES.pick(bank, wkey, "win"), emotion("win")))
            else:
                lines.append((CASTER, LINES.pick(self.CAST, "caster", "showdown", winner=wname, hand=hand_name,
                                                  pot=f"{pot:,}"), emotion("showdown")))
        elif pot >= 15 * BB:
            lines.append((CASTER, LINES.pick(self.CAST, "caster", "foldwin", winner=wname, pot=f"{pot:,}"), ""))
        if bigpot:
            lines.append((CASTER, LINES.pick(self.CAST, "caster", "bigpot", pot=f"{pot:,}"), emotion("bigpot")))
        return lines

    # ------------------------------------------------------------ стол

    async def cast(self, topic: str, must: bool = False, emo: str = "", **fill) -> str:
        text = LINES.pick(self.CAST, "caster", topic, **fill)
        self.director.post(CASTER, text, must=must, emo=emo or emotion(topic))
        return text

    async def watch(self, table: dict, leaders: list[dict]) -> None:
        hand = table.get("hand")
        if hand != self.hand:
            self.hand = hand
            self.start = {s["seat"]: s["stack"] + s.get("bet", 0) for s in table["seats"] if s}
            self.eq_before_river, self.raises, self.street = {}, 0, "preflop"
            self.results_done, self.shoved = False, False
            self.hands_seen += 1
            # Заход в эфир: раз в 7 раздач и когда раннер подключился посреди турнира.
            # Первую раздачу турнира открывает show.py (событие start) — второй «добро пожаловать» не нужен.
            fresh_start = self.tour_hand == 1
            if (self.hands_seen == 1 or self.hands_seen % 7 == 0) and not fresh_start:
                ranked = [l for l in leaders if l["name"] in BY_NAME]
                if len(ranked) >= 2:
                    n = self.tour_hand or hand
                    fallback = [(CASTER, self.intro_line(n, ranked[0]["name"], ranked[-1]["name"]), emotion("intro"))]
                    self.director.beat("intro", self.booth.task_event(
                        "intro", f"Hand {n} is about to be dealt. Chip leader: {short(ranked[0]['name'])}; "
                                 f"shortest stack: {short(ranked[-1]['name'])}."),
                        fallback, timeout=6.0, max_lines=3)

        fresh = [l for l in table.get("log", []) if l["id"] > self.seen_log]
        if fresh and not self.seen_log:
            # Первый взгляд после запуска: журнал до нас не пересказываем (как show.py с событиями).
            self.seen_log = fresh[-1]["id"]
            self.results_done = bool(table.get("results"))
            return
        if fresh:
            self.seen_log = fresh[-1]["id"]
        for entry in fresh:
            await self.on_line(entry["text"], table)

        if table.get("results") and not self.results_done:
            self.results_done = True
            await self.on_results(table)

    async def on_line(self, text: str, table: dict) -> None:
        m = re.match(r"^(.+?): (raises to|bets|all-in|calls all-in|calls|checks|folds) ?([\d,]*)$", text)
        if m:
            name, verb, amount = m.group(1), m.group(2), m.group(3)
            key = BY_NAME.get(name, {}).get("key", "")
            if verb in ("raises to", "all-in") and self.street == "preflop":
                self.raises += 1
            if verb == "all-in":
                self.shoved = True
            elif verb in ("calls", "calls all-in") and self.shoved:
                versus = self.versus(table)
                if versus:
                    said = await self.cast("allin_call", must=True, name=self.name(name), matchup=versus)
                    # Отклик Kara: что нужно отстающему, что на кону. Раскрут ждать не станет.
                    hand = self.hand
                    self.director.beat("allin", self.booth.task_allin(said), lambda: self.react("allin_call"),
                                       timeout=5.0, max_lines=2, valid=lambda: self.hand == hand)
            return
        m = re.match(r"^(Flop|Turn|River): (.+)$", text)
        if m:
            street = m.group(1).lower()
            self.street = street
            live = [s for s in table["seats"] if s and s.get("inHand") and not s.get("folded")]
            if street == "turn":
                self.eq_before_river = {s["seat"]: s.get("equity", 0) for s in live}
            if street == "flop":
                self.eq_before_river = {s["seat"]: s.get("equity", 0) for s in live}
            cards = self.board(table, street)
            big = table.get("pot", 0) >= 8 * BB
            if len(live) >= 2 and self.shoved and runout(table):
                # Олл-ин и раскрут: карту — сразу, с замиранием, мимо очереди. Кто ещё говорит —
                # того Norman перебивает вслух: карта важнее недоговорённого про прошлую улицу.
                text = LINES.pick(self.CAST, "caster", street, cards=cards,
                                  matchup=(self.versus(table) if street != "river" else "") or self.GO)
                over = self.director.on_air()
                if over:
                    lead = LINES.pick(self.CAST, "caster", "cut_kara" if over == "cohost" else "cut_self")
                    text = lead + text[:1].lower() + text[1:]
                self.director.cut(CASTER, text, emo="nervous", interrupt=bool(over))
            elif len(live) >= 2 and (self.shoved or (big and random.random() < 0.55)):
                versus = self.versus(table) if street != "river" else ""
                await self.cast(street, must=self.shoved, emo="nervous" if self.shoved else "",
                                cards=cards, matchup=versus or self.GO)

    async def on_results(self, table: dict) -> None:
        results = table.get("results") or []
        pot = sum(r.get("amount", 0) for r in results)
        seats = table["seats"]
        winners = [seats[w] for r in results for w in r.get("winners", []) if seats[w]]
        if not winners:
            return
        winner = winners[0]
        wname = short(winner["name"])
        hand_name = next((r.get("hand") for r in results if r.get("hand")), "")
        before = self.eq_before_river.get(winner["seat"])
        suckout = bool(hand_name and before is not None and 0 < before < 0.25 and len(self.eq_before_river) >= 2)
        bigpot = pot > self.biggest and pot >= 60 * BB and self.biggest
        self.biggest = max(self.biggest, pot)

        # Шаблон на случай, если будка не ответит: как было до неё.
        lines = self.result_lines(table, winner, hand_name, pot, suckout, before, bigpot)
        if not lines:
            return
        fallback = lines + (self.react("suckout") if suckout else self.react("bigpot") if bigpot else [])

        # Что знает будка: кто, сколько, с чем; кто что показал; был ли это камбэк.
        facts = [f"{wname} wins {pot:,} chips" + (f" with {hand_name.lower()}." if hand_name else
                                                   ", everyone else folded, no showdown.")]
        board = table.get("board") or []
        reached = [s for s in seats if s and s.get("inHand") and not s.get("folded") and s.get("cards")]
        shown = [s for s in reached if not s.get("mucked")]
        if hand_name and len(reached) >= 2:
            facts.append("Showdown: " + "; ".join(
                f"{short(s['name'])} {hands.hole_words(s['cards'])}"
                + (f" ({hands.made(s['cards'], board)})" if hands.made(s["cards"], board) else "") for s in shown) + ".")
            # Проигравший сбросил, не показав: стол карт не видел, зритель — видел.
            for s in reached:
                if s.get("mucked"):
                    facts.append(f"{short(s['name'])} mucks {hands.hole_words(s['cards'])} without showing: "
                                 f"the other players never see it, only the viewers do.")
        if suckout:
            facts.append(f"A suckout: {wname} was only {round(before * 100)}% to win before the river and hit.")
        if bigpot:
            facts.append("That's the biggest pot of the night so far.")
        busted = [short(s["name"]) for s in seats if s and s.get("inHand") and not s.get("stack") and s not in winners]
        if busted:
            # Вылет объявит show.py отдельной репликой сразу следом — здесь только о раздаче.
            facts.append(f"{', '.join(busted)} {'is' if len(busted) == 1 else 'are'} out of chips; the elimination "
                         f"is announced right after this, so don't announce it or say goodbye here.")
        must = suckout or pot >= 20 * BB
        if must or busted:
            n = self.tour_hand or self.hand
            story = [f for f in facts if not f.startswith(("Showdown:", *busted))]
            self.booth.remember(f"Hand {n}: " + " ".join(story) + (f" {', '.join(busted)} busted." if busted else ""))
        self.director.beat("result", self.booth.task_results(" ".join(facts), must), fallback,
                           timeout=5.0, must=must, max_lines=2)


# -------------------------------------------------------------------- цикл

def mood_payload() -> dict:
    """Тильт и настроение на турнир одним полем mood: сервер отдаёт его /tv как есть."""
    out = {k: dict(v) for k, v in MOOD.payload().items()}
    for key, v in SPIRIT.payload().items():
        out.setdefault(key, {"tilt": 0.0, "label": "", "why": ""}).update(v)
    return out


def watched(state: dict, lang: str) -> bool:
    """Смотрят ли дорожку этого языка (сервер знает по опросам /api/arena/view?lang=).

    Не знает ни об одной — старый сервер или только запустился: считаем, что смотрят.
    """
    w = state.get("watchers")
    return bool(w.get(lang)) if isinstance(w, dict) and w else True


def share_turn(mark: tuple, char: dict, move: dict | None, think: float, talk, *, acted: bool = False,
               rejected: bool = False) -> None:
    """Ход персонажа — русской дорожке (dub.py): её объяснение тоже пишется, пока он думает."""
    body = {"hand": mark[0], "version": mark[1], "key": char["key"], "think": round(think, 2), "at": time.time(),
            "talk": list(talk) if talk else None, "acted": acted, "rejected": rejected}
    if move:
        body.update(action=move["action"], amount=move["amount"], intent=move["intent"], ctx=move["ctx"])
    try:
        tmp = TURN_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False))
        tmp.replace(TURN_FILE)
    except OSError as e:
        log.warning("turn not shared: %s", e)


def other_air() -> float:
    """Сколько ещё говорит русская дорожка (её раннер пишет, до когда занят эфир): стол её подождёт."""
    try:
        if time.time() - OTHER_AIR.stat().st_mtime > 60:
            return 0.0
        return max(0.0, float(json.loads(OTHER_AIR.read_text()).get("until", 0)) - time.time())
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0


def lineup_body() -> dict:
    return {"agents": [{
        "key": c["key"], "name": c["name"], "model": "jev",
        "profile": {k: c[k] for k in ("short", "nickname", "emoji", "color", "bio")},
    } for c in CHARACTERS]}


async def run() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    budget = Budget()
    poker = httpx.AsyncClient(base_url=POKER_URL, headers={"X-Arena-Key": ARENA_KEY}, timeout=10)
    web = httpx.AsyncClient(headers={"X-Title": "AI Poker Night"})
    voice = Voice()
    # Что говорят комментаторы, решает Claude (booth.py); шаблоны — запасной путь.
    booth = Booth()
    director = Director(poker, voice, booth)
    caster = Caster(director)
    show = Show(director, CASTER, CHARACTERS, hole_words)
    # Тишину дольше ~10 с заполняет комментатор (filler.py) — отдельной задачей.
    filler = Filler(director, CASTER, CHARACTERS)
    booth.stats, booth.mood, booth.spirit = filler.stats, MOOD, SPIRIT
    filler_task = asyncio.create_task(filler.run())  # noqa: F841 — держим ссылку, чтобы задачу не собрали
    handled: tuple | None = None
    mood_sent = 0.0
    paused_for = None
    heartbeat = DATA / "heartbeat"
    log.info("arena runner: %d characters via Jev, day cap $%.2f, reserve $%.2f", len(CHARACTERS), DAY_USD, RESERVE_USD)

    while True:
        heartbeat.touch()
        try:
            state = (await poker.get("/api/arena/state")).raise_for_status().json()
            fresh = SPIRIT.sync(state.get("tournament"))
            if fresh:
                log.info("spirit for event %s: %s", SPIRIT.event,
                         ", ".join(f"{k} {m['mood']}" for k, m in SPIRIT.moods.items()))
            if state.get("table"):
                state["table"]["mood"] = mood_payload()  # снимок раннера его не несёт, а filler смотрит сюда
            # Английскую дорожку сейчас не смотрят (только русскую) — будка и голос отдыхают.
            director.muted = booth.muted = not watched(state, LANG)
            filler.update(state)
            booth.update(state)
            seats = state.get("seats", {})
            # Турнир сажает сам — ему достаточно знать состав; без турнира сажаем всех.
            registered = state.get("registered")
            missing = (any(c["key"] not in registered for c in CHARACTERS) if registered is not None
                       else any(seats.get(c["key"], -1) < 0 for c in CHARACTERS) or any(k not in CHARS for k in seats))
            if missing:
                (await poker.post("/api/arena/lineup", json=lineup_body())).raise_for_status()
                log.info("lineup seated")
                continue

            await budget.refresh_balance(web)
            reason = budget.pause_reason()
            if reason != paused_for:
                await poker.post("/api/arena/pause", json={"paused": bool(reason), "reason": reason})
                log.info("pause: %s", reason or "off")
                paused_for = reason

            table = state.get("table") or {}
            if table and (MOOD.update(table) or fresh or time.monotonic() - mood_sent > MOOD_RESEND):
                mood_sent = time.monotonic()
                table["mood"] = mood_payload()
                await poker.post("/api/arena/mood", json={"mood": table["mood"]})
                for key, kind in MOOD.events:
                    # Тильт разбирает Kara.
                    why = (MOOD.state.get(key) or {}).get("why") or "a rough stretch"
                    director.beat("tilt", booth.task_tilt(CHARS[key]["short"], kind, why),
                                  [(COHOST, MOOD.cast(key, kind), emotion(kind))],
                                  timeout=5.0, must=kind == "tilt", max_lines=2)
                MOOD.events.clear()
            if state.get("live") and table:
                tour = state.get("tournament")
                leaders = state.get("leaders") or []
                if tour and tour.get("phase") == "running":
                    # В турнире «лидер» — у кого больше фишек сейчас.
                    caster.tour_hand = int(tour.get("hand") or 0) + 1
                    leaders = [{"name": s["name"]} for s in sorted(
                        (s for s in table.get("seats", []) if s), key=lambda s: -s.get("stack", 0))]
                await show.watch(tour)
                if not tour or tour.get("phase") == "running":
                    await caster.watch(table, leaders)
                    if runout(table):
                        await director.hold()  # следующая карта ждёт, пока комментаторы договорят

            turn = state.get("turn")
            mark = (state.get("hand"), state.get("version"))
            if turn and mark != handled and turn["key"] in CHARS:
                handled = mark
                char = CHARS[turn["key"]]
                started = time.monotonic()
                move = await decide(web, budget, char, turn, state["view"])
                # Персонаж «думает»: трудное решение дольше, у каждого свой темп.
                # Долгое раздумье заполнит filler — ему видно, когда будет ход.
                think = max(MIN_THINK, think_time({**char, "tempo": char["tempo"] * SPIRIT.tempo(char["key"])},
                                                  move["ctx"]))
                # Игроки молчат: что они задумали, объясняет комментатор. Будка пишет
                # это, пока персонаж думает, — в эфир реплика выйдет сразу после хода.
                talk = worth(move["ctx"])
                if move["action"] == "call" and move["ctx"].get("facing_allin"):
                    talk = None  # колл олл-ина ведёт Caster: мгновенный отсчёт с шансами и отклик Kara
                early = None
                share_turn(mark, char, move, think, talk)
                if talk and booth.usable():
                    task = booth.task_move(char, move, seat_named(state.get("table") or {}, char["name"]), think)
                    early = asyncio.create_task(director.write("move", task, timeout=min(25.0, think + 10.0),
                                                               max_lines=2, urgent=True))
                filler.expect(started + think, talk=bool(talk))
                await director.wait_air(8.0, other_air())
                await asyncio.sleep(max(0.0, think - (time.monotonic() - started)))
                r = await poker.post("/api/arena/act", json={
                    "key": char["key"], "action": move["action"], "amount": move["amount"]})
                filler.expect(0)
                share_turn(mark, char, move, think, talk, acted=r.status_code == 200, rejected=r.status_code != 200)
                if r.status_code != 200:
                    log.warning("act rejected: %s", r.text[:200])
                    if early:
                        early.cancel()
                    fallback_move = "check" if state["view"]["you"].get("canCheck") else "fold"
                    await poker.post("/api/arena/act", json={"key": char["key"], "action": fallback_move})
                    continue
                if talk:
                    director.drop_optional()  # недописанное о раздумье уже не к месту
                    ctx, topic_, must = move["ctx"], talk[0], talk[1]

                    def fallback(ctx=ctx, char=char, topic_=topic_) -> list[tuple]:
                        said = explain(char, ctx, force=True)
                        return [(CASTER, said[0], emotion(topic_))] if said else []
                    director.queue(lambda early=early, fallback=fallback: director.settle(early, 2.0, fallback),
                                   must=must)
                continue
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("poker: %s", e)
            await asyncio.sleep(3)
        await asyncio.sleep(POLL)


# ------------------------------------------------------------------- проба

SAMPLE_VIEW = {
    "hand": 42, "street": "flop", "button": 3, "pot": 750, "board": ["Kh", "7c", "2d"],
    "seats": [
        {"seat": 0, "name": "Jennifer Harmless", "stack": 9650, "bet": 0, "inHand": True, "folded": False, "cards": ["xx", "xx"]},
        {"seat": 1, "name": "Phil Hellmouth", "stack": 9900, "bet": 0, "inHand": True, "folded": True, "cards": []},
        {"seat": 2, "name": "Daniel Negreanoo", "stack": 10000, "bet": 0, "inHand": True, "folded": True, "cards": []},
        {"seat": 3, "name": "HERO", "stack": 9650, "bet": 0, "inHand": True, "folded": False, "cards": ["As", "Kd"]},
        {"seat": 4, "name": "Chris Moneytaker", "stack": 9950, "bet": 0, "inHand": True, "folded": True, "cards": []},
        {"seat": 5, "name": "Tom Dwarn", "stack": 9500, "bet": 250, "inHand": True, "folded": False, "cards": ["xx", "xx"]},
    ],
    "log": [{"id": 1, "text": "Hand #42"}, {"id": 2, "text": "Tom Dwarn: raises to 250"},
            {"id": 3, "text": "Jennifer Harmless: calls 250"}, {"id": 4, "text": "HERO: calls 250"},
            {"id": 5, "text": "Flop: K♥ 7♣ 2♦"}, {"id": 6, "text": "Jennifer Harmless: checks"},
            {"id": 7, "text": "Tom Dwarn: bets 250"}],
    "chat": [{"id": 8, "name": "Tom Dwarn", "text": "You gonna fold again? It's getting old."}],
    "you": {"seat": 3, "stack": 9650, "toCall": 250, "canCheck": False, "canRaise": True, "minRaiseTo": 500,
            "maxRaiseTo": 9650},
}


async def probe() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    budget = Budget()
    voice = Voice()
    async with httpx.AsyncClient() as client:
        for char in CHARACTERS:
            view = json.loads(json.dumps(SAMPLE_VIEW))
            for s in view["seats"]:
                if s["name"] == "HERO" or s["name"] == char["name"]:
                    s["name"] = char["name"] if s["seat"] == 3 else "Phil Ivory"
            started = time.monotonic()
            move = await decide(client, budget, char, {"strength": 0.86, "made": "Pair of Kings"}, view)
            said = explain(char, move["ctx"], force=True)
            print(f"{char['key']:11s} {time.monotonic() - started:4.1f}s {move['action']:6s} {move['amount'] or '':6} "
                  f"think {think_time(char, move['ctx']):4.1f}s | {said[0] if said else ''}")
    for who in [CASTER, COHOST]:
        got = await voice.say(f"This is {who['name']}. [chuckle] Welcome to AI Poker Night!", who, "joy")
        if got:
            (DATA / f"probe-{who['key']}.ogg").write_bytes(got[0])
    print(f"today ${budget.spent():.5f}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if "--prompt" in sys.argv:
        char = CHARACTERS[0]
        view = json.loads(json.dumps(SAMPLE_VIEW))
        view["seats"][3]["name"] = char["name"]
        print(situation(char, {"strength": 0.86, "made": "Pair of Kings"}, view, options(view)))
        print(json.dumps({k: v[2] for k, v in options(view).items()}, indent=1))
        return
    asyncio.run(probe() if "--probe" in sys.argv else run())


if __name__ == "__main__":
    main()
