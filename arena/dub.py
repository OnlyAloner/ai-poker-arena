"""Вторая дорожка эфира: тот же стол, комментаторы по-русски (/tv?lang=ru).

Играет один раннер — agents.py (контейнер poker-arena): решает ходы через Jev,
держит тильт и настроение, ведёт английский эфир. Этот (контейнер
poker-arena-ru, ARENA_LANG=ru) за стол не садится и ничего не решает: смотрит
тот же снимок стола и говорит своими ведущими — Норман Чатт и Кара Спотт, те
же морж и снежный барс, по-русски. Реплики уходят в покер с lang=ru, и их слышит
только /tv?lang=ru.

Общее с играющим раннером — через файлы (ARENA_SHARED, его ARENA_DATA только на
чтение): тильт (mood.json) и настроение на турнир (spirit.json) читаем, а не
считаем сами; какой ход персонаж обдумывает и сделал ли его (turn.json) — чтобы
объяснение хода писалось, пока он думает, как у английского Нормана. До когда
занят наш эфир, пишем в свой air.json: стол подождёт и нас (other_air в agents.py).

Слова пишет будка (booth.py) со своим промптом шоу (ru.BIBLE) и своим счётом
заходов; бриф и задания — те же, английские: модель переводит факты сама.
Шаблоны (ru.py) — отсчёт раскрута, перебивки, расписание и запасной путь;
тишину без будки не добиваем. Голос — Silero в сервисе tts (lang=ru); сервис
молчит — реплики идут субтитрами.

Никто не смотрит русскую дорожку (сервер знает по опросам view?lang=ru) —
будка и голос отдыхают, раннер только следит за столом.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time

import httpx

import ru
from agents import (ARENA_KEY, BB, CASTER, CHARACTERS, CHARS, COHOST, LINES, MOOD, POKER_URL, POLL, SPIRIT, TURN_FILE,
                    Caster, Director, Voice, hole_words, mood_payload, runout, seat_named, watched)
from banter import emotion
from booth import Booth
from commentary import topic as move_topic
from filler import Filler
from lang import DATA, LANG
from show import Show

log = logging.getLogger("arena.dub")

# Ведущие по-русски: те же ключи (caster/cohost — лица на /tv), свои имена и голоса.
CASTER.update(ru.HOSTS["caster"])
COHOST.update(ru.HOSTS["cohost"])
VOICES = {"n": CASTER, "k": COHOST}
TURN_STALE = 30.0   # ход так и не случился за столько секунд сверх раздумья — забыть
SETTLE = 4.0        # сколько после хода ждать объяснение от будки (у английской 2 с: по-русски она пишет дольше)


class CasterRu(Caster):
    CAST = ru.CAST
    QUIPS = {k: {"win": v} for k, v in ru.QUIPS.items()}
    GO = "Поехали"

    def name(self, name: str) -> str:
        return ru.short(name)

    def board(self, table: dict, street: str) -> str:
        cards = table.get("board") or []
        return ru.board(cards[:3] if street == "flop" else cards[-1:], street)

    def versus(self, table: dict) -> str:
        return ru.matchup(table)

    def react(self, topic: str) -> list[tuple]:
        return ru.react(topic, VOICES)

    def intro_line(self, n: int, leader: str, trailer: str) -> str:
        return LINES.pick(self.CAST, "caster", "intro", n=ru.num(n), leader=ru.short(leader), trailer=ru.short(trailer))

    def result_lines(self, table: dict, winner: dict, hand_name: str, pot: int, suckout: bool, before: float | None,
                     bigpot: bool) -> list[tuple[dict, str, str]]:
        name = winner["name"]
        key = ru.key_of(name)
        hand = ru.made(winner.get("cards") or [], table.get("board") or []) if hand_name else ""
        hand = hand.replace("только то, что на столе: ", "") or ru.hole(winner.get("cards") or [])
        fill = {"winner": ru.short(name), "winner_gen": ru.gen(name), "winner_dat": ru.dat(name), "a": ru.a(name),
                "pot": ru.chips(pot, acc=True), "Pot": ru.cap(ru.chips(pot)), "hand": hand,
                "pct": ru.pct(before or 0.0)}
        lines: list[tuple[dict, str, str]] = []
        if suckout:
            lines.append((CASTER, LINES.pick(self.CAST, "caster", "suckout", **fill), emotion("suckout")))
        elif hand_name and hand:
            bank = self.QUIPS.get(key, {})
            if "win" in bank and random.random() < 0.2:
                lines.append((CASTER, LINES.pick(bank, key, "win"), emotion("win")))
            else:
                lines.append((CASTER, LINES.pick(self.CAST, "caster", "showdown", **fill), emotion("showdown")))
        elif pot >= 15 * BB:
            lines.append((CASTER, LINES.pick(self.CAST, "caster", "foldwin", **fill), ""))
        if bigpot:
            lines.append((CASTER, LINES.pick(self.CAST, "caster", "bigpot", **fill), emotion("bigpot")))
        return lines


class ShowRu(Show):
    LOOK_BACK = ru.LOOK_BACK

    def react(self, topic: str) -> list[tuple]:
        return ru.react(topic, VOICES)

    @staticmethod
    def ru_name(key: str, name: str = "") -> str:
        return ru.short(key) if key in ru.NAMES else ru.short(name) if name else key

    def start_text(self, d: dict, entrants: int, lv: dict) -> str:
        text = self.pick(ru.START, title=ru.title(d["title"]), N=ru.cap(ru.players(entrants)),
                         stack=ru.chips(d["stack"]), sb=ru.num(lv.get("sb", 0)), bb=ru.num(lv.get("bb", 0)))
        return f"{text} {ru.FORMAT_NOTE.get(d.get('format', ''), '')}".strip()

    def level_text(self, d: dict, b: dict) -> str:
        ante = f", и анте {ru.num(b['ante'])}" if b.get("ante") else ""
        text = self.pick(ru.LEVEL, Level=ru.cap(f"{ru.ordinal(d['level'])} уровень"), sb=ru.num(b["sb"]),
                         bb=ru.num(b["bb"]), ante=ante)
        return text + " " + ru.ANTE_START if d.get("anteStarts") else text

    def bust_text(self, d: dict, place: int, entrants: int) -> str:
        bank = ru.BUST_FIRST if place == entrants else ru.BUST_THIRD if place == 3 else ru.BUST
        key = d.get("key", "")
        by = d.get("by") or ""
        where = ru.place(place)
        return self.pick(bank, name=self.ru_name(key, d.get("name", "")), name_gen=ru.gen(key or d.get("name", "")),
                         place=where, Place=ru.cap(where), by=ru.short(by) if by else "стол",
                         by_dat=ru.dat(by) if by else "столу", by_gen=ru.gen(by) if by else "стола")

    def headsup_text(self, keys: list[str]) -> str:
        return self.pick(ru.HEADS_UP, x=ru.short(keys[0]), y=ru.short(keys[1]))

    def winner_text(self, d: dict, runner_up: dict | None) -> str:
        key = d.get("key", "")
        title = ru.title(d["title"])
        text = self.pick(ru.WINNER, name=ru.NAMES.get(key, {}).get("name", self.ru_name(key, d.get("name", ""))),
                         title=title, Title=ru.cap(title), hands=ru.hands_count(d["hands"]),
                         short_gen=ru.gen(key), short_ins=ru.ins(key), ka="ка" if ru.she(key) else "")
        if runner_up:
            text += f" Второе место — {self.ru_name(runner_up.get('key', ''), runner_up.get('name', ''))}."
        return text

    def last_call_text(self, nxt: dict) -> str:
        title = ru.title(nxt.get("title", ""))
        return self.pick(ru.ONE_MINUTE, title=title, Title=ru.cap(title))

    def recap_text(self, last: dict, minutes: int) -> str:
        places = last.get("places") or []
        champ = places[0]
        hands_ = ru.hands_count(last["hands"])
        text = self.pick(ru.RESULTS, name=ru.NAMES.get(champ.get("key", ""), {}).get("name", champ["name"]),
                         title=ru.title(last["title"]), hands=hands_, Hands=ru.cap(hands_), minutes=ru.minutes(minutes))
        podium = [f"{ru.PLACE.get(p['place'], '')} — {self.ru_name(p['key'], p['name'])}" for p in places[1:3]]
        if podium:
            podium[0] = podium[0].replace(" — ", " место — ", 1)
            text += " " + ru.cap(", ".join(podium)) + "."
        return text

    def schedule_text(self, nxt: dict, mins: int) -> str:
        hpl = int(nxt.get("handsPerLevel", 0) or 0)
        when = "минуту" if mins <= 1 else ru.minutes(mins, acc=True)
        text = self.pick(ru.SCHEDULE, title=ru.title(nxt["title"]), when=when, stack=ru.chips(nxt.get("stack", 0)),
                         hpl=f"{ru.num(hpl, fem=True)} {ru.plural(hpl, 'раздачу', 'раздачи', 'раздач')}")
        form = ru.fmt(nxt.get("title", ""), nxt.get("format", ""))
        note = ru.FORMAT_NOTE.get(nxt.get("format", ""), "")
        return " ".join(x for x in (text, f"Формат — {form}." if form and not note else "", note) if x)

    def meet_text(self, c: dict, row: dict | None) -> str:
        key = c["key"]
        n = ru.NAMES.get(key, {})
        record = ""
        if row and row.get("events"):
            ev, wins = int(row["events"]), int(row["wins"])
            record = (f" В серии: {ru.num(ev)} {ru.plural(ev, 'турнир', 'турнира', 'турниров')}, "
                      f"{ru.num(wins, fem=True)} {ru.plural(wins, 'победа', 'победы', 'побед')}, {ru.points(row['points'])}.")
        return f"Знакомимся с игроками. {n.get('name', c['name'])}, «{n.get('nick', '')}». {ru.BIOS.get(key, '')}{record}"

    def break_banter(self) -> list[tuple]:
        return []   # шаблонных перепалок по-русски нет: будка не ответила — помолчим

    def champ_talk(self, last: dict) -> list[tuple]:
        return []

    def highlight(self, h: dict, i: int, total: int) -> str:
        players = {p["key"]: p for p in h.get("players", [])}
        wk, lk = h.get("winner", ""), h.get("loser", "")
        w, lo = players.get(wk, {}), players.get(lk, {})
        wn, ln = self.ru_name(wk, h.get("winnerName", "")), self.ru_name(lk, h.get("loserName", ""))
        board = h.get("board") or []
        wh, lh = ru.hole(w.get("cards", [])) or "свои карты", ru.hole(lo.get("cards", [])) or "свои карты"
        made = ru.made(w.get("cards", []), board).replace("только то, что на столе: ", "") or wh
        pot = ru.chips(h.get("pot", 0), acc=True)
        n = ru.num(h.get("hand", 0))
        kind = h.get("kind")
        if kind == "suckout":
            return (f"Раздача номер {n}. У {ru.gen(lk)} {lh}, у {ru.gen(wk)} {wh}, и {ln} был{ru.a(lk)} фаворитом: "
                    f"{ru.pct(lo.get('equity') or 0.0)}. А потом доска всё перевернула: у {ru.gen(wk)} {made}. Жестоко.")
        if kind == "cooler":
            lm = ru.made(lo.get("cards", []), board).replace("только то, что на столе: ", "") or lh
            return (f"Раздача номер {n} — кулер. У {ru.gen(lk)} {lm}, но у {ru.gen(wk)} {made}. "
                    f"Тут ничего не поделаешь.")
        if kind == "bluff":
            return (f"Помните раздачу номер {n}? У {ru.gen(wk)} — {wh}. Ничего. И всё равно {wn} "
                    f"выдавил{ru.a(wk)} всех из банка на {pot}.")
        if kind == "herocall":
            return (f"Раздача номер {n}. У {ru.gen(wk)} всего лишь {made}, но {wn} ответил{ru.a(wk)} до самого конца "
                    f"и был{ru.a(wk)} прав{ru.a(wk)}: у {ru.gen(lk)} — {lh}.")
        if kind == "final":
            return (f"И раздача, которая всё решила: у {ru.gen(wk)} {wh}, у {ru.gen(lk)} {lh}. Побеждает {made}, "
                    f"и титул уходит к {ru.dat(wk)}.")
        if kind == "knockout":
            busted = ", ".join(ru.short(k) for k in h.get("busted", [])) or ln
            return (f"Раздача номер {n} отправила домой: {busted}. У {ru.gen(wk)} {wh}, у {ru.gen(lk)} {lh}, "
                    f"и выстояла комбинация {ru.gen(wk)}: {made}.")
        return f"Самый большой банк дня: {ru.chips(h.get('pot', 0))} в раздаче номер {n}, и забрал{ru.a(wk)} его {wn}: {made}."

    async def series(self, tour: dict) -> None:
        history = tour.get("history") or []
        standings = tour.get("standings") or []
        if len(history) >= 2:
            won = [(r.get("no", 0), r.get("winner", ""), r.get("winnerName", "")) for r in history[1:4]]
            first, *rest = won
            text = (f"Ранее в серии: {ru.ordinal(first[0])} турнир выиграл{ru.a(first[1])} "
                    f"{self.ru_name(first[1], first[2])}" + "".join(
                        f", {ru.ordinal(no)} — {self.ru_name(k, nm)}" for no, k, nm in rest) + ".")
            await self.say(text, scene="standings", who=COHOST)
            await self.air()
        if standings:
            lead = standings[0]
            wins = int(lead.get("wins") or 0)
            text = (f"В общем зачёте серии лидирует {self.ru_name(lead['key'], lead.get('name', ''))}: "
                    f"{ru.points(lead['points'])} и {ru.num(wins)} {ru.plural(wins, 'титул', 'титула', 'титулов')}.")
            if len(standings) > 1:
                second = standings[1]
                gap = int(lead["points"]) - int(second["points"])
                who2 = self.ru_name(second["key"], second.get("name", ""))
                text += f" {who2} идёт вровень." if gap == 0 else f" {who2} отстаёт на {ru.points(gap)}."
            await self.say(text, scene="standings", who=COHOST)
            await self.air()


def read_turn() -> dict | None:
    try:
        return json.loads(TURN_FILE.read_text())
    except (OSError, ValueError):
        return None


async def run() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    poker = httpx.AsyncClient(base_url=POKER_URL, headers={"X-Arena-Key": ARENA_KEY}, timeout=10)
    voice = Voice(LANG)
    booth = Booth(ru.BIBLE, ru.WPS, pace=1.5)
    director = Director(poker, voice, booth, LANG)
    director.air_file = DATA / "air.json"
    caster = CasterRu(director)
    show = ShowRu(director, CASTER, CHARACTERS, hole_words)
    filler = Filler(director, CASTER, CHARACTERS)
    filler.templates = False
    booth.stats, booth.mood, booth.spirit = filler.stats, MOOD, SPIRIT
    filler_task = asyncio.create_task(filler.run())  # noqa: F841 — держим ссылку, чтобы задачу не собрали
    heartbeat = DATA / "heartbeat"
    handled = None      # (раздача, версия) хода, про который уже начали писать
    waiting: dict | None = None
    was_on = None
    log.info("dub runner: lang %s, following %s", LANG, TURN_FILE.parent)

    while True:
        heartbeat.touch()
        try:
            state = (await poker.get("/api/arena/state")).raise_for_status().json()
            on = watched(state, LANG)
            if on != was_on:
                log.info("track %s %s", LANG, "on air" if on else "not watched, resting")
                was_on = on
            director.muted = booth.muted = not on
            MOOD.follow()
            SPIRIT.follow()
            table = state.get("table") or {}
            if table:
                table["mood"] = mood_payload()  # filler смотрит тильт и настроение сюда
            filler.update(state)
            booth.update(state)
            for key, kind in MOOD.events:
                c = CHARS.get(key)
                if c and on:
                    why = (MOOD.state.get(key) or {}).get("why") or "a rough stretch"
                    director.beat("tilt", booth.task_tilt(c["short"], kind, why),
                                  [(COHOST, ru.tilt_line(c, kind, why), emotion(kind))],
                                  timeout=5.0, must=kind == "tilt", max_lines=2)
            MOOD.events.clear()
            if state.get("live") and table:
                tour = state.get("tournament")
                leaders = state.get("leaders") or []
                if tour and tour.get("phase") == "running":
                    caster.tour_hand = int(tour.get("hand") or 0) + 1
                    leaders = [{"name": s["name"]} for s in sorted(
                        (s for s in table.get("seats", []) if s), key=lambda s: -s.get("stack", 0))]
                await show.watch(tour)
                if not tour or tour.get("phase") == "running":
                    await caster.watch(table, leaders)
                    if runout(table) and on:
                        await director.hold()

            # Ход: играющий раннер пишет, что персонаж задумал, — объяснение пишем, пока он думает.
            turn = read_turn()
            if turn and turn.get("key") in CHARS:
                mark = (turn.get("hand"), turn.get("version"))
                age = time.time() - float(turn.get("at") or 0)
                if mark != handled and not turn.get("acted") and not turn.get("rejected") \
                        and age < float(turn.get("think") or 0) + 3:
                    handled = mark
                    waiting = start_move(director, booth, filler, turn, table)
                elif waiting and mark == waiting["mark"] and (turn.get("acted") or turn.get("rejected")):
                    finish_move(director, filler, waiting, turn, table)
                    waiting = None
            if waiting and time.monotonic() - waiting["since"] > waiting["think"] + TURN_STALE:
                if waiting["early"]:
                    waiting["early"].cancel()
                filler.expect(0)
                waiting = None
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("poker: %s", e)
            await asyncio.sleep(3)
        await asyncio.sleep(POLL)


def start_move(director: Director, booth: Booth, filler: Filler, turn: dict, table: dict) -> dict:
    char = CHARS[turn["key"]]
    move = {k: turn.get(k) for k in ("action", "amount", "intent", "ctx")}
    talk = turn.get("talk")
    think = float(turn.get("think") or 0)
    left = max(0.5, think - (time.time() - float(turn.get("at") or 0)))
    early = None
    if talk and booth.usable():
        task = booth.task_move(char, move, seat_named(table, char["name"]), left)
        early = asyncio.create_task(director.write("move", task, timeout=min(25.0, left + 10.0), max_lines=2,
                                                   urgent=True))
    filler.expect(time.monotonic() + left, talk=bool(talk))
    return {"mark": (turn.get("hand"), turn.get("version")), "char": char, "move": move, "talk": talk,
            "early": early, "think": think, "since": time.monotonic()}


def finish_move(director: Director, filler: Filler, waiting: dict, turn: dict, table: dict) -> None:
    filler.expect(0)
    early, talk = waiting["early"], waiting["talk"]
    if turn.get("rejected") or not talk:
        if early:
            early.cancel()
        return
    director.drop_optional()  # недописанное о раздумье уже не к месту
    char, ctx = waiting["char"], waiting["move"]["ctx"] or {}
    seat = seat_named(table, char["name"]) or {}
    cards, board = seat.get("cards") or [], table.get("board") or []
    topic_, must = talk[0], bool(talk[1])

    def fallback() -> list[tuple]:
        hand = ru.move_hand(char["key"], ctx, cards, board)
        return [(CASTER, ru.explain(char, ctx, move_topic(ctx), hand), emotion(topic_))]
    director.queue(lambda: director.settle(early, SETTLE, fallback), must=must)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run())
