"""Будка комментаторов на Claude: что сказать в эфир, решает модель.

Раньше Norman Chatt и Kara Spott говорили только шаблонами (commentary.py,
filler.py, banter.py, show.py): полсотни перепалок по кругу, одна и та же
шутка через час, «чистый блеф» у того, кто на 90 % впереди. Теперь реплики
пишет Claude (`claude -p` по подписке хозяина, как в Verbose), а шаблоны
остались запасным путём: модель не успела, ошиблась или вышел лимит — звучит
шаблон, эфир не замолкает.

Заход к модели:
- системный промпт (BIBLE) — постоянный: шоу, оба ведущих и их отношения,
  десять персонажей, форматы турниров, графика на экране, правила речи под синтез голоса, формат ответа;
- бриф (brief) — что сейчас: стол (у каждого карты словами, собранная
  комбинация и дро — посчитаны в hands.py, не моделью — шансы, стеки в ББ, кто
  думает), ход раздачи, история турнира (вылеты, большие раздачи, статистика,
  тильт, серия) и последние реплики эфира: чтобы не повторяться и было на что
  сослаться;
- задание (task_*) — какой это момент, кто говорит и сколько на него эфира;
- ответ — JSON {"lines": [{"who": "n"|"k", "emo": …, "text": …}]}: одна
  реплика или короткий обмен. Пустой список — «сказать нечего», и это честно.

Скорость: sonnet без раздумий отвечает за 2–3 с. Процессы CLI греются заранее
(WARM штук ждут вопрос на stdin), и на заход уходит только время модели.
Объяснение хода пишется, пока персонаж «думает», реплику в тишину начинаем
писать до того, как пауза станет заметной (Director в agents.py, filler.py).

Подписка Max общая с мостом и Verbose, поэтому потолки: заходов в час
(PER_HOUR, тишину добиваем, только пока занято меньше FILL_SHARE) и в сутки
(PER_DAY). Потолок, три ошибки подряд или протухший вход — будка отдыхает,
говорят шаблоны. Счёт по дням — $ARENA_DATA/booth.json (цена условная, по
прайсу API).

Эфир публичный: перед каждым запуском CLI стираем почту хозяина из кэша
учётки (hide_owner, как в Verbose). Инструментов у модели нет вовсе, чужого
текста в брифе нет — только стол.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import logging
import os
import random
import re
import signal
import time
from collections import deque
from pathlib import Path

from banter import SOUNDS, untag
from characters import CHARACTERS
from filler import STYLE_SHORT
from hands import board_words, cards_words, draws, hole_words, log_words, made

log = logging.getLogger("arena.booth")

CLAUDE_BIN = os.environ.get("ARENA_CLAUDE", "/usr/local/bin/claude")
ON = os.environ.get("ARENA_BOOTH", "1") != "0"
MODEL = os.environ.get("ARENA_BOOTH_MODEL", "sonnet")
WARM = int(os.environ.get("ARENA_BOOTH_WARM", "2"))
PER_HOUR = int(os.environ.get("ARENA_BOOTH_PER_HOUR", "400"))
PER_DAY = int(os.environ.get("ARENA_BOOTH_PER_DAY", "4000"))
FILL_SHARE = 0.8        # тишину модель добивает, пока занято меньше этой доли часового потолка
DATA = Path(os.environ.get("ARENA_DATA", "/data"))
WORKDIR = Path(os.environ.get("ARENA_BOOTH_DIR", "/tmp/booth"))
ACCOUNT = Path.home() / ".claude.json"
OWNER_FIELDS = ("emailAddress", "organizationName", "displayName", "fullName")
PROFILE_GAP_MS = 12 * 3600 * 1000
WARM_TTL = 480          # прогретый процесс живёт не дольше: токен входа успевает протухнуть
IDLE_COOL = 120         # стол не играет столько секунд — прогретые не держим
REST = 180              # отдых после FAILS ошибок подряд
FAILS = 3
WPS = 2.6               # слов в секунду у голоса: эфирное время → длина реплики

EMOS = {"joy", "happy", "smug", "think", "bored", "sad", "shock", "angry", "nervous", ""}
WHO = {"n": "n", "norman": "n", "k": "k", "kara": "k"}
NAME = {"n": "Norman", "k": "Kara", "caster": "Norman", "cohost": "Kara"}


# ------------------------------------------------------------------ промпт

def _cast_sheet() -> str:
    rows = []
    for c in CHARACTERS:
        rows.append(f"- {c['short']}: {c['name']}, \"{c['nickname']}\" ({c['pronoun']}). {c['bio']} "
                    f"How {c['pronoun']} plays: {c['style']} In one line: {STYLE_SHORT.get(c['key'], '')}")
    return "\n".join(rows)


BIBLE = f"""You are the writers' room behind the booth of AI Poker Night, a live YouTube stream that runs around the clock. Ten cartoon caricatures of poker legends play no-limit hold'em freezeout tournaments against each other, and two hosts call the action. Most events seat six of them and the rest sit out; some are a heads-up duel of two, one is a full ring of all ten, and some come with a twist: a bounty on every head, starting stacks drawn at random, blinds racing up. Every event pays series points, and the series table is the long story of the show. Whatever you write is spoken aloud by text-to-speech the moment you return it, with subtitles, over a live picture of the table.

THE HOSTS
Norman Chatt ("n") is a walrus and the play-by-play voice. Warm, excitable, loves this game with his whole heart. He calls the action and the people, hypes every big moment, loves a corny pun, and is now and then confidently wrong about the math.
Kara Spott ("k") is a snow leopard and the analyst. Dry, quick and precise: odds, reads, tendencies, stack pressure, tilt. She deflates Norman's hype, corrects his math and teases him, and plainly enjoys him and the game.
They are old friends and it shows: they argue about who will win, bet coffee on it, bring back earlier moments, and have running bits. When both speak it is a real exchange: each line answers the one before it.

THE PLAYERS (caricatures, not real people; always call them by the short name: Dwarn, never "durrrr"; never first names, two of them are Phil)
{_cast_sheet()}
The players never speak on this show. Don't quote them or put words in their mouths; talk about what they do, how they play and how they look.
Every player sits down to each tournament in a mood of the day (cocky after a title, rattled after going out first, out for revenge on whoever knocked them out, bored, playful...); the brief lists them under MOODS. It changes how they play: a cocky player bets bigger, a cautious one folds more. The hosts pick up on it the way you'd notice body language: now and then, when a move or a moment shows it, or when someone isn't their usual self. Never run through the list, and not every hand.

WHAT THE VIEWER SEES
Everyone's hole cards (like TV hole cams), the board, the stacks, the pot and each player's live chance to win. The players can't see each other's cards, the booth can. That's the fun: you know who is bluffing, who is walking into a trap and who is drawing dead.
Graphics come up on screen only while a host talks about them: the chip counts, one player's card, the series standings, what's coming up next, the series race chart, the results and highlights between events. A line that carries a scene puts that graphic on screen, so it has to talk about what the graphic shows (who leads and by how much, who is closing in, what's next and why it's fun), not about something else.

HOW IT SHOULD SOUND
- Spoken English, like a real broadcast. Short sentences. Most lines are 6 to 16 words, never more than 28.
- Every line has to add something: the reason behind a move, what a player is representing, what the other one needs, how the tournament just changed, a callback, a joke born from this moment and these characters. No empty filler like "what a moment" or "let's see what happens".
- Facts come only from the brief: cards, hands, amounts, percentages, stats, history. Never invent a card, a number, a past hand, a result or a future card. If a percentage isn't in the brief, don't state one. Trust the brief's hand descriptions, don't work hands out yourself. Who is ahead and by how much comes only from the brief's percentages: never judge kickers or who is "beat" on your own, and don't invent a difference between two hands the brief describes the same way.
- Say hands in words ("pocket kings", "ace-queen suited", "a flush draw", "two pair, jacks and fives"). Amounts as digits with commas ("9,400", never spelled out) or in big blinds; percentages as "44 percent". Never card codes or suit symbols.
- Explain poker for newcomers in passing, never as a lecture. Plain words: no shorthand like "11x", "EV", "SPR", "3-bet pot". Say "all in", "shove" or "jam" only when the brief says ALL IN.
- Never repeat a joke, a phrase or a fact from ON AIR RECENTLY: if it already said who holds what, don't say it again, move the story on. Build on it, call back to it, or say something else.
- Vary the openings: don't start with a player's name every time, and don't lean on stock phrases or constructions (top pair top kicker, coin flip, pure value, "he's actually N percent") more than once in a while.
- No stage directions, no emojis, no markdown, no all-caps words, no sound effects spelled out as words ("haha", "ugh", "wow-wow"). A laugh, a sigh or a gasp goes in as a sound tag (SOUNDS below).
- Friendly and PG. Busted players are gone: don't bring them up unless the task does. Never talk about how the show is made (models, prompts, code, the people behind it). No like-and-subscribe unless the task asks.

EMOTION
Each line carries one emotion that drives the host's face and tone of voice: joy, happy, smug, think, bored, sad, shock, angry, nervous, or "" (calm). Match it to the words.

SOUNDS
The voice performs four sounds written in square brackets right where they happen in the text: [laugh], [chuckle], [sigh], [gasp]. Viewers hear them, subtitles hide them. Use one now and then, about one line in four, only when it's earned: Kara's dry [chuckle] at Norman's math, Norman's [gasp] as the river lands, a [sigh] after a bad beat, a real [laugh] at a good joke. Never two in one line, never the same sound twice in a row, no other brackets.

OUTPUT
Only a JSON object, nothing before or after it:
{{"lines":[{{"who":"n","emo":"joy","text":"..."}},{{"who":"k","emo":"smug","text":"[chuckle] ..."}}]}}
Lines go on air in this order. Add "scene" to a line only when the task lists scenes. An empty list is fine when there is honestly nothing worth saying."""


# ------------------------------------------------------------------ процессы CLI

def hide_owner() -> None:
    """Стереть хозяина из кэша учётки CLI перед запуском (см. ~/verbose/server.py).

    CLI сам кладёт модели строку с почтой того, чьей подпиской живёт, а эфир
    слушают чужие люди. Пустая emailAddress — строки нет; свежий
    profileFetchedAt — CLI не сходит за профилем и не впишет её обратно.
    """
    if not Path("/.dockerenv").exists():
        return  # на хосте это учётка моста — там почта нужна, не трогаем (прогон --booth с хоста)
    try:
        raw = json.loads(ACCOUNT.read_text("utf-8"))
        account = raw.get("oauthAccount")
        if not isinstance(account, dict):
            return
        now = int(time.time() * 1000)
        stale = now - int(account.get("profileFetchedAt") or 0) > PROFILE_GAP_MS
        if not stale and not any(account.get(k) for k in OWNER_FIELDS):
            return
        for field in OWNER_FIELDS:
            account[field] = ""
        account["profileFetchedAt"] = now
        tmp = ACCOUNT.with_name(ACCOUNT.name + ".tmp")
        tmp.write_text(json.dumps(raw), "utf-8")
        os.replace(tmp, ACCOUNT)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as e:
        log.warning("owner not hidden in %s: %s", ACCOUNT, e)


def child_env() -> dict[str, str]:
    """Голое окружение: ключи арены процессу модели не нужны. Раздумья выключены — ради скорости."""
    # Вход CLI — долгий токен из окружения контейнера (файла .credentials.json нет).
    keep = ("HOME", "PATH", "LANG", "LC_ALL", "TERM", "CLAUDE_CODE_OAUTH_TOKEN")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env["MAX_THINKING_TOKENS"] = "0"
    return env


def kill(proc: asyncio.subprocess.Process) -> None:
    """Всю группу: у CLI бывают потомки, которые держат вывод открытым."""
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass


class BoothError(Exception):
    pass


class Pool:
    """Прогретые процессы `claude -p`: ждут вопрос на stdin, на один заход — один процесс."""

    def __init__(self, system: str, model: str, warm: int) -> None:
        self.system = system
        self.model = model
        self.warm = warm
        self.ready: list[tuple[asyncio.subprocess.Process, float]] = []
        self.filling = False

    def argv(self) -> list[str]:
        return [CLAUDE_BIN, "-p", "--input-format", "stream-json",
                "--output-format", "stream-json", "--verbose",
                "--system-prompt", self.system, "--model", self.model,
                "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                "--disable-slash-commands", "--no-session-persistence"]

    async def spawn(self) -> asyncio.subprocess.Process | None:
        try:
            WORKDIR.mkdir(parents=True, exist_ok=True)
            hide_owner()
            return await asyncio.create_subprocess_exec(
                *self.argv(), cwd=WORKDIR, env=child_env(), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True, limit=8 << 20)
        except OSError as e:
            log.warning("claude cli did not start: %s", e)
            return None

    def _fresh(self, born: float) -> bool:
        return time.monotonic() - born < WARM_TTL

    async def fill(self) -> None:
        """Держать WARM прогретых; остывших и умерших — выкинуть."""
        if self.filling:
            return
        self.filling = True
        try:
            keep = []
            for proc, born in self.ready:
                if proc.returncode is None and self._fresh(born):
                    keep.append((proc, born))
                else:
                    kill(proc)
            self.ready = keep
            while len(self.ready) < self.warm:
                proc = await self.spawn()
                if not proc:
                    break
                self.ready.append((proc, time.monotonic()))
        finally:
            self.filling = False

    def cool(self) -> None:
        for proc, _ in self.ready:
            kill(proc)
        self.ready = []

    async def ask(self, prompt: str, timeout: float) -> dict:
        """Один заход: событие result от CLI. Процесс после ответа гасим — он своё отслужил."""
        proc = None
        while self.ready:
            p, born = self.ready.pop(0)
            if p.returncode is None and self._fresh(born):
                proc = p
                break
            kill(p)
        if proc is None:
            proc = await self.spawn()  # холодный: плюс секунда-две на запуск
        if proc is None:
            raise BoothError("cli did not start")
        try:
            msg = {"type": "user", "message": {"role": "user", "content": prompt}}
            proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()
            return await asyncio.wait_for(self._result(proc), timeout)
        except (BrokenPipeError, ConnectionResetError) as e:
            raise BoothError(f"cli pipe: {e}") from e
        finally:
            kill(proc)
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(proc.wait(), 2.0)

    @staticmethod
    async def _result(proc: asyncio.subprocess.Process) -> dict:
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise BoothError(f"cli exited ({proc.returncode})")
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("type") == "result":
                return msg


# ------------------------------------------------------------------ ответ

CAPS = re.compile(r"\b[A-Z]{3,}\b")
KEEP_CAPS = {"USA", "WSOP", "TV"}
JUNK = re.compile(r"[*_#`~\[\]<>]|[\U0001F000-\U0001FFFF☀-➿️]")
TAG = re.compile(r"\[\s*([A-Za-z ]{2,20}?)\s*\]")
SOUND = re.compile(r"(\[(?:" + "|".join(SOUNDS) + r")\])")


def sounds(text: str) -> str:
    """Метки звуков для голоса: свои оставить (одну на реплику), чужие скобки — вон."""
    kept = []

    def keep(m: re.Match) -> str:
        tag = m.group(1).lower()
        if tag in SOUNDS and not kept:
            kept.append(tag)
            return f"[{tag}]"
        return " "
    return TAG.sub(keep, text)


def clean(text: str) -> str:
    """Реплика под голос: без разметки, эмодзи и капса; мастям — слова."""
    for sign, word in (("♠", " of spades"), ("♥", " of hearts"), ("♦", " of diamonds"), ("♣", " of clubs")):
        text = text.replace(sign, word)
    parts = SOUND.split(sounds(text))  # метки звуков — нечётные куски, их JUNK не трогает
    text = "".join(p if i % 2 else JUNK.sub("", p) for i, p in enumerate(parts))
    text = CAPS.sub(lambda m: m.group(0) if m.group(0) in KEEP_CAPS else m.group(0).capitalize(), text)
    text = re.sub(r"\s+", " ", text).strip().strip("\"'“”").strip()
    words = text.split()
    if len(words) > 40:
        cut = " ".join(words[:40])
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[:end + 1] if end > 20 else cut + "."
    return text


def parse(raw: str, max_lines: int, scenes: set[str] | None = None) -> list[dict] | None:
    """JSON модели → [{who, text, emo, scene}] или None, если ответ не разобрать."""
    raw = (raw or "").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    items = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    out = []
    for item in items[:max_lines]:
        if not isinstance(item, dict):
            continue
        who = WHO.get(str(item.get("who", "")).strip().lower())
        text = clean(str(item.get("text") or ""))
        if not who or len(untag(text)) < 2:
            continue
        emo = str(item.get("emo") or "").strip().lower()
        scene = str(item.get("scene") or "").strip()
        out.append({"who": who, "text": text, "emo": emo if emo in EMOS else "",
                    "scene": scene if scenes and scene in scenes else ""})
    return out


# ------------------------------------------------------------------ счёт

class Ledger:
    """Заходы по дням (UTC): сколько, сколько удачных, опоздавших, секунд и условных долларов."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self.data = json.loads(path.read_text())
        except (OSError, ValueError):
            self.data = {}

    @staticmethod
    def today() -> str:
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    def calls(self) -> int:
        return int(self.data.get(self.today(), {}).get("calls", 0))

    def add(self, kind: str, outcome: str, seconds: float, usd: float, note: str = "", usage: dict | None = None) -> None:
        day = self.data.setdefault(self.today(), {"calls": 0, "ok": 0, "late": 0, "fail": 0, "seconds": 0.0,
                                                  "usd": 0.0, "kinds": {}})
        # Токены: сколько взято из кэша (постоянный промпт), сколько записано в него (бриф), сколько сказано.
        for key, field in (("cached", "cache_read_input_tokens"), ("written", "cache_creation_input_tokens"),
                           ("fresh", "input_tokens"), ("out", "output_tokens")):
            day[key] = day.get(key, 0) + int((usage or {}).get(field) or 0)
        day["calls"] += 1
        day[outcome] = day.get(outcome, 0) + 1
        day["seconds"] = round(day["seconds"] + seconds, 1)
        day["usd"] = round(day["usd"] + usd, 5)
        k = day["kinds"].setdefault(kind, {"calls": 0, "ok": 0})
        k["calls"] += 1
        k["ok"] += outcome == "ok"
        if note:
            day["last_error"] = note[:200]
        for old in sorted(self.data)[:-14]:
            self.data.pop(old, None)
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1))
            tmp.replace(self.path)
        except OSError:
            pass


# ------------------------------------------------------------------ будка

def _short(name: str, by_name: dict) -> str:
    c = by_name.get(name)
    return c["short"] if c else name


def _money(n) -> str:
    return f"{int(n or 0):,}"


def spoken_title(title: str) -> str:
    return (title or "").replace("#", "").replace(" · ", ", ")


class Booth:
    def __init__(self, bible: str = BIBLE, wps: float = WPS, pace: float = 1.0) -> None:
        """bible — постоянный промпт шоу (у русской дорожки свой, ru.BIBLE); wps — темп голоса, слов в секунду;
        pace — во сколько раз дольше ждать модель (по-русски, кириллицей, она пишет примерно в полтора раза дольше)."""
        self.on = ON and Path(CLAUDE_BIN).exists()
        self.pool = Pool(bible, MODEL, WARM)
        self.wps = wps
        self.pace = pace
        self.muted = False         # дорожку эфира сейчас никто не смотрит — будка молчит
        self.ledger = Ledger(DATA / "booth.json")
        self.by_name = {c["name"]: c for c in CHARACTERS}
        self.by_key = {c["key"]: c for c in CHARACTERS}
        self.state: dict = {}
        self.stats = None          # filler.Stats — кто сколько играет, рейзит, выигрывает
        self.mood = None           # mood.Mood — кто на взводе
        self.spirit = None         # spirit.Spirit — с каким настроением сел на турнир
        self.aired: deque[tuple[str, str]] = deque(maxlen=14)
        self.story: deque[str] = deque(maxlen=10)
        self.stamps: deque[float] = deque()
        self.fails = 0
        self.rest_until = 0.0
        self.lat = 3.0             # сколько обычно идёт заход, с — отсюда «начинать заранее»
        self.live_at = 0.0
        self.filling: asyncio.Task | None = None  # держим ссылку: задачу без ссылки может собрать сборщик
        if not self.on:
            log.warning("booth off (ARENA_BOOTH=%s, cli %s): templates only", ON, Path(CLAUDE_BIN).exists())
        else:
            log.info("booth on: %s, warm %d, cap %d/h %d/day", MODEL, WARM, PER_HOUR, PER_DAY)

    # ------------------------------------------------------------ снаружи

    def update(self, state: dict) -> None:
        """Свежий снимок из раннера; стол играет и дорожку смотрят — держим процессы прогретыми."""
        self.state = state
        if not self.on:
            return
        now = time.monotonic()
        if state.get("live") and not self.muted:
            self.live_at = now
            if len(self.pool.ready) < self.pool.warm and not self.pool.filling and now >= self.rest_until:
                self.filling = asyncio.get_running_loop().create_task(self.pool.fill())
        elif self.pool.ready and now - self.live_at > IDLE_COOL:
            self.pool.cool()

    def heard(self, who: str, text: str) -> None:
        """Что ушло в эфир — модель видит последние реплики и не повторяется."""
        self.aired.append((NAME.get(who, who), text))

    def remember(self, text: str) -> None:
        """Заметный момент турнира — для отсылок («помнишь раздачу 9?»)."""
        self.story.append(text)

    def usable(self, optional: bool = False) -> bool:
        if not self.on or self.muted or time.monotonic() < self.rest_until:
            return False
        now = time.monotonic()
        while self.stamps and now - self.stamps[0] > 3600:
            self.stamps.popleft()
        cap = PER_HOUR * (FILL_SHARE if optional else 1.0)
        return len(self.stamps) < cap and self.ledger.calls() < PER_DAY

    def lead(self) -> float:
        """За сколько секунд до нужного момента начинать писать (модель + голос)."""
        return self.lat + 1.0

    async def write(self, kind: str, task: str, timeout: float, *, max_lines: int = 4,
                    optional: bool = False, scenes: set[str] | None = None) -> list[dict] | None:
        """Реплики от модели или None (не вышло — пусть звучит шаблон). [] — модель решила промолчать."""
        if not self.usable(optional):
            return None
        prompt = f"{self.brief()}\n\nTASK\n{task}"
        timeout *= self.pace
        started = time.monotonic()
        self.stamps.append(started)
        try:
            msg = await self.pool.ask(prompt, timeout)
        except asyncio.TimeoutError:
            self._fail(kind, "late", started, f"no answer in {timeout:.1f}s")
            return None
        except BoothError as e:
            self._fail(kind, "fail", started, str(e))
            return None
        took = time.monotonic() - started
        usd = float(msg.get("total_cost_usd") or 0.0)
        if msg.get("is_error"):
            self._fail(kind, "fail", started, str(msg.get("result") or msg.get("subtype") or "error"), usd)
            return None
        lines = parse(str(msg.get("result") or ""), max_lines, scenes)
        if lines is None:
            self._fail(kind, "fail", started, "unreadable: " + str(msg.get("result"))[:120], usd)
            return None
        self.fails = 0
        self.lat = 0.8 * self.lat + 0.2 * took
        self.ledger.add(kind, "ok", took, usd, usage=msg.get("usage"))
        log.info("booth %s %.1fs: %s", kind, took,
                 " / ".join(f"{l['who']}[{l['emo']}] {l['text']}" for l in lines) or "(nothing)")
        return lines

    def _fail(self, kind: str, outcome: str, started: float, note: str, usd: float = 0.0) -> None:
        took = time.monotonic() - started
        self.ledger.add(kind, outcome, took, usd, note)
        self.fails += 1
        low = note.lower()
        rest = 0.0
        if any(w in low for w in ("oauth", "401", "authenticat", "login", "credential")):
            rest = 600.0   # вход протух: сторож пересоздаст контейнер (tools/creds-guard.sh)
        elif any(w in low for w in ("429", "rate limit", "usage limit", "overloaded", "529")):
            rest = 900.0
        elif self.fails >= FAILS:
            rest = REST
        if rest:
            self.rest_until = time.monotonic() + rest
            self.fails = 0
            self.pool.cool()
            log.warning("booth rests %.0fs after %s: %s", rest, kind, note[:200])
        else:
            log.warning("booth %s %s %.1fs: %s", kind, outcome, took, note[:200])

    # ------------------------------------------------------------ бриф

    def brief(self) -> str:
        st = self.state or {}
        table = st.get("table") or {}
        tour = st.get("tournament") or {}
        parts = [self._now(table, tour), self._story(table, tour), self._aired()]
        return "\n\n".join(p for p in parts if p)

    def _now(self, table: dict, tour: dict) -> str:
        out = ["NOW"]
        phase = tour.get("phase")
        lv = tour.get("level") or {}
        event = tour.get("event") or {}
        if phase == "running":
            ante = f", ante {_money(lv['ante'])}" if lv.get("ante") else ""
            nxt = lv.get("next") or {}
            up = (f"; blinds go up in {lv.get('handsLeft')} hand{'s' if lv.get('handsLeft') != 1 else ''}"
                  + (f" to {_money(nxt.get('sb'))}/{_money(nxt.get('bb'))}" if nxt else "")) if lv.get("handsLeft") else ""
            out.append(f"{spoken_title(event.get('title', 'Tournament'))}, level {lv.get('n', 1)}: blinds "
                       f"{_money(lv.get('sb'))}/{_money(lv.get('bb'))}{ante}{up}. "
                       f"{tour.get('left', '?')} of {tour.get('entrants') or len(tour.get('players') or []) or 6} players left.")
            out += self._format(tour)
        elif phase == "break":
            nxt = (tour.get("schedule") or [{}])[0]
            left = max(0, round(((nxt.get("at") or 0) / 1000 - (tour.get("now") or time.time() * 1000) / 1000) / 60))
            out.append(f"BREAK between tournaments. Next: {spoken_title(nxt.get('title', 'the next event'))} "
                       f"in about {left} minutes, {nxt.get('field', '?')} players, "
                       + ("stacks drawn at random" if nxt.get("mystery") else f"{_money(nxt.get('stack'))} chips each")
                       + f", blinds up every {nxt.get('handsPerLevel', '?')} hands "
                       f"({nxt.get('formatTitle') or nxt.get('format') or ''}).")
            if nxt.get("format") != "classic" and nxt.get("blurb"):
                out.append(f"The twist: {nxt['blurb']}")
            if nxt.get("lineup"):
                out.append("Lineup: " + ", ".join(self._short(k) for k in nxt["lineup"]) + ".")
            if event.get("matchupText"):
                out.append(f"Why these two: {event['matchupText']}")
            return "\n".join(out)
        seats = [s for s in (table.get("seats") or []) if s and s.get("name") in self.by_name]
        if not seats:
            return "\n".join(out)
        bb = int(table.get("bb") or 100) or 100
        hand = int(tour.get("hand") or 0) + 1 if phase == "running" else table.get("hand")
        street = table.get("street") or "waiting"
        board = table.get("board") or []
        head = f"Hand {hand}, {street}."
        if board:
            head += f" Board: {board_words(board)}."
        if table.get("pot"):
            head += f" Pot: {_money(table['pot'])}."
        out.append(head)
        n = len(table.get("seats") or [])
        button = table.get("button", -1)
        dealt = sorted((s for s in seats if s.get("inHand")), key=lambda s: (s["seat"] - button) % max(n, 1))
        pos = {}
        if len(dealt) == 2:
            pos = {dealt[0]["seat"]: "button, small blind", dealt[1]["seat"]: "big blind"}
        elif len(dealt) >= 3:
            pos = {dealt[0]["seat"]: "button", dealt[1]["seat"]: "small blind", dealt[2]["seat"]: "big blind"}
        live = [s for s in dealt if not s.get("folded")]
        out.append("Seats, in order from the button:")
        busted = []
        for s in sorted(seats, key=lambda s: (s["seat"] - button) % max(n, 1)):
            c = self.by_name[s["name"]]
            if not s.get("inHand") and not s.get("stack"):
                busted.append(c["short"])
                continue
            bits = [f"{_money(s.get('stack'))} chips ({int(s.get('stack', 0)) // bb} big blinds)"]
            if s["seat"] in pos:
                bits.append(pos[s["seat"]])
            cards = s.get("cards") or []
            if s.get("inHand") and hole_words(cards):
                hw = f"{hole_words(cards)} ({cards_words(cards)})"
                if s.get("folded"):
                    bits.append(f"folded {hole_words(cards)}")
                else:
                    bits.append(hw)
                    m = made(cards, board)
                    if m:
                        bits.append(f"has {m}")
                    d = draws(cards, board)
                    if d:
                        bits.append("drawing: " + ", ".join(d))
                    eq = s.get("equity")
                    if isinstance(eq, (int, float)) and len(live) >= 2:
                        bits.append(f"{round(eq * 100)}% to win right now")
                    if s.get("allIn"):
                        bits.append("ALL IN")
                    elif s.get("bet"):
                        bits.append(f"has bet {_money(s['bet'])} this street")
            if s["seat"] == table.get("actor") and not s.get("folded"):
                bits.append("TO ACT NOW, thinking")
            if self.mood:
                t = float((self.mood.state.get(c["key"]) or {}).get("tilt") or 0)
                if t >= 0.35:
                    bits.append("tilted" if t >= 0.6 else "annoyed")
            out.append(f"- {c['short']}: " + "; ".join(bits))
        if busted:
            places = {b.get("key"): b.get("place") for b in tour.get("busts") or []}
            out.append("Out of the tournament: " + ", ".join(
                f"{b} ({self._ordinal(places.get(self._key(b)))})" if places.get(self._key(b)) else b for b in busted))
        this = self._hand_log(table)
        if this:
            out.append("This hand so far:")
            out += [f"  {line}" for line in this[-14:]]
        return "\n".join(out)

    def _short(self, key: str, name: str = "") -> str:
        return self.by_key.get(key, {}).get("short") or name or key

    def _format(self, tour: dict) -> list[str]:
        """Формат идущего турнира и его механика: дуэль, нокауты, стеки жребием, кто отдыхает."""
        event = tour.get("event") or {}
        players = tour.get("players") or []
        out = []
        if event.get("format") and event.get("format") != "classic":
            out.append(f"Format: {event.get('formatTitle')}. {event.get('blurb', '')}".strip())
        if event.get("matchupText"):
            out.append(f"Why these two: {event['matchupText']}")
        if event.get("bounty"):
            heads = [f"{self._short(p['key'], p.get('name', ''))} {p['kos']}" for p in sorted(players, key=lambda p: -p.get("kos", 0))
                     if p.get("kos")]
            out.append("Bounties taken so far (each one is a bonus series point): " + (", ".join(heads) or "none yet") + ".")
        if event.get("mystery") and players:
            out.append("Starting stacks were drawn at random: " + ", ".join(
                f"{self._short(p['key'], p.get('name', ''))} {_money(p.get('start'))}"
                for p in sorted(players, key=lambda p: -p.get("start", 0))) + ".")
        out_keys = tour.get("sittingOut") or []
        if out_keys:
            out.append("Sitting this event out: " + ", ".join(self._short(k) for k in out_keys) + ".")
        return out

    def _coming(self, tour: dict) -> str:
        """Что дальше в расписании: номер, формат, сколько игроков, через сколько минут."""
        now = (tour.get("now") or time.time() * 1000) / 1000
        rows = []
        for s in (tour.get("schedule") or [])[:3]:
            mins = max(0, round(((s.get("at") or 0) / 1000 - now) / 60))
            bits = [f"{spoken_title(s.get('title', ''))} in about {mins} minutes", f"{s.get('field', '?')} players"]
            if s.get("lineup") and len(s["lineup"]) <= 6:
                bits.append("lineup " + ", ".join(self._short(k) for k in s["lineup"]))
            if s.get("format") != "classic" and s.get("blurb"):
                bits.append(s["blurb"].rstrip("."))
            if s.get("matchupText"):
                bits.append(s["matchupText"].rstrip("."))
            rows.append(" (".join([bits[0], "; ".join(bits[1:])]) + ")")
        return "Coming up: " + "; then ".join(rows) + "." if rows else ""

    def _key(self, short: str) -> str:
        return next((c["key"] for c in CHARACTERS if c["short"] == short), "")

    @staticmethod
    def _ordinal(n) -> str:
        return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th") if n else ""

    def _hand_log(self, table: dict) -> list[str]:
        lines = [l["text"] for l in table.get("log") or []]
        start = max((i for i, t in enumerate(lines) if t.startswith("Hand #")), default=-1)
        out = []
        for text in lines[start + 1:]:
            text = log_words(text)
            for name, c in self.by_name.items():
                text = text.replace(name, c["short"])
            out.append(text)
        return out

    def _story(self, table: dict, tour: dict) -> str:
        out = []
        here = {s["name"] for s in (table.get("seats") or []) if s and (s.get("stack") or s.get("inHand"))}
        busts = tour.get("busts") or []
        if busts and tour.get("phase") == "running":
            out.append("Busted this tournament: " + "; ".join(
                f"{self.by_key.get(b.get('key'), {}).get('short', b.get('name'))} {self._ordinal(b.get('place'))}"
                f" on hand {b.get('hand')}"
                + (f", knocked out by {self.by_key.get(b.get('by'), {}).get('short', '')}" if b.get("by") else "")
                for b in busts))
        if self.story:
            out.append("Moments so far (oldest first):")
            out += [f"- {m}" for m in self.story]
        st = self.stats
        if st is not None and st.total_hands() >= 5 and tour.get("phase") != "break":
            rows = []
            for name in sorted(st.hands, key=lambda n: -st.hands[n]):
                if name not in here or name not in self.by_name:
                    continue
                h = st.hands[name]
                rows.append(f"{self.by_name[name]['short']} played {st.vpip.get(name, 0)} of {h} hands, "
                            f"{st.raises.get(name, 0)} bets or raises, won {st.wins.get(name, 0)} pots")
            if rows:
                out.append("Tonight's stats (since the booth came on): " + "; ".join(rows) + ".")
        if self.mood:
            hot = []
            for key, m in self.mood.state.items():
                t = float(m.get("tilt") or 0)
                c = self.by_key.get(key)
                if c and t >= 0.35 and c["name"] in here:
                    hot.append(f"{c['short']} {'on tilt' if t >= 0.6 else 'annoyed'} after {m.get('why') or 'losing pots'}")
            if hot:
                out.append("Tilt: " + "; ".join(hot) + ".")
        if self.spirit:
            # В перерыве — настроение на следующий турнир (играют все), в игре — у тех, кто за столом.
            keys = None if tour.get("phase") == "break" else {c["key"] for n, c in self.by_name.items() if n in here}
            moods = self.spirit.brief(keys)
            if moods:
                out.append(f"MOODS this event (show in body language and in how they play; bring one up only now and "
                           f"then): {moods}.")
        standings = tour.get("standings") or []
        if standings:
            out.append("Series standings (points from every event played): " + ", ".join(
                f"{k + 1}. {self._short(r['key'], r.get('name', ''))} {r.get('points', 0)} points in {r.get('events', 0)} events"
                + (f", {r['wins']} title{'s' if r['wins'] != 1 else ''}" if r.get("wins") else "")
                for k, r in enumerate(standings[:6])) + ".")
            fresh = [c["short"] for c in CHARACTERS if c["key"] not in {r["key"] for r in standings}]
            if fresh:
                out.append("New to the series, no events played yet: " + ", ".join(fresh) + ".")
        race = tour.get("race") or {}
        if race.get("lines") and len(race.get("events") or []) >= 2:
            out.append(f"Series race over the last {len(race['events'])} events (points gained): " + ", ".join(
                f"{self._short(r['key'], r.get('name', ''))} +{r['points'][-1] - r['points'][0]}" for r in race["lines"]) + ".")
        coming = self._coming(tour)
        if coming:
            out.append(coming)
        history = tour.get("history") or []
        if history:
            out.append("Past winners: " + ", ".join(
                f"event {r.get('no')} {self.by_key.get(r.get('winner'), {}).get('short', r.get('winnerName', '?'))}"
                for r in history[:4]) + ".")
        return "STORY SO FAR\n" + "\n".join(out) if out else ""

    def _aired(self) -> str:
        if not self.aired:
            return ""
        return ("ON AIR RECENTLY (oldest first; don't repeat any of it, build on it instead)\n"
                + "\n".join(f"{who}: {text}" for who, text in self.aired))

    # ------------------------------------------------------------ задания

    def words(self, seconds: float) -> int:
        return max(6, int(seconds * self.wps))

    def task_move(self, char: dict, move: dict, seat: dict | None, think: float) -> str:
        """Объяснение хода: уходит в эфир сразу после хода, пишется, пока персонаж думает."""
        ctx = move["ctx"]
        him = "her" if char.get("pronoun") == "she" else "him"
        his = "her" if char.get("pronoun") == "she" else "his"
        act = move["action"]
        amount = _money(ctx.get("amount"))
        if act == "fold":
            what = "folds" + (f", facing {_money(ctx.get('to_call'))} to call" if ctx.get("to_call") else "")
        elif act == "check":
            what = "checks"
        elif act == "call":
            what = f"calls {amount}" + (" and that's all in" if ctx.get("to_call", 0) >= ctx.get("stack_before", 1) else "")
        elif act == "allin":
            what = f"moves all in for {amount}"
        else:
            what = (f"raises to {amount}" if ctx.get("street") == "preflop" or ctx.get("to_call")
                    else f"bets {amount}")
        side = {
            "fold": "doesn't like it, gives up",
            "check": "just checks",
            "trap": "thinks he's strong and is slow-playing it, a trap",
            "call": "calls because he doesn't believe the bet or likes the price",
            "draw": "calls to chase a draw",
            "value": "thinks he's ahead and bets for value",
            "open": "opens the pot",
            "semibluff": "bets a draw, a semi-bluff",
            "bluff": "thinks his hand is weak and bets to push others out, a bluff",
            "allin": "shoves",
        }.get(move.get("intent", ""), "")
        if char.get("pronoun") == "she":
            side = side.replace(" he", " she").replace(" his", " her")
        truth, twist = "", ""
        eq = (seat or {}).get("equity")
        table = (self.state or {}).get("table") or {}
        rivals = [x for x in table.get("seats") or [] if x and x is not seat and x.get("inHand")
                  and not x.get("folded") and isinstance(x.get("equity"), (int, float))]
        if isinstance(eq, (int, float)) and rivals:
            top = max(rivals, key=lambda x: x["equity"])
            lead = self.by_name.get(top["name"], {}).get("short", top["name"])
            standing = ("the favorite" if eq >= top["equity"]
                        else f"behind: {lead} is the favorite at {round(top['equity'] * 100)}%")
            truth = f" With every card visible, {char['short']} is {round(eq * 100)}% to win, {standing}."
            # Поворот, ради которого Kara стоит перебить: считаем сами, а не просим модель его найти.
            intent = move.get("intent", "")
            ahead = eq >= top["equity"]
            if intent in ("bluff", "semibluff") and ahead:
                twist = "the 'bluff' is actually the best hand right now"
            elif intent in ("value", "trap") and not ahead and eq < 0.35:
                twist = f"{char['short']} thinks this is the best hand but is well behind"
            elif act == "fold" and ahead and len(rivals) >= 1 and ctx.get("to_call"):
                twist = f"{char['short']} just folded the best hand"
            elif act == "call" and eq < 0.2 and ctx.get("to_call", 0) >= 4 * ctx.get("bb", 100):
                twist = "a big call while way behind"
        must = act == "allin"
        if twist or must:
            kara = (f"Then Kara adds one short line on the twist: {twist}." if twist else
                    "Kara adds one short line: what's at stake with this shove.")
            shape = "2 lines."
        elif random.random() < 0.25:
            kara = ("Kara may add one short line only if she has something new: a tendency from tonight's stats, "
                    "tilt, stack pressure or a callback. Not the percentages again.")
            shape = "1 or 2 lines."
        else:
            kara = "Only Norman speaks this time."
            shape = "Exactly 1 line."
        # Ход похож на настроение дня — иногда (spirit.fits решает, когда) подсказываем связать.
        vibe = self.spirit.fits(char["key"], move) if self.spirit else ""
        vibe = (f"{char['short']}'s mood today: {vibe}. This move fits it; nod to that in a few words. "
                if vibe else "")
        return (f"MOMENT: {char['short']} {what}. This goes on air the instant the move lands (you're seeing it a few "
                f"seconds early). From {his} own seat, not knowing anyone's cards, {char['short']} {side}.{truth}\n"
                f"Norman explains the move in one line (at most 18 words): the cards, the reason, the character. "
                f"{vibe}{kara} "
                f"{'This is an all-in, say it with energy. ' if must else ''}"
                f"Don't predict or reveal what happens next. {shape}")

    FILL_ANGLE = {
        "spot": "the player who is thinking right now: what they hold, what they're facing, what you would do",
        "equity": "who's ahead in this hand right now, and what the one behind needs",
        "stack": "the chip stacks: who's short and has to act soon, who's the big stack pushing people around",
        "stats": "a tendency from tonight's stats: who plays too many hands, who never plays, who keeps raising",
        "history": "a callback to an earlier moment from the story so far",
        "tour": "where the tournament stands: blinds, players left, what the next level does to the short stacks",
        "bio": "one player still at the table: who they are and how that shows tonight",
        "style": "one player's style and how it has shown at this table tonight",
        "joke": "a playful jab at one player, built on what they've actually done tonight",
        "tilt": "the player who's steaming, and what tilt does to their game",
        "vibe": "one player's mood today (MOODS in the brief): how it shows in their play tonight, or how it's not their usual self",
        "tip": "a quick, practical poker tip tied to something that just happened at this table",
        "banter": "the hosts riff with each other about the table: disagree, tease, make a prediction and bet coffee, a running bit",
        "series": "the series standings: who leads the whole series and by how much, who is closing in (the series race), "
                  "and what a good or bad result tonight does to the table",
        "next": "what's coming up after this event: the next formats and their twist (a heads-up duel, the full ring of "
                "all ten, bounties, random stacks, hyper-fast blinds), who plays, and who it suits",
    }
    SOLO = {"spot": "k", "equity": "k", "stats": "k", "tilt": "k", "tip": "k", "history": "k", "series": "k",
            "stack": "n", "vibe": "n", "tour": "n", "bio": "n", "style": "n", "joke": "n", "next": "n"}
    # Угол, у которого своя графика: пока звучит, она на экране (сцена реплики).
    FILL_SCENE = {"stack": "chips", "series": "standings", "next": "schedule"}
    SCREEN = {"chips": "the chip counts table (everyone still in, biggest stack first, with big blinds)",
              "standings": "the series standings table (top of the series with points bars; players at this table highlighted)",
              "schedule": "the 'coming up' card: the next three events with time, format, number of players and the twist",
              "race": "the series race chart: the leaders' running points total over the last dozen events",
              "results": "the final results of the event that just ended", "highlight": "one highlight hand"}

    def focus(self) -> str:
        """Кто думает над ходом и над чем — прямо в задание, чтобы модель не спутала его с тем, кто уже сходил."""
        table = (self.state or {}).get("table") or {}
        seats = table.get("seats") or []
        actor = table.get("actor", -1)
        if not isinstance(actor, int) or not 0 <= actor < len(seats) or not seats[actor]:
            return ""
        s = seats[actor]
        c = self.by_name.get(s["name"])
        if not c:
            return ""
        bet = max((x.get("bet", 0) for x in seats if x), default=0)
        to_call = max(0, bet - s.get("bet", 0))
        bits = [hole_words(s.get("cards") or [])]
        m = made(s.get("cards") or [], table.get("board") or [])
        if m:
            bits.append(f"has {m}")
        bits.append(f"facing {_money(to_call)} to call into a pot of {_money(table.get('pot'))}" if to_call
                    else "nobody has bet yet, can check or bet")
        eq = s.get("equity")
        if isinstance(eq, (int, float)):
            bits.append(f"{round(eq * 100)}% to win right now")
        return f"{c['short']} is the one thinking now: " + ", ".join(b for b in bits if b) + "."

    def fill_scenes(self) -> set[str]:
        """Что /tv умеет показать во время игры: таблицу фишек и карточку игрока за столом."""
        table = (self.state or {}).get("table") or {}
        here = [self.by_name[s["name"]]["key"] for s in table.get("seats") or []
                if s and s.get("name") in self.by_name and (s.get("stack") or s.get("inHand"))]
        return {"chips", "standings", "schedule"} | {f"player:{k}" for k in here}

    def task_fill(self, topic: str, seconds: float, thinking: str = "") -> str:
        """Тишина: одна реплика или короткий обмен на подсказанный угол."""
        angle = self.FILL_ANGLE.get(topic, "whatever is most interesting at the table right now")
        if topic == "spot":
            focus = self.focus()
            if focus:
                angle = f"{focus} Talk about this decision: what they have, what they're up against, what you'd do"
        if topic == "banter":
            shape = f"a quick exchange of 3 or 4 short lines, about {self.words(seconds + 6)} words in all, starting with either host"
        else:
            lead = "Kara" if self.SOLO.get(topic) == "k" else "Norman"
            shape = (f"{lead} says one line (at most {min(24, self.words(seconds))} words); the other host may answer "
                     f"with a few words if it lands better as a two-hander")
        now = f" {thinking} is thinking about the next move." if thinking else ""
        scene = self.FILL_SCENE.get(topic)
        screen = (f"On screen while you talk: {self.SCREEN[scene]}. Talk about what it shows, it's why it's up.\n"
                  if scene else "")
        keys = ", ".join(sorted(k for k in self.fill_scenes() if k.startswith("player:")))
        return (f"FILL: a few seconds of quiet on air.{now}\n"
                f"Talk about: {angle}. Stick to this angle; the live hand has been covered already. Only if the "
                f"brief has nothing for this angle, pick another one that ON AIR RECENTLY hasn't touched.\n"
                f"{screen}"
                f"Shape: {shape}. Front-load the point: the next move may cut in.\n"
                f"Scenes: a line about the chip counts gets scene \"chips\" (the stacks table shows up); about the "
                f"series table, \"standings\"; about what's coming up next, \"schedule\"; about one player, "
                f"\"player:<key>\" (their card shows up). Keys: {keys}. Otherwise no scene.")

    def task_allin(self, said: str) -> str:
        return (f"MOMENT: all in and called. The cards are face up and the board is about to run out. "
                f"Norman just said: \"{said}\"\n"
                f"Kara reacts in one short line (why the caller called, from their hand and character, if it's worth it): the percentages from the brief, the draw the one behind has (only a "
                f"draw the brief lists; don't count outs yourself), or what's at stake (tournament life, the chip "
                f"lead). Norman may answer with a few words. 1 or 2 lines, fast and tense.")

    def task_results(self, facts: str, must: bool) -> str:
        return (f"MOMENT: the hand is over. {facts}\n"
                f"Norman calls the result in one line: who, how much, with what. Kara may add one short line: what "
                f"decided it, how it changes the stacks or the tournament, a callback. "
                f"{'This was a big one, give it energy. ' if must else 'Keep it light, it was a small pot. '}1 or 2 lines.")

    def task_tilt(self, name: str, kind: str, why: str) -> str:
        if kind == "cool":
            return (f"MOMENT: {name} has calmed down after being on tilt ({why}). Kara notes it in one short line; "
                    f"Norman may answer with a few words.")
        return (f"MOMENT: {name} just went on tilt after {why}. The table shows steam on {name}'s face. "
                f"Kara reads it in one line: what tilt will do to {name}'s game. Norman may answer with a few words.")

    def task_event(self, kind: str, facts: str) -> str:
        shapes = {
            "start": "Norman opens the tournament in one or two lines with the facts, and if the format has a twist "
                     "(duel, full ring, bounties, random stacks, hyper blinds) he sells it; Kara adds who to watch "
                     "and why, from the series standings or tonight's story. 2 or 3 lines.",
            "level": "Norman announces the new blinds in one line; Kara may add who this hurts most, by big blinds. "
                     "1 or 2 lines.",
            "bust": "Norman sends the player off in one line with the facts; Kara may add one line about their "
                    "tournament or what it means for the rest. Warm, not mocking. 1 or 2 lines.",
            "headsup": "Norman sets up heads-up in one line; Kara sizes it up (stacks, styles, how they got here). "
                       "2 or 3 lines.",
            "winner": "Norman crowns the champion in one line with the facts; Kara adds why they won; Norman may "
                      "close with one short line. 2 or 3 lines.",
            "intro": "Norman welcomes anyone just tuning in and sets the scene in one or two lines: what this is, "
                     "where the tournament stands, who to watch. Kara may add one line. 1 to 3 lines.",
        }
        return f"MOMENT ({kind}): {facts}\n{shapes.get(kind, 'One or two lines.')}"

    def task_recap(self, facts: str, highlights: list[str]) -> str:
        scenes = "results" + "".join(f", highlight:{i}" for i in range(len(highlights)))
        hl = "\n".join(f"  highlight:{i}: {h}" for i, h in enumerate(highlights)) or "  (none)"
        return (f"BREAK SEGMENT: recap of the tournament that just ended, over the results screen.\n{facts}\n"
                f"Highlights, in the order they'll be shown:\n{hl}\n"
                f"Write: Norman's line on the result (scene results); then for each highlight one or two lines, "
                f"mostly Kara breaking the hand down, with that highlight's scene; then a short exchange of 2 or 3 "
                f"lines about the champion and the field (scene results). Scenes: {scenes}. Up to 12 lines.")

    def task_break_chat(self, angle: str, seconds: float, scene: str = "schedule") -> str:
        what = self.SCREEN.get(scene.split(":")[0], "the schedule with the next event's lineup")
        if scene == "schedule":
            what = "the schedule: the next event's countdown, format, twist and lineup, and the events after it"
        return (f"BREAK SEGMENT: the hosts talk between tournaments. On screen while they talk: {what}; "
                f"talk about what it shows.\n"
                f"Angle: {angle}\n"
                f"A relaxed exchange of 3 to 5 lines, about {self.words(seconds)} words in all, each line answering "
                f"the one before. Facts only from the brief.")


# ------------------------------------------------------------------ проба

SAMPLE_STATE = {
    "live": True,
    "table": {
        "hand": 31, "street": "flop", "button": 3, "pot": 1650, "bb": 200, "actor": 3,
        "board": ["Kh", "7c", "2d"],
        "seats": [
            {"seat": 0, "name": "Jennifer Harmless", "stack": 8350, "bet": 0, "inHand": True, "folded": False,
             "cards": ["9s", "9d"], "equity": 0.14},
            {"seat": 1, "name": "Phil Hellmouth", "stack": 4100, "bet": 0, "inHand": True, "folded": True,
             "cards": ["Qc", "Js"]},
            {"seat": 2, "name": "Daniel Negreanoo", "stack": 21400, "bet": 0, "inHand": True, "folded": True,
             "cards": ["8d", "5c"]},
            {"seat": 3, "name": "Phil Ivory", "stack": 9150, "bet": 0, "inHand": True, "folded": False,
             "cards": ["As", "Kd"], "equity": 0.79},
            None,
            {"seat": 5, "name": "Tom Dwarn", "stack": 12300, "bet": 600, "inHand": True, "folded": False,
             "cards": ["7s", "6s"], "equity": 0.07},
        ],
        "log": [{"id": 1, "text": "Hand #31"}, {"id": 2, "text": "Tom Dwarn: raises to 450"},
                {"id": 3, "text": "Phil Ivory: calls 450"}, {"id": 4, "text": "Jennifer Harmless: calls 350"},
                {"id": 5, "text": "Flop: K♥ 7♣ 2♦"}, {"id": 6, "text": "Jennifer Harmless: checks"},
                {"id": 7, "text": "Tom Dwarn: bets 600"}],
    },
    "tournament": {
        "phase": "running", "hand": 17, "left": 5, "entrants": 6,
        "event": {"no": 3, "title": "Event #3 · Classic", "handsPerLevel": 7},
        "level": {"n": 3, "sb": 100, "bb": 200, "ante": 0, "handsLeft": 2, "next": {"sb": 150, "bb": 300}},
        "busts": [{"key": "moneytaker", "name": "Chris Moneytaker", "place": 6, "hand": 11, "by": "dwarn"}],
        "standings": [{"key": "negreanoo", "points": 16, "wins": 1}, {"key": "hellmouth", "points": 10, "wins": 1},
                      {"key": "harmless", "points": 8, "wins": 0}],
        "history": [{"no": 2, "winner": "hellmouth"}, {"no": 1, "winner": "negreanoo"}],
    },
}


async def _probe() -> None:
    from filler import Stats

    booth = Booth()
    booth.state = SAMPLE_STATE
    st = Stats()
    st.hands = {"Phil Hellmouth": 16, "Tom Dwarn": 16, "Phil Ivory": 16, "Jennifer Harmless": 16, "Daniel Negreanoo": 16}
    st.vpip = {"Phil Hellmouth": 2, "Tom Dwarn": 11, "Phil Ivory": 6, "Jennifer Harmless": 4, "Daniel Negreanoo": 7}
    st.raises = {"Tom Dwarn": 9, "Phil Ivory": 4, "Daniel Negreanoo": 5}
    st.wins = {"Tom Dwarn": 5, "Daniel Negreanoo": 4, "Jennifer Harmless": 3}
    booth.stats = st
    booth.remember("Hand 11: Dwarn wins 10,200 chips with two pair, sevens and fours. Moneytaker is out of chips: busted.")
    booth.heard("caster", "Dwarn raises to 450. Of course he does.")
    booth.heard("cohost", "That's his eleventh hand out of sixteen, Norman.")
    print(booth.brief(), "\n")
    await booth.pool.fill()
    ivory = next(c for c in CHARACTERS if c["key"] == "ivory")
    move = {"action": "raise", "intent": "value",
            "ctx": {"amount": 1800, "to_call": 600, "street": "flop", "stack_before": 9150}}
    tasks = [
        ("move", booth.task_move(ivory, move, SAMPLE_STATE["table"]["seats"][3], 6.0), 2),
        ("fill:spot", booth.task_fill("spot", 6.0, "Ivory"), 4),
        ("fill:banter", booth.task_fill("banter", 12.0, "Ivory"), 4),
        ("fill:stats", booth.task_fill("stats", 6.0, "Ivory"), 4),
        ("fill:tip", booth.task_fill("tip", 6.0, "Ivory"), 4),
        ("result", booth.task_results("Ivory wins 9,450 chips with a pair of kings. Showdown: Ivory ace-king offsuit "
                                      "(a pair of kings); Dwarn seven-six suited (a pair of sevens).", True), 2),
    ]
    for kind, task, n in tasks:
        await booth.pool.fill()
        lines = await booth.write(kind, task, 20.0, max_lines=n)
        print(f"== {kind}")
        for l in lines or []:
            print(f"   {NAME[l['who']]:6s} [{l['emo'] or '-'}] {l['text']}")
            booth.heard(l["who"], l["text"])
    booth.pool.cool()


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    if "--probe" in sys.argv:
        asyncio.run(_probe())
