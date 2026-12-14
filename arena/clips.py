"""Клипы Twitch из эфира арены: Jev судит, сколько в раздаче хайпа, лучшие — клипом.

Клип Twitch — не длиннее 60 с, а раздача до ривера у нас идёт 2–3.5 минуты
(персонажи думают, комментаторы говорят). Поэтому короткая раздача (олл-ин
префлоп, раскрут) уходит в клип целиком — от сдачи до слов об итоге, а длинная —
последними 60 с перед итогом и словами о нём: там и олл-ин, и вскрытие.

Круг:
  1. Раз в POLL читаем /api/arena/state (ключ арены; зрителем стола это не
     считается) и копим раздачу: журнал, карты, олл-ин и шансы в этот момент,
     реплики будки, события турнира (вылет, хедз-ап, победа).
  2. Пришёл итог — ждём, пока стол уйдёт со вскрытия (тогда же сервер пишет вылет и
     победу в турнире, через ~8 с после итога; не дольше DECIDE_MAX), и спрашиваем Jev. Тихое (без флопа, олл-ина
     и вылета, банк меньше QUIET_BB) не спрашиваем — оно не клип.
  3. Jev: вопрос-шкала «сколько хайпа в раздаче как в отдельном клипе» (0 скука …
     4 эпик) по пересказу раздачи. Шкала у него щедрая (почти любое вскрытие — 3.4),
     поэтому порог относительный: клип — если хайп в верхних CLIPS_TOP недавних
     раздач, что он судил, и не ниже CLIPS_MIN_HYPE.
  4. Клип живой (Create Clip): Twitch берёт последние duration секунд эфира на
     момент вызова, так что зовём ровно в конец окна плюс CLIPS_LAG — столько
     картинка идёт от стола до Twitch (VPS снимает /tv по туннелю и кодирует).
     Конец окна — когда договорили об итоге (не раньше TAIL_MIN и не позже
     TAIL_MAX после него).
  5. Клип готов — ссылка в Telegram через выход моста, строка в clips.jsonl.
  6. Раз в VIEWS_EVERY (и через 3 мин после нового клипа) спрашиваем у Twitch
     просмотры своих клипов → views.json; его читает кабинет (раздел «Эфир», ~/me).

Вход в Twitch — device flow публичного приложения: без секрета и без адреса
возврата. Есть TWITCH_CLIENT_ID, а входа нет — сервис сам шлёт в Telegram ссылку
twitch.tv/activate с кодом; хозяин подтверждает под io_dealer, токены ложатся в
$CLIPS_DATA/twitch.json. Обновляются сами (одноразовый refresh, живёт 30 дней
без обращений — сервис обращается раз в ~4 часа). Входа нет или CLIPS_DRY=1 —
судим и пишем в журнал «клипнул бы», в Twitch не ходим.

Окружение:
  POKER_URL, POKER_ARENA_KEY, POKER_OPENROUTER_KEY — как у раннера (agents.py)
  TWITCH_CLIENT_ID   приложение на dev.twitch.tv (Client Type: Public)
  TWITCH_CHANNEL     канал эфира, по умолчанию io_dealer
  CLIPS_MIN_HYPE     нижний порог хайпа по шкале Jev 0…4, по умолчанию 3.0
  CLIPS_TOP          и в клип — только такая доля лучших из недавних раздач у Jev, 0.1
  CLIPS_PER_DAY      не больше стольких клипов в сутки (UTC), по умолчанию 20
  CLIPS_LAG          секунд от стола до Twitch, по умолчанию 2 (замер по клипу 28.09)
  CLIPS_DRY          1 — только судить, клипов не делать
  CLIPS_CHAT, CLIPS_THREAD — куда в Telegram слать клипы и ссылку входа
  CLIPS_DATA         журналы, токены, пульс — /data

Журнал раздач: python clips.py --report [часов] (распределение хайпа, что
клипнули бы при нынешнем пороге, лучшие раздачи).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import httpx

log = logging.getLogger("clips")

POKER_URL = os.environ.get("POKER_URL", "http://poker:8080")
ARENA_KEY = os.environ.get("POKER_ARENA_KEY", "")
OR_KEY = os.environ.get("POKER_OPENROUTER_KEY", "")
CLIENT_ID = os.environ.get("TWITCH_CLIENT_ID", "").strip()
CHANNEL = os.environ.get("TWITCH_CHANNEL", "io_dealer").strip().lower()
MIN_HYPE = float(os.environ.get("CLIPS_MIN_HYPE") or 3.0)
TOP = float(os.environ.get("CLIPS_TOP") or 0.1)
PER_DAY = int(os.environ.get("CLIPS_PER_DAY") or 20)
LAG = float(os.environ.get("CLIPS_LAG") or 2)
DRY = os.environ.get("CLIPS_DRY", "") == "1"
CHAT = os.environ.get("CLIPS_CHAT", "")
THREAD = os.environ.get("CLIPS_THREAD", "")
DATA = Path(os.environ.get("CLIPS_DATA", "/data"))
TG_SEND = os.environ.get("CLIPS_TG_SEND", "/opt/tglib/tg_send.py")
TG_SOCKET = os.environ.get("CLIPS_TG_SOCKET", "/run/tgc-gate/tgc-outbox.sock")

JEV_URL = "https://openrouter.ai/api/alpha/decisions"
JEV_MODEL = "typesafe/jev-1.13"
JEV_PER_DAY = 4000       # предохранитель: раздач в сутки ~1000, спрашиваем не про все
HELIX = "https://api.twitch.tv/helix"
OAUTH = "https://id.twitch.tv/oauth2"
SCOPES = "clips:edit channel:manage:clips"   # второй — скачать клип (Get Clips Download)

POLL = 0.5
PRE = 2.0             # столько до сдачи — в клипе видно, как раздают
DECIDE_MAX = 10.0     # стол так и не ушёл со вскрытия — решаем всё равно
TAIL_MIN = 8.0        # фишки едут к победителю, штамп вылета; решение (~8.5 с) успевает до вызова
TAIL_MAX = 16.0       # слова об итоге ждём не дольше
REACT = 9.0           # реплика, начатая позже этого после итога, — уже не о нём
BAR_WINDOW = 200      # по стольким последним оценкам Jev считаем относительный порог
BAR_WARMUP = 30       # пока оценок меньше — порог 3.4 (или пол, если он выше)
MAX_CLIP = 60.0       # потолок Twitch
MIN_CLIP = 5.0
QUIET_BB = 10         # без флопа, олл-ина и вылета банк меньше этого — не клип
LOGIN_RETRY = 6 * 3600   # код входа протух неподтверждённым — новый не раньше
NOTIFY_WAIT = 3 * 3600   # тема занята сессией — ждём не дольше (сессия моста живёт до 3 ч)
HANDS_MAX_BYTES = 20 << 20

HANDS_LOG = DATA / "hands.jsonl"
CLIPS_LOG = DATA / "clips.jsonl"
TOKEN_FILE = DATA / "twitch.json"
VIEWS_FILE = DATA / "views.json"
VIEWS_EVERY = 20 * 60
HEARTBEAT = DATA / "heartbeat"

VOICE = {"caster": "Norman", "cohost": "Kara"}
STREETS = ("preflop", "flop", "turn", "river")

HYPE = {
    "type": "score",
    "instructions": (
        "Rate the hype of this single poker hand as a standalone Twitch clip (up to 60 seconds, "
        "ending right after the pot is awarded) for someone scrolling clips who never saw the stream. "
        "Hype: big all-ins with the tournament on the line, eliminations, bad beats and suckouts, "
        "coolers (two monster hands collide), big bluffs, hero calls, the hand that decides the "
        "tournament, a huge swing, and genuinely funny or shocked commentators. Not hype: routine "
        "pots, everyone folding, small bets, checked-down hands, long pauses with nothing at stake. "
        "Most hands on this stream reach a showdown and are still routine: keep 'exciting' and 'epic' "
        "for hands a viewer would replay and share."),
    "criteria": [
        "dull: nothing happens",
        "mild: a routine pot",
        "decent: a real pot or a showdown, but nothing special",
        "exciting: a big all-in, an elimination or strong hands clashing",
        "epic: a bad beat, a monster cooler, the tournament decided or a wild bluff",
    ],
}


def short(name: str) -> str:
    return name.split()[-1] if name else "?"


def day() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def append(path: Path, row: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if path == HANDS_LOG and path.exists() and path.stat().st_size > HANDS_MAX_BYTES:
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


async def notify(text: str) -> None:
    """В Telegram через выход моста (он на выкатке ждёт сокет до 90 с — не держим опрос стола).

    Пока в теме идёт сессия Claude, мост отдельных сообщений туда не пускает (ответ
    сессии ещё не ушёл) — ждём, пока тема освободится, не дольше NOTIFY_WAIT."""
    deadline = time.time() + NOTIFY_WAIT
    while not await asyncio.to_thread(_notify, text) and time.time() < deadline:
        await asyncio.sleep(30)


def _notify(text: str) -> bool:
    """Ушло или отправлять некуда — True; тема занята сессией — False, повторить позже."""
    if not CHAT or not Path(TG_SEND).exists():
        log.info("tg: %s", text)
        return True
    cmd = [sys.executable, TG_SEND, "--socket", TG_SOCKET, "--chat", CHAT, "--text", text]
    if THREAD:
        cmd += ["--thread", THREAD]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("tg_send: %s", e)
        return True
    if r.returncode:
        why = (r.stderr or r.stdout).strip()
        if "итоговый ответ" in why:
            return False
        log.warning("tg_send %s: %s", r.returncode, why[:200])
    return True


# ------------------------------------------------------------------ раздача

@dataclass
class Hand:
    no: int
    started: float
    whole: bool = True            # видели сдачу; нет — сервис встал посреди раздачи
    sb: int = 0
    bb: int = 0
    ante: int = 0
    event: str = ""
    level: int = 0
    left: int = 0
    entrants: int = 0
    seats: dict[int, dict] = field(default_factory=dict)
    board: list[str] = field(default_factory=list)
    log: dict[int, str] = field(default_factory=dict)
    speech: dict[int, dict] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    pot: int = 0
    allin_street: str = ""
    allin_eq: dict[int, float] = field(default_factory=dict)
    results: list[dict] = field(default_factory=list)
    result_at: float = 0.0
    settled_at: float = 0.0       # стол ушёл со вскрытия: вылет и победа уже в событиях турнира
    decided: bool = False
    event_best: float = 0.0       # самый большой банк турнира до этой раздачи, ББ

    # -- наблюдение

    def take(self, table: dict, now: float) -> None:
        self.sb, self.bb, self.ante = table.get("sb", 0), table.get("bb", 0), table.get("ante", 0)
        self.board = list(table.get("board") or self.board)
        self.pot = max(self.pot, int(table.get("pot") or 0))
        for line in table.get("log") or []:
            self.log.setdefault(int(line["id"]), str(line.get("text", "")))
        for s in table.get("seats") or []:
            if not s or not s.get("inHand"):
                continue
            me = self.seats.get(s["seat"])
            if me is None:
                me = self.seats[s["seat"]] = {"name": s.get("name", ""), "start": s.get("stack", 0) + s.get("bet", 0)}
            me["cards"] = s.get("cards") or me.get("cards") or []
            me["stack"] = s.get("stack", 0)
            me["folded"] = bool(s.get("folded"))
            me["allIn"] = bool(s.get("allIn"))
            me["won"] = s.get("won", 0)
            me["mucked"] = bool(s.get("mucked"))
            if s.get("handName"):
                me["hand"] = s["handName"]
            if s.get("equity") is not None:
                me["eq"] = float(s["equity"])
        alive = [v for v in self.seats.values() if not v.get("folded")]
        if not self.allin_street and len(alive) >= 2 and any(v.get("allIn") for v in alive) \
                and sum(1 for v in alive if not v.get("allIn")) <= 1 and table.get("actor", -1) < 0 \
                and table.get("street") in STREETS:
            # Ставки кончились, кто-то олл-ин: дальше раскрут. Шансы — на этот момент.
            self.allin_street = table["street"]
            self.allin_eq = {k: v["eq"] for k, v in self.seats.items() if not v.get("folded") and "eq" in v}
        if table.get("results") and not self.results:
            self.results = table["results"]
            self.result_at = now
        if self.result_at and not self.settled_at and table.get("street") != "showdown":
            self.settled_at = now


    # -- выводы

    def name(self, seat: int) -> str:
        return self.seats.get(seat, {}).get("name", "")

    def winners(self) -> list[str]:
        out: list[str] = []
        for r in self.results:
            for w in r.get("winners") or []:
                if self.name(w) and self.name(w) not in out:
                    out.append(self.name(w))
        return out

    def total(self) -> int:
        return sum(int(r.get("amount") or 0) for r in self.results) or self.pot

    def pot_bb(self) -> float:
        return round(self.total() / self.bb, 1) if self.bb else 0.0

    def busts(self) -> list[dict]:
        return [e.get("data") or {} for e in self.events if e.get("kind") == "bust"]

    def decides(self) -> bool:
        return any(e.get("kind") == "winner" for e in self.events)

    def suckout(self) -> tuple[str, float] | None:
        if not self.allin_eq:
            return None
        for r in self.results[:1]:
            for w in r.get("winners") or []:
                eq = self.allin_eq.get(w)
                if eq is not None and eq < 0.35 and max(self.allin_eq.values()) > 0.5:
                    return self.name(w), eq
        return None

    def quiet(self) -> bool:
        return len(self.board) < 3 and not self.allin_street and not self.events and self.pot_bb() < QUIET_BB

    def end(self) -> float:
        """Конец окна клипа: договорили об итоге, но не раньше TAIL_MIN и не позже TAIL_MAX.
        Реплику, которая не влезает до TAIL_MAX, не берём вовсе: лучше конец раньше,
        чем фраза на полуслове. Когда какая звучит — считает Clipper.hear."""
        end, cap = self.result_at + TAIL_MIN, self.result_at + TAIL_MAX
        for _, s in sorted(self.speech.items()):
            if s["end"] < self.result_at:
                continue
            # Будка пишет итог 3–6 с — его ждём; что началось позже и не встык — уже о другом.
            if (s["start"] > self.result_at + REACT and s["start"] > end + 0.5) or s["end"] + 0.4 > cap:
                break
            end = max(end, s["end"] + 0.4)
        return end

    def covers(self, start: float) -> bool:
        """Окно с этого начала берёт раздачу целиком — от сдачи."""
        return self.whole and start <= self.started - PRE + 0.5

    def window(self) -> tuple[float, float]:
        end = self.end()
        start = max(self.started - PRE, end - MAX_CLIP) if self.whole else end - MAX_CLIP
        return start, end

    def story(self) -> str:
        """Пересказ раздачи для Jev: всё, что видел зритель, и чем кончилось."""
        bb = self.bb or 1
        out = [
            "Candidate clip from a 24/7 Twitch stream: AI characters (cartoon animals parodying poker "
            "stars) play no-limit hold'em tournaments; two commentators, Norman and Kara, call the action.",
            f"{self.event}, level {self.level}, blinds {self.sb}/{self.bb}"
            + (f", ante {self.ante}" if self.ante else "") + f". {self.left} of {self.entrants} players left.",
            f"Hand #{self.no} lasted {self.result_at - self.started:.0f} seconds on air.",
            "Players dealt in (viewers see every hole card):",
        ]
        for v in self.seats.values():
            fate = ("folded" if v.get("folded") else "mucked" if v.get("mucked")
                    else f"shows {v['hand']}" if v.get("hand") else "in to the end")
            delta = (v.get("stack", 0) - v.get("start", 0)) / bb
            out.append(f"- {v['name']}: {' '.join(v.get('cards') or ['?'])}, started with "
                       f"{v.get('start', 0) / bb:.0f} BB, {fate}, {delta:+.0f} BB this hand")
        out.append("Board: " + (" ".join(self.board) if self.board else "none (ended preflop)"))
        out.append("Action:")
        lines = sorted(self.log.items())
        # Журнал стола — последние строки подряд: отрезаем хвост прошлой раздачи.
        head = next((i for i, (_, t) in enumerate(lines) if t.startswith(f"Hand #{self.no}")), 0)
        out += [f"  {t}" for _, t in lines[head:][-40:]]
        if self.allin_street:
            odds = ", ".join(f"{short(self.name(k))} {v:.0%}" for k, v in self.allin_eq.items())
            out.append(f"All-in and called on the {self.allin_street}; odds to win at that moment: {odds}.")
        if self.event_best and self.pot_bb() > self.event_best:
            out.append(f"Biggest pot of the event so far (previous biggest: {self.event_best:.0f} BB).")
        elif self.event_best:
            out.append(f"Biggest pot of the event so far: {self.event_best:.0f} BB.")
        if (s := self.suckout()):
            out.append(f"Suckout: {s[0]} won with only {s[1]:.0%} when the money went in.")
        for r in self.results:
            names = ", ".join(self.name(w) for w in r.get("winners") or [])
            out.append(f"Result: {names} win(s) {r.get('amount', 0)} ({r.get('amount', 0) / bb:.0f} BB)"
                       + (f" with {r['hand']}" if r.get("hand") else " without a showdown"))
        for e in self.events:
            out.append(f"Tournament: {e.get('text', '')}")
        lines = [s for _, s in sorted(self.speech.items()) if s["text"]][-14:]
        if lines:
            out.append("Commentators during the hand:")
            out += [f"  {VOICE.get(s['who'], s['who'])}" + (f" ({s['emo']})" if s["emo"] else "")
                    + f": {s['text'][:220]}" for s in lines]
        return "\n".join(out)

    def title(self) -> str:
        """Название клипа — английское, как эфир."""
        won = self.winners()
        w = short(won[0]) if won else "?"
        busts = self.busts()
        losers = [short(b.get("name", "")) for b in busts]
        sk = self.suckout()
        if self.decides():
            t = f"{w} wins {self.event.split(' · ')[0]}!" if self.event else f"{w} wins it all!"
        elif sk and losers:
            t = f"{w} hits {sk[1]:.0%} to bust {' & '.join(losers)}"
        elif sk:
            t = f"Bad beat! {w} wins at {sk[1]:.0%}"
        elif losers:
            hand = self.results[0].get("hand") if self.results else ""
            t = f"{w} busts {' & '.join(losers)}" + (f" with {hand}" if hand else "")
        elif self.allin_street:
            rivals = [short(self.name(k)) for k in self.allin_eq]
            t = f"All-in: {' vs '.join(rivals[:3])} for {self.pot_bb():.0f} BB"
        else:
            hand = self.results[0].get("hand") if self.results else ""
            t = f"{w} takes a {self.pot_bb():.0f} BB pot" + (f" with {hand}" if hand else "")
        return t[:100]

    def facts(self) -> dict:
        return {"hand": self.no, "event": self.event, "potBb": self.pot_bb(), "board": len(self.board),
                "allin": self.allin_street, "busts": [b.get("name", "") for b in self.busts()],
                "decides": self.decides(), "suckout": bool(self.suckout()), "winners": self.winners(),
                "players": len(self.seats), "secs": round(self.result_at - self.started, 1) if self.whole else None}


def bar_of(scores) -> float:
    """Порог хайпа: верхние TOP из последних BAR_WINDOW оценок Jev, но не ниже MIN_HYPE."""
    ranked = sorted(list(scores)[-BAR_WINDOW:])
    if len(ranked) < BAR_WARMUP:
        return max(MIN_HYPE, 3.4)   # шкала кончается на 4: пол + запас выше неё не поднимаем
    return max(MIN_HYPE, ranked[min(len(ranked) - 1, int(len(ranked) * (1 - TOP)))])


# ------------------------------------------------------------------ Twitch

class Twitch:
    """Вход (device flow), токены и клипы. Нет входа — ready ложно, клипы не делаем."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http
        self.tok: dict = {}
        self.login_after = 0.0
        self.whoami_after = 0.0
        self.login_task: asyncio.Task | None = None
        try:
            self.tok = json.loads(TOKEN_FILE.read_text())
        except (OSError, ValueError):
            pass

    @property
    def ready(self) -> bool:
        return bool(CLIENT_ID and self.tok.get("refresh_token") and self.tok.get("broadcaster_id"))

    def save(self) -> None:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = TOKEN_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.tok, indent=1))
        tmp.chmod(0o600)
        tmp.replace(TOKEN_FILE)

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.tok.get('access_token', '')}", "Client-Id": CLIENT_ID}

    def keep_logged_in(self) -> None:
        """Входа нет — начать вход (не чаще LOGIN_RETRY после протухшего кода).
        Токены есть, а канал не узнали (сеть моргнула после входа) — только переспросить."""
        if self.ready or not CLIENT_ID or DRY:
            return
        if self.login_task is not None and not self.login_task.done():
            return
        now = time.time()
        if self.tok.get("refresh_token"):
            if now >= self.whoami_after:
                self.whoami_after = now + 60
                self.login_task = asyncio.create_task(self.whoami())
        elif now >= self.login_after:
            self.login_task = asyncio.create_task(self.login())

    async def login(self) -> None:
        self.login_after = time.time() + LOGIN_RETRY
        try:
            r = await self.http.post(f"{OAUTH}/device", data={"client_id": CLIENT_ID, "scopes": SCOPES})
            r.raise_for_status()
            dev = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("twitch device: %s", e)
            self.login_after = time.time() + 600
            return
        await notify(f"🎬 Клипы Twitch: чтобы я мог их делать, открой {dev['verification_uri']} "
               f"под {CHANNEL} и подтверди код {dev['user_code']} — он живёт "
               f"{dev.get('expires_in', 1800) // 60} мин.")
        deadline = time.time() + int(dev.get("expires_in", 1800))
        pause = int(dev.get("interval", 5))
        while time.time() < deadline:
            await asyncio.sleep(pause)
            try:
                r = await self.http.post(f"{OAUTH}/token", data={
                    "client_id": CLIENT_ID, "scopes": SCOPES, "device_code": dev["device_code"],
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
                body = r.json()
            except (httpx.HTTPError, ValueError) as e:
                log.warning("twitch token: %s", e)
                continue
            if r.status_code == 200:
                self.tok = {"access_token": body["access_token"], "refresh_token": body["refresh_token"],
                            "expires_at": time.time() + int(body.get("expires_in", 3600))}
                self.save()
                await self.whoami(announce=True)
                return
            msg = str(body.get("message", ""))
            if msg == "slow_down":
                pause += 5
            elif msg != "authorization_pending":
                log.warning("twitch login: %s %s", r.status_code, msg)
                break
        log.info("twitch login: код не подтвердили, следующий не раньше чем через %d ч", LOGIN_RETRY // 3600)

    async def whoami(self, announce: bool = False) -> None:
        try:
            await self.token()
            r = await self.http.get(f"{OAUTH}/validate",
                                    headers={"Authorization": f"OAuth {self.tok.get('access_token', '')}"})
            me = r.json() if r.status_code == 200 else {}
            r = await self.http.get(f"{HELIX}/users", params={"login": CHANNEL}, headers=self.headers())
            users = (r.json().get("data") or []) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError) as e:
            log.warning("twitch whoami: %s", e)
            return
        if not self.tok.get("refresh_token"):
            return
        self.tok.update({"login": me.get("login", ""), "user_id": me.get("user_id", ""),
                         "scopes": me.get("scopes", []),
                         "broadcaster_id": users[0]["id"] if users else ""})
        self.save()
        if announce:
            who = self.tok["login"] or "?"
            warn = "" if who == CHANNEL else f" — это не {CHANNEL}: клипы будут от имени {who}"
            await notify(f"🎬 Twitch подключён ({who}){warn}. Клипы пойдут сюда, хайп судит Jev "
                   f"— в клип идут верхние {TOP:.0%} раздач, не ниже {MIN_HYPE:.1f} из 4.")

    async def token(self) -> str:
        if time.time() > self.tok.get("expires_at", 0) - 300:
            await self.refresh()
        return self.tok.get("access_token", "")

    async def refresh(self) -> None:
        try:
            r = await self.http.post(f"{OAUTH}/token", data={
                "client_id": CLIENT_ID, "grant_type": "refresh_token",
                "refresh_token": self.tok.get("refresh_token", "")})
        except httpx.HTTPError as e:
            log.warning("twitch refresh: %s", e)
            return
        if r.status_code != 200:
            # Одноразовый refresh сгорел (отозвали, сменили пароль, 30 дней тишины) — входим заново.
            log.warning("twitch refresh %s: %s", r.status_code, r.text[:200])
            if r.status_code in (400, 401):
                self.tok = {}
                self.save()
                self.login_after = 0.0
            return
        body = r.json()
        self.tok.update({"access_token": body["access_token"], "refresh_token": body["refresh_token"],
                         "expires_at": time.time() + int(body.get("expires_in", 3600))})
        self.save()

    async def views(self, ids: list[str]) -> dict[str, dict] | None:
        """Просмотры и превью своих клипов; чего Twitch не вернул — удалён (gone)."""
        out: dict[str, dict] = {}
        await self.token()
        for i in range(0, len(ids), 100):
            chunk = ids[i:i + 100]
            try:
                r = await self.http.get(f"{HELIX}/clips", params=[("id", c) for c in chunk], headers=self.headers())
                data = r.json().get("data") or [] if r.status_code == 200 else None
            except (httpx.HTTPError, ValueError) as e:
                log.warning("twitch views: %s", e)
                return None
            if data is None:
                log.warning("twitch views %s: %s", r.status_code, r.text[:200])
                return None
            got = {c["id"]: c for c in data}
            for cid in chunk:
                c = got.get(cid)
                out[cid] = ({"views": c.get("view_count", 0), "thumb": c.get("thumbnail_url", ""),
                             "duration": c.get("duration"), "created_at": c.get("created_at"),
                             "title": c.get("title", "")} if c else {"gone": True})
        return out

    async def clip(self, duration: float, title: str) -> tuple[dict | None, str]:
        for attempt in (1, 2):
            await self.token()
            params = {"broadcaster_id": self.tok["broadcaster_id"], "duration": f"{duration:.1f}"}
            if title:
                params["title"] = title
            try:
                r = await self.http.post(f"{HELIX}/clips", headers=self.headers(), params=params)
            except httpx.HTTPError as e:
                return None, str(e)
            if r.status_code == 401 and attempt == 1:
                self.tok["expires_at"] = 0
                continue
            if r.status_code == 400 and title and "title" in r.text.lower() and attempt == 1:
                title = ""   # не прошло AutoMod — пусть Twitch назовёт сам, момент дороже
                continue
            if r.status_code != 202:
                return None, f"{r.status_code} {r.text[:200]}"
            data = (r.json().get("data") or [{}])[0]
            # Клип режется асинхронно: Get Clips отдаёт его, когда готов (до ~60 с).
            for _ in range(15):
                await asyncio.sleep(5)
                try:
                    g = await self.http.get(f"{HELIX}/clips", params={"id": data["id"]}, headers=self.headers())
                    got = (g.json().get("data") or []) if g.status_code == 200 else []
                except (httpx.HTTPError, ValueError):
                    got = []
                if got:
                    return got[0], ""
            return {"id": data.get("id"), "url": data.get("edit_url"), "duration": duration}, "не дождались готовности"
        return None, "401"


# ------------------------------------------------------------------ Jev

async def judge(http: httpx.AsyncClient, story: str) -> tuple[float | None, float]:
    try:
        r = await http.post(JEV_URL, json={"state": story, "model": JEV_MODEL, "questions": {"hype": HYPE}},
                            headers={"Authorization": f"Bearer {OR_KEY}"}, timeout=15)
        data = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError) as e:
        log.warning("jev: %s", e)
        return None, 0.0
    if not data:
        log.warning("jev: HTTP %s %s", r.status_code, r.text[:200])
        return None, 0.0
    cost = float((data.get("usage") or {}).get("cost") or 0.0)
    try:
        return float(data["answers"]["hype"]["score"]), cost
    except (KeyError, TypeError, ValueError):
        return None, cost


# ------------------------------------------------------------------ сервис

class Clipper:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http
        self.twitch = Twitch(http)
        self.hand: Hand | None = None
        self.last_event = -1
        self.heard: dict[int, None] = {}   # номера реплик, что уже видели (по порядку прихода)
        self.primed = False
        self.air_free = 0.0                # когда /tv договорит всё, что ему прислали
        self.asked: dict[str, int] = {}
        self.made: dict[str, int] = {}
        self.best: dict[str, float] = {}   # турнир -> самый большой банк, ББ
        self.views_due = 0.0
        self.scores: deque[float] = deque(maxlen=BAR_WINDOW)
        try:
            for line in HANDS_LOG.read_text(encoding="utf-8").splitlines():
                hype = json.loads(line).get("hype")
                if hype is not None:
                    self.scores.append(float(hype))
        except (OSError, ValueError):
            pass
        self.tasks: set[asyncio.Task] = set()
        for row in self._today(CLIPS_LOG):
            if row.get("id"):
                self.made[day()] = self.made.get(day(), 0) + 1

    @staticmethod
    def _today(path: Path) -> list[dict]:
        rows: list[dict] = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if str(row.get("at", "")).startswith(day()):
                    rows.append(row)
        except (OSError, ValueError):
            pass
        return rows

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def observe(self, state: dict, now: float) -> None:
        table = state.get("table") or {}
        tour = state.get("tournament") or {}
        no = int(table.get("hand") or 0)
        if not no:
            return
        if self.hand is None or no != self.hand.no:
            if self.hand is not None:
                if self.hand.result_at and not self.hand.decided:
                    self.hand.decided = True
                    self.spawn(self.decide(self.hand))
            # Первую увиденную раздачу застали посреди — начала её не знаем.
            self.hand = Hand(no=no, started=now, whole=self.hand is not None)
        h = self.hand
        ev = tour.get("event") or {}
        h.event = ev.get("title", "")
        h.level = int((tour.get("level") or {}).get("n") or 0)
        h.left, h.entrants = int(tour.get("left") or 0), int(tour.get("entrants") or 0)
        h.take(table, now)
        self.hear(h, table.get("speech") or [], now)
        events = tour.get("events") or []
        if self.last_event < 0:   # что было до нас — не про эту раздачу
            self.last_event = max((int(e.get("id") or 0) for e in events), default=0)
        for e in events:
            eid = int(e.get("id") or 0)
            if eid > self.last_event:
                if e.get("kind") in ("bust", "headsup", "winner"):
                    h.events.append(e)
                self.last_event = eid
        if h.result_at and not h.decided and ((h.settled_at and now >= h.settled_at + 0.5)
                                              or now >= h.result_at + DECIDE_MAX):
            h.decided = True
            self.spawn(self.decide(h))

    def hear(self, h: Hand, speech: list[dict], now: float) -> None:
        """Новые реплики — в раздачу, с тем, когда они звучат в эфире.

        Раннер шлёт связку разом, а /tv играет реплики встык, одну за другой (так же
        считает Director в agents.py), перебивка (`cut`) обрывает всё, что звучало и
        ждало. Реплики без звука — только субтитры, очередь не держат. Что лежало в
        буфере стола до нашего старта, никакой раздаче не приписываем."""
        for s in sorted(speech, key=lambda s: int(s.get("id") or 0)):
            sid = int(s.get("id") or 0)
            if sid in self.heard:
                continue
            self.heard[sid] = None
            if len(self.heard) > 500:
                del self.heard[next(iter(self.heard))]
            if not self.primed:
                continue
            ms = int(s.get("ms") or 0)
            if s.get("cut"):
                self.air_free = now
            start = max(now, self.air_free + 0.1) if ms else now
            end = start + (ms / 1000 if ms else 2.5)
            if ms:
                self.air_free = end
            h.speech[sid] = {"who": s.get("who", ""), "text": s.get("text", ""), "emo": s.get("emo", ""),
                             "start": start, "end": end}
        self.primed = True

    def bar(self) -> float:
        return bar_of(self.scores)

    async def decide(self, h: Hand) -> None:
        h.event_best = self.best.get(h.event, 0.0)
        self.best[h.event] = max(h.event_best, h.pot_bb())
        row = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **h.facts()}
        if h.quiet():
            row["verdict"] = "quiet"
            append(HANDS_LOG, row)
            return
        d = day()
        if self.asked.get(d, 0) >= JEV_PER_DAY:
            row["verdict"] = "jev-cap"
            append(HANDS_LOG, row)
            return
        self.asked[d] = self.asked.get(d, 0) + 1
        story = h.story()
        hype, cost = await judge(self.http, story)
        bar = self.bar()
        row.update({"hype": hype, "bar": round(bar, 2), "cost": cost, "title": h.title(), "story": story})
        if hype is not None:
            self.scores.append(hype)
        if hype is None or hype < bar:
            row["verdict"] = "no" if hype is not None else "jev-error"
            append(HANDS_LOG, row)
            return
        start, end = h.window()
        dur = round(max(MIN_CLIP, min(MAX_CLIP, end - start)), 1)
        row.update({"verdict": "clip", "dur": dur, "tail": round(end - h.result_at, 1),
                    "whole": h.covers(start)})
        append(HANDS_LOG, row)
        log.info("hand %s hype %.2f → clip %.0fs «%s»", h.no, hype, dur, row["title"])
        if self.made.get(d, 0) >= PER_DAY:
            log.info("клипов за сутки уже %d — пропускаю", PER_DAY)
            return
        # Twitch режет последние dur секунд на момент вызова: зовём, когда конец окна дошёл до эфира.
        # Пока ждём, окно ещё может вырасти — договаривают об итоге.
        while True:
            fire = h.window()[1] + LAG
            if time.time() >= fire:
                break
            await asyncio.sleep(min(0.25, fire - time.time()))
        start, end = h.window()
        dur = round(max(MIN_CLIP, min(MAX_CLIP, end - start)), 1)
        late = round(time.time() - (end + LAG), 1)
        row["whole"] = h.covers(start)
        row.pop("story", None)
        if not self.twitch.ready or DRY:
            append(CLIPS_LOG, {**row, "dur": dur, "dry": True})
            return
        self.made[d] = self.made.get(d, 0) + 1
        got, err = await self.twitch.clip(dur, row["title"])
        rec = {**row, "dur": dur, "late": late, "id": (got or {}).get("id"), "url": (got or {}).get("url"),
               "err": err}
        append(CLIPS_LOG, rec)
        if not got:
            self.made[d] -= 1
            log.warning("clip failed: %s", err)
            return
        self.views_due = min(self.views_due, time.time() + 180)
        whole = "вся раздача" if rec["whole"] else "конец раздачи"
        await notify(f"🎬 [{row['title']}]({got.get('url')}) — хайп {hype:.1f} из 4, "
                     f"{float(got.get('duration') or dur):.0f} с, {whole}")

    async def refresh_views(self) -> None:
        ids: list[str] = []
        try:
            for line in CLIPS_LOG.read_text(encoding="utf-8").splitlines():
                cid = json.loads(line).get("id")
                if cid and cid not in ids:
                    ids.append(cid)
        except (OSError, ValueError):
            return
        if not ids:
            return
        got = await self.twitch.views(ids)
        if got is None:
            return
        tmp = VIEWS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                   "clips": got}, ensure_ascii=False))
        tmp.replace(VIEWS_FILE)

    async def run(self) -> None:
        log.info("клипы: канал %s, порог %.2f (верхние %.0f%%, не ниже %.1f), лаг %.1f с, %s", CHANNEL,
                 self.bar(), TOP * 100, MIN_HYPE, LAG,
                 "вход есть" if self.twitch.ready else "входа нет — только журнал")
        refreshed = 0.0
        while True:
            now = time.time()
            try:
                r = await self.http.get(f"{POKER_URL}/api/arena/state", headers={"X-Arena-Key": ARENA_KEY})
                if r.status_code == 200:
                    self.observe(r.json(), now)
            except (httpx.HTTPError, ValueError) as e:
                log.debug("state: %s", e)
            self.twitch.keep_logged_in()
            if self.twitch.ready and now - refreshed > 600:
                refreshed = now
                self.spawn(self.twitch.token())   # refresh держим живым, даже когда клипов нет
            if self.twitch.ready and now >= self.views_due:
                self.views_due = now + VIEWS_EVERY
                self.spawn(self.refresh_views())
            HEARTBEAT.touch()
            await asyncio.sleep(max(0.05, POLL - (time.time() - now)))


def report(hours: float) -> None:
    since = time.time() - hours * 3600
    rows = []
    try:
        for line in HANDS_LOG.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if dt.datetime.fromisoformat(row["at"]).timestamp() >= since:
                rows.append(row)
    except (OSError, ValueError):
        pass
    judged = [r for r in rows if r.get("hype") is not None]
    print(f"за {hours:g} ч: раздач {len(rows)}, тихих {sum(r['verdict'] == 'quiet' for r in rows)}, "
          f"у Jev {len(judged)} (${sum(r.get('cost') or 0 for r in judged):.4f})")
    for lo in (0, 1, 2, 2.5, 3, 3.5):
        hi = {0: 1, 1: 2, 2: 2.5, 2.5: 3, 3: 3.5, 3.5: 9}[lo]
        print(f"  хайп {lo:>3}…{hi if hi < 9 else 4:<3} {sum(lo <= r['hype'] < hi for r in judged):>4}")
    print(f"  прошли порог: {sum(r.get('verdict') == 'clip' for r in judged)} "
          f"(порог сейчас {bar_of(r['hype'] for r in judged):.2f}: верхние {TOP:.0%}, не ниже {MIN_HYPE})")
    for r in sorted(judged, key=lambda r: -r["hype"])[:12]:
        print(f"  {r['hype']:.2f}  #{r['hand']}  {r.get('secs') or '?'} с  {r['potBb']} BB  {r.get('title', '')}")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not ARENA_KEY or not OR_KEY:
        log.error("нужны POKER_ARENA_KEY и POKER_OPENROUTER_KEY")
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=4.0)) as http:
        await Clipper(http).run()


if __name__ == "__main__":
    if "--report" in sys.argv:
        i = sys.argv.index("--report")
        report(float(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 24)
    else:
        asyncio.run(main())
