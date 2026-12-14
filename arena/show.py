"""Турнир в эфире: что говорит комментатор и что в это время на экране.

Во время игры — старт, рост блайндов, вылеты, хедз-ап и чемпион, по событиям
турнира из снимка (`tournament.events`). В перерыве — сценарий как на
настоящем турнире: итоги, хайлайты прошедшего турнира, прошлые турниры и
таблица серии, расписание, знакомство с игроками и отсчёт до старта. У реплики
перерыва есть сцена (scene): страница /tv переключает экран в тот миг, когда
реплика начинает звучать.

Говорят двое (banter.py): Norman Chatt ведёт — старт, уровни, вылеты,
чемпион, расписание; Kara Spott разбирает — хайлайты, таблица серии,
знакомство с игроками — и коротко откликается на большие моменты. В перерыве
они ещё и переговариваются между собой.

Слова пишет будка (booth.py): события турнира — по фактам из события, итоги
с хайлайтами — одним заходом со сценами, болтовню в перерыве — по подсказанному
углу. Шаблоны здесь же остались запасным путём; расписание и отсчёт — всегда
шаблоны (там важны точные минуты). Голос — тот же Kokoro.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Callable

from banter import Banter, emotion, react
from characters import COHOST

log = logging.getLogger("arena.show")

ORDINAL_WORD = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth",
                9: "ninth", 10: "tenth"}

START = [
    "Shuffle up and deal! {title} is under way. {n} players, {stack} chips each, blinds start at {sb} and {bb}.",
    "Here we go, {title}. {n} players, {stack} chips apiece, and only one of them leaves with the title.",
    "Cards are in the air for {title}! {stack} chips each, and no rebuys. Lose them, and you're watching from the rail.",
]
LEVEL = [
    "Blinds are going up. Level {level}: {sb} and {bb}{ante}.",
    "New level, level {level}. The blinds are now {sb} and {bb}{ante}. The pressure is on.",
    "Level {level}. {sb} and {bb}{ante}. Short stacks, this is your wake-up call.",
]
ANTE_START = "The antes are in play now, so every pot just got a little bigger."
BUST_FIRST = [
    "{name} is the first player out! {Place} place, and {by} takes the chips.",
    "And we have our first casualty. {name} is out in {place} place, courtesy of {by}.",
]
BUST = [
    "That's the end of the road for {name}. {Place} place. {by} does the damage.",
    "{name} is eliminated in {place} place, and {by} stacks the chips.",
    "Goodbye, {name}. {Place} place. {by} sends him to the rail.",
]
BUST_THIRD = [
    "{name} goes out in third place, one step short of heads-up. {by} with the knockout.",
]
HEADS_UP = [
    "And we are heads-up! {a} against {b}, for the title.",
    "Two left. {a} versus {b}. One of them is about to be a champion.",
]
WINNER = [
    "It's over! {name} wins {title}! After {hands} hands, the title belongs to {short}.",
    "{name} is your champion! {title} goes to {short}, after {hands} hands.",
]
RESULTS = [
    "What a tournament. {name} takes down {title} after {hands} hands and {minutes} minutes.",
    "Let's look back at {title}. {hands} hands, {minutes} minutes, and one champion: {name}.",
]
ONE_MINUTE = [
    "One minute to go before {title}. Players, find your seats.",
    "Sixty seconds, folks. {title} is about to begin.",
]
SCHEDULE = [
    "Next up: {title}, in {when}. {stack} chips each, blinds up every {hpl} hands.",
    "Coming up in {when}, {title}. {stack} chips a player, and the blinds climb every {hpl} hands.",
]
# О чём ведущие болтают в перерыве, если слова пишет будка (break_chat), и какая
# графика в это время на экране: экран сам ничего не показывает, только под слова.
BREAK_ANGLES = [
    ("who they fancy in the next event and why, and a coffee bet on it", "schedule"),
    ("what the last tournament showed about one player's game", "results"),
    ("the series race: who has been climbing fastest, who is slipping, who badly needs a result", "race"),
    ("the next event's format and its twist, and which player's style it suits", "schedule"),
    ("a running bit between the two hosts, then back to the poker", "schedule"),
    ("the best and the worst decision of the last tournament", "results"),
    ("who looks different coming into the next event: one player's mood (MOODS in the brief), why, and what it "
     "could do to their game", "schedule"),
    ("the series table: who is in form, who has gone quiet, who is new to the series", "standings"),
    ("the events further down the schedule (a heads-up duel, the full ring of all ten, bounties, random stacks): "
     "which one they'd most like to call, and who it suits", "schedule"),
]
MOOD_AT_START = 0.5     # как часто на старте турнира будка получает «за чьим настроением последить»

FORMAT_NOTE = {
    "turbo": "It's a turbo, so don't blink.",
    "deep": "Deep stacks tonight, so there's room to actually play some poker.",
    "classic": "",
    "duel": "It's a heads-up duel: one on one, nowhere to hide.",
    "hyper": "It's a hyper turbo: blinds up every three hands.",
    "mystery": "And the starting stacks were drawn at random, so check the chip counts.",
    "bounty": "It's a bounty event: every knockout is worth a bonus series point.",
    "fullring": "All ten players at one table!",
}


def minutes_text(n: int) -> str:
    return "about a minute" if n <= 1 else f"about {n} minutes"


def spoken(title: str) -> str:
    """«Event #6 · Turbo» → «Event 6, Turbo»: так его и произносит голос, и видно в субтитрах."""
    return title.replace("#", "").replace(" · ", ", ")


class Show:
    def __init__(self, director, caster: dict, characters: list[dict], hole_words: Callable[[list[str]], str]) -> None:
        self.director = director
        self.caster = caster
        self.chars = {c["key"]: c for c in characters}
        self.hole_words = hole_words
        self.seen = -1
        self.tour: dict | None = None
        self.skew = 0.0
        self.break_for: int | None = None
        self.task: asyncio.Task | None = None
        self.last_pick: dict[str, str] = {}
        self.introduced: set[str] = set()
        self.banter = Banter(characters)
        self.last_angle = ""

    # ------------------------------------------------------------- помощники
    # Всё, что звучит шаблоном, — через методы *_text и react: у русской дорожки
    # (dub.ShowRu) они свои, сценарий перерыва и события — общие.

    LOOK_BACK = "Let's look at the hands that decided it."

    def react(self, topic: str) -> list[tuple[dict, str, str]]:
        return react(topic)

    def pick(self, bank: list[str], **fill) -> str:
        key = bank[0]
        fresh = [line for line in bank if line != self.last_pick.get(key)] or bank
        line = random.choice(fresh)
        self.last_pick[key] = line
        return line.format(**fill)

    def short(self, key: str, name: str = "") -> str:
        c = self.chars.get(key)
        return c["short"] if c else (name or key)

    def left(self) -> float:
        """Секунд до старта следующего турнира по часам сервера."""
        if not self.tour or not self.tour.get("startsAt"):
            return 0.0
        return self.tour["startsAt"] / 1000 - (time.time() + self.skew)

    async def say(self, text: str, scene: str = "", must: bool = True, who: dict | None = None, topic: str = "") -> None:
        """Реплика; topic — о чём она, по нему лицо и темп голоса (banter.emotion)."""
        if not text:
            return
        await self.director.say(who or self.caster, "cast", text, must=must, scene=scene, emo=emotion(topic))

    async def chat(self, lines: list[tuple[dict, str, str]], scene: str = "") -> None:
        """Перепалка двоих в эфир подряд."""
        if lines:
            await self.director.dialogue(lines, scene=scene)

    async def air(self, gap: float = 2.5) -> None:
        """Дождаться, пока договорит, и выдержать паузу."""
        await self.director.wait_air(40.0)
        await asyncio.sleep(gap)

    # --------------------------------------------------------------- снаружи

    async def watch(self, tour: dict | None) -> None:
        if not tour:
            return
        self.tour = tour
        self.skew = tour.get("now", time.time() * 1000) / 1000 - time.time()
        await self.on_events(tour.get("events") or [])
        if tour.get("phase") == "break":
            no = tour.get("event", {}).get("no")
            if self.break_for != no and (self.task is None or self.task.done()):
                self.break_for = no
                self.task = asyncio.create_task(self.intermission())
        elif self.task and not self.task.done():
            self.task.cancel()

    # ------------------------------------------------------------ во время игры

    async def on_events(self, events: list[dict]) -> None:
        if self.seen < 0:
            # Первый взгляд после запуска: старое не пересказываем.
            self.seen = max((e["id"] for e in events), default=0)
            return
        for e in events:
            if e["id"] <= self.seen:
                continue
            self.seen = e["id"]
            try:
                await self.on_event(e["kind"], e.get("data") or {})
            except (KeyError, TypeError, ValueError) as err:
                log.warning("event %s: %s", e.get("kind"), err)

    async def on_event(self, kind: str, d: dict) -> None:
        """Событие турнира: слова пишет будка по фактам, шаблон — если не ответит. Раннер не ждёт."""
        booth = self.director.booth
        if kind == "start":
            lv = d.get("level", {})
            entrants = d.get("field") or len((self.tour or {}).get("players") or []) or 6
            text = self.start_text(d, entrants, lv)
            note = FORMAT_NOTE.get(d.get("format", ""), "")
            event = (self.tour or {}).get("event") or {}
            stacks = d.get("stacks") or {}
            chips = (("stacks drawn at random: " + ", ".join(
                f"{self.short(k)} {v:,}" for k, v in sorted(stacks.items(), key=lambda kv: -kv[1])))
                if d.get("mystery") and stacks else f"{d['stack']:,} chips each")
            facts = (f"{spoken(d['title'])} starts now: {entrants} players, {chips}, no rebuys, "
                     f"blinds {lv.get('sb', 0):,}/{lv.get('bb', 0):,}, going up every "
                     f"{event.get('handsPerLevel', '?')} hands. Format: {d.get('formatTitle') or 'classic'}. "
                     f"{d.get('blurb', '')} {note}"
                     + (f" Why these two: {d['matchupText']}" if d.get("matchupText") else "")
                     + (" Sitting this one out: " + ", ".join(self.short(k) for k in d["sittingOut"]) + "."
                        if d.get("sittingOut") else ""))
            notable = booth.spirit.notable() if booth.spirit else []
            if notable and random.random() < MOOD_AT_START:
                key = random.choice(notable)
                facts += f" A mood to watch, if Kara wants it: {self.short(key)} comes in {booth.spirit.describe(key)}."
            booth.story.clear()  # новый турнир — новые отсылки
            # Стеки жребием видно по таблице фишек — её и показываем, пока об этом говорят.
            self.director.beat("start", booth.task_event("start", facts), [(self.caster, text, emotion("start"))],
                               timeout=8.0, must=True, max_lines=3, scene="chips" if d.get("mystery") else "")
        elif kind == "level":
            b = d.get("blinds", {})
            ante = f", with a {b['ante']:,} big blind ante" if b.get("ante") else ""
            text = self.level_text(d, b)
            facts = (f"Blinds go up: level {d['level']}, {b['sb']:,}/{b['bb']:,}{ante}."
                     + (" Antes start now: every pot gets bigger." if d.get("anteStarts") else ""))
            # Кому новый уровень больнее всех — по таблице фишек: она на экране, пока об этом говорят.
            self.director.beat("level", booth.task_event("level", facts),
                               lambda: [(self.caster, text, emotion("level"))] + self.react("level"),
                               timeout=6.0, max_lines=2, scene="chips")
        elif kind == "bust":
            place = int(d["place"])
            if place <= 2:
                return  # второе место назовём вместе с чемпионом
            entrants = len((self.tour or {}).get("players") or []) or 6
            word = ORDINAL_WORD.get(place, f"{place}th")
            name = self.short(d["key"], d["name"])
            by = self.short(d.get("by", ""), d.get("byName", "")) if d.get("by") else "the table"
            text = self.bust_text(d, place, entrants)
            facts = (f"{name} is eliminated in {word} place on hand {d.get('hand', '?')}, knocked out by {by}"
                     + (f"; {name} had {self.hole_words(d['cards'])}" if d.get("cards") else "")
                     + (f"; {by} won it with {d['handName'].lower()}" if d.get("handName") else "")
                     + f". {d.get('left', '?')} players left."
                     + (" First player out." if place == entrants else "")
                     + (" One away from heads-up." if place == 3 else "")
                     + (f" Bounty event: {by} collects the bounty, {d.get('byKos', 1)} "
                        f"head{'s' if d.get('byKos', 1) != 1 else ''} so far, a bonus series point each."
                        if d.get("bounty") else ""))
            booth.remember(f"Hand {d.get('hand', '?')}: {name} busted in {word} place, knocked out by {by}.")
            self.director.beat("bust", booth.task_event("bust", facts),
                               lambda: [(self.caster, text, emotion("bust"))] + self.react("bust"),
                               timeout=6.0, must=True, max_lines=2, scene="chips")
        elif kind == "headsup":
            keys = d.get("keys") or []
            if len(keys) == 2:
                text = self.headsup_text(keys)
                stacks = {p.get("key"): p.get("stack", 0) for p in (self.tour or {}).get("players") or []}
                facts = ("Heads-up for the title: " + " against ".join(
                    f"{self.short(k)} ({stacks.get(k, 0):,} chips)" for k in keys) + ".")
                self.director.beat("headsup", booth.task_event("headsup", facts),
                                   lambda: [(self.caster, text, emotion("headsup"))] + self.react("headsup"),
                                   timeout=8.0, must=True, max_lines=3, scene="chips")
        elif kind == "winner":
            last = (self.tour or {}).get("last") or {}
            places = last.get("places") or []
            second = ""
            runner_up = None
            if last.get("no") == d.get("no") and len(places) >= 2:
                runner_up = places[1]
                second = self.short(places[1]["key"], places[1]["name"])
            text = self.winner_text(d, runner_up)
            facts = (f"{self.short(d['key'])} ({d['name']}) wins {spoken(d['title'])} after {d['hands']} hands."
                     + (f" {second} finishes second." if second else ""))
            self.director.beat("winner", booth.task_event("winner", facts),
                               lambda: [(self.caster, text, emotion("winner"))] + self.react("winner"),
                               timeout=8.0, must=True, max_lines=3, scene="results")

    # ------------------------------------------------------------------ перерыв

    async def intermission(self) -> None:
        try:
            await self._intermission()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — сценарий перерыва не должен ронять раннер
            log.warning("intermission failed: %s", e)

    async def _intermission(self) -> None:
        await asyncio.sleep(4)
        await self.director.wait_air(20.0)
        tour = self.tour or {}
        last = tour.get("last")
        # Итоги, хайлайты и разговор о чемпионе будка пишет одним заходом; нет — шаблоны.
        if last and self.left() > 45 and not await self.recap_booth(last):
            await self.recap(last)
            if self.left() > 60:
                await self.chat(self.champ_talk(last), scene="results")
                await self.air()
        if self.left() > 45:
            await self.series(tour)
        if self.left() > 60:
            await self.race(tour)
        if self.left() > 30:
            await self.schedule()
        # Пока есть время — знакомим с игроками, изредка напоминаем расписание.
        spoke = 0
        while self.left() > 75:
            await asyncio.sleep(min(45.0, self.left() - 70))
            if self.left() <= 75:
                break
            spoke += 1
            if spoke % 3 == 0:
                await self.schedule()
            elif spoke % 3 == 1:
                await self.introduce()
            else:
                await self.break_chat()
            await self.air()
        wait = self.left() - 60
        if wait > 0:
            await asyncio.sleep(wait)
        if self.left() > 20:
            nxt = ((self.tour or {}).get("schedule") or [{}])[0]
            await self.say(self.last_call_text(nxt), scene="schedule", topic="countdown")

    async def recap(self, last: dict) -> None:
        places = last.get("places") or []
        if not places:
            return
        minutes = max(1, round((last.get("endedAt", 0) - last.get("startedAt", 0)) / 60000))
        await self.say(self.recap_text(last, minutes), scene="results", topic="results")
        await self.air()
        highlights = last.get("highlights") or []
        if highlights and self.left() > 60:
            await self.say(self.LOOK_BACK, scene="highlight:0")
            await self.air(1.0)
        for i, h in enumerate(highlights):
            if self.left() < 60:
                break
            await self.say(self.highlight(h, i, len(highlights)), scene=f"highlight:{i}", who=COHOST,
                           topic="suckout" if h.get("kind") == "suckout" else "highlight")
            await self.air(4.0)

    async def recap_booth(self, last: dict) -> bool:
        """Сегмент итогов от будки: результат, по реплике-две на каждый хайлайт (со сценой), чемпион.

        Факты берём из тех же шаблонов, что звучали бы сами (они точные), — модель пересказывает живо.
        """
        booth = self.director.booth
        places = last.get("places") or []
        if not places or not booth.usable():
            return False
        minutes = max(1, round((last.get("endedAt", 0) - last.get("startedAt", 0)) / 60000))
        facts = (f"{spoken(last['title'])} is over after {last['hands']} hands and {minutes} minutes. Final places: "
                 + ", ".join(f"{ORDINAL_WORD.get(p['place'], p['place'])} {self.short(p['key'], p['name'])}"
                             for p in places) + ".")
        highlights = last.get("highlights") or []
        notes = [f"({h.get('kind', 'big pot')}) {self.highlight(h, i, len(highlights))}" for i, h in enumerate(highlights)]
        scenes = {"results"} | {f"highlight:{i}" for i in range(len(highlights))}
        clips = await self.director.write("recap", booth.task_recap(facts, notes), timeout=30.0, max_lines=12,
                                          scenes=scenes, scene="results")
        if not clips:
            return False
        for c in clips:
            if self.left() < 45:
                break
            await self.director.play([c])
            await self.air(4.0 if c["scene"].startswith("highlight") else 1.5)
        return True

    async def break_chat(self) -> None:
        """Разговор двоих в перерыве: угол и графику подсказываем, слова — будки; не вышло — шаблонная перепалка."""
        booth = self.director.booth
        if booth.usable():
            has = {"results": bool((self.tour or {}).get("last")),
                   "race": len(((self.tour or {}).get("race") or {}).get("events") or []) >= 2,
                   "standings": bool((self.tour or {}).get("standings"))}
            angles = [a for a in BREAK_ANGLES if a[0] != self.last_angle and has.get(a[1], True)] or BREAK_ANGLES[:1]
            angle, scene = random.choice(angles)
            self.last_angle = angle
            clips = await self.director.write("break", booth.task_break_chat(angle, 18.0, scene), timeout=25.0,
                                              max_lines=5, scene=scene)
            if clips:
                await self.director.play(clips)
                return
        await self.chat(self.break_banter(), scene="schedule")

    async def race(self, tour: dict) -> None:
        """Гонка серии графиком: кто за последние турниры набрал больше всех. Только словами будки."""
        booth = self.director.booth
        race = tour.get("race") or {}
        if len(race.get("events") or []) < 2 or len(race.get("lines") or []) < 2 or not booth.usable():
            return
        clips = await self.director.write(
            "break", booth.task_break_chat("the series race chart: Kara reads it (who has climbed fastest over these "
                                           "events, who is slipping, how close the top is), Norman reacts", 14.0, "race"),
            timeout=25.0, max_lines=4, scene="race")
        if clips:
            await self.director.play(clips)
            await self.air()

    def break_banter(self) -> list[tuple[dict, str, str]]:
        """Шаблонная перепалка в перерыв, если будка не ответила."""
        return self.banter.intermission()

    def champ_talk(self, last: dict) -> list[tuple[dict, str, str]]:
        """Перепалка о только что сыгранном турнире: чемпион и кто-то из остальных."""
        places = last.get("places") or []
        if not places:
            return []
        champ = self.short(places[0]["key"], places[0]["name"])
        rest = [self.short(p["key"], p["name"]) for p in places[1:]]
        return self.banter.intermission(champ=champ, other=random.choice(rest) if rest else "")

    def highlight(self, h: dict, i: int, total: int) -> str:
        players = {p["key"]: p for p in h.get("players", [])}
        w = players.get(h.get("winner"), {})
        lo = players.get(h.get("loser"), {})
        wn = self.short(h.get("winner", ""), h.get("winnerName", ""))
        ln = self.short(h.get("loser", ""), h.get("loserName", ""))
        wh = self.hole_words(w.get("cards", []))
        lh = self.hole_words(lo.get("cards", []))
        made = (h.get("handName") or "").lower()
        pot = f"{h.get('pot', 0):,}"
        n = h.get("hand")
        kind = h.get("kind")
        if kind == "suckout":
            pct = round((lo.get("equity") or 0) * 100)
            return (f"Hand {n}. {ln} got it all in with {lh} against {wn}'s {wh}, a {pct} percent favorite. "
                    f"And then the board gave {wn} {made or 'the win'}. Brutal.")
        if kind == "cooler":
            return (f"Hand {n} was a cooler. {ln} had {(lo.get('handName') or '').lower() or lh}, "
                    f"and ran straight into {wn}'s {made}. Nothing to be done there.")
        if kind == "bluff":
            return f"Remember hand {n}? {wn} held {wh}. Nothing. And still pushed everyone off a {pot} chip pot."
        if kind == "herocall":
            return (f"Hand {n}. {wn} called it all down with just {made or wh}, and was right. "
                    f"{ln} was firing with {lh}.")
        if kind == "final":
            return (f"And the hand that decided it all: {wn} with {wh}, {ln} with {lh}. "
                    f"{made.capitalize() or 'The best hand'} wins it, and the title goes to {wn}.")
        if kind == "knockout":
            busted = ", ".join(self.short(k) for k in h.get("busted", [])) or ln
            return f"Hand {n} sent {busted} home: {wn}'s {wh} against {lh}, and {made or 'the better hand'} held up."
        return f"The biggest pot of the day: {pot} chips in hand {n}, and {wn} scooped it with {made or wh}."

    async def series(self, tour: dict) -> None:
        history = tour.get("history") or []
        standings = tour.get("standings") or []
        if len(history) >= 2:
            earlier = ", ".join(f"event {r['no']} went to {self.short(r.get('winner', ''), r.get('winnerName', ''))}"
                                for r in history[1:4])
            await self.say(f"Earlier in the series: {earlier}.", scene="standings", who=COHOST)
            await self.air()
        if standings:
            lead = standings[0]
            titles = f"{lead['wins']} title{'s' if lead['wins'] != 1 else ''}"
            text = (f"In the series standings, {self.short(lead['key'], lead['name'])} leads with "
                    f"{lead['points']} points and {titles}.")
            if len(standings) > 1:
                second = standings[1]
                gap = lead["points"] - second["points"]
                text += (f" {self.short(second['key'], second['name'])} is "
                         f"{'level on points' if gap == 0 else f'{gap} points back'}.")
            await self.say(text, scene="standings", who=COHOST)
            await self.air()

    async def schedule(self) -> None:
        nxt = ((self.tour or {}).get("schedule") or [{}])[0]
        if not nxt.get("title"):
            return
        mins = max(1, round(self.left() / 60))
        await self.say(self.schedule_text(nxt, mins), scene="schedule")
        await self.air()

    async def introduce(self) -> None:
        # Знакомим с теми, кто сядет за следующий турнир; состава нет — с любым.
        lineup = [k for k in (((self.tour or {}).get("schedule") or [{}])[0].get("lineup") or []) if k in self.chars]
        field = lineup or list(self.chars)
        pool = [k for k in field if k not in self.introduced]
        if not pool:
            self.introduced -= set(field)
            pool = field
        key = random.choice(pool)
        self.introduced.add(key)
        c = self.chars[key]
        standings = {r["key"]: r for r in (self.tour or {}).get("standings") or []}
        row = standings.get(key)
        record = ""
        if row and row.get("events"):
            record = (f" In the series so far: {row['events']} events, {row['wins']} "
                      f"win{'s' if row['wins'] != 1 else ''}, {row['points']} points.")
        booth = self.director.booth
        if booth.usable():
            angle = (f"meet the field: Kara introduces {c['short']} ({c['name']}, \"{c.get('nickname', '')}\") to "
                     f"anyone just joining: who {c.get('pronoun', 'he')} is and how {c.get('pronoun', 'he')} plays, "
                     f"and Norman jumps in.{record or ' No series record yet.'}"
                     + (f" Coming into the next event {c['short']} looks {booth.spirit.describe(key)}."
                        if booth.spirit and booth.spirit.describe(key) else ""))
            clips = await self.director.write("break", booth.task_break_chat(angle, 16.0), timeout=25.0,
                                              max_lines=4, scene="schedule")
            if clips:
                await self.director.play(clips)
                return
        await self.say(self.meet_text(c, row), scene="schedule", must=False, who=COHOST, topic="meet")

    # ------------------------------------------------------------ шаблоны (английская дорожка)

    def start_text(self, d: dict, entrants: int, lv: dict) -> str:
        text = self.pick(START, title=spoken(d["title"]), n=entrants, stack=f"{d['stack']:,}",
                         sb=f"{lv.get('sb', 0):,}", bb=f"{lv.get('bb', 0):,}")
        return f"{text} {FORMAT_NOTE.get(d.get('format', ''), '')}".strip()

    def level_text(self, d: dict, b: dict) -> str:
        ante = f", with a {b['ante']:,} big blind ante" if b.get("ante") else ""
        text = self.pick(LEVEL, level=d["level"], sb=f"{b['sb']:,}", bb=f"{b['bb']:,}", ante=ante)
        return text + " " + ANTE_START if d.get("anteStarts") else text

    def bust_text(self, d: dict, place: int, entrants: int) -> str:
        bank = BUST_FIRST if place == entrants else BUST_THIRD if place == 3 else BUST
        word = ORDINAL_WORD.get(place, f"{place}th")
        by = self.short(d.get("by", ""), d.get("byName", "")) if d.get("by") else "the table"
        return self.pick(bank, name=self.short(d["key"], d["name"]), place=word, Place=word.capitalize(), by=by)

    def headsup_text(self, keys: list[str]) -> str:
        return self.pick(HEADS_UP, a=self.short(keys[0]), b=self.short(keys[1]))

    def winner_text(self, d: dict, runner_up: dict | None) -> str:
        text = self.pick(WINNER, name=d["name"], title=spoken(d["title"]), hands=d["hands"], short=self.short(d["key"]))
        if runner_up:
            text += f" {self.short(runner_up['key'], runner_up['name'])} finishes second."
        return text

    def last_call_text(self, nxt: dict) -> str:
        return self.pick(ONE_MINUTE, title=spoken(nxt.get("title", "the next event")))

    def recap_text(self, last: dict, minutes: int) -> str:
        places = last.get("places") or []
        champ = places[0]
        text = self.pick(RESULTS, name=champ["name"], title=spoken(last["title"]), hands=last["hands"], minutes=minutes)
        podium = [p for p in places[1:3]]
        if podium:
            text += " " + ", ".join(f"{self.short(p['key'], p['name'])} {ORDINAL_WORD.get(p['place'], '')}"
                                    for p in podium) + "."
        return text

    def schedule_text(self, nxt: dict, mins: int) -> str:
        text = self.pick(SCHEDULE, title=spoken(nxt["title"]), when=minutes_text(mins), stack=f"{nxt.get('stack', 0):,}",
                         hpl=nxt.get("handsPerLevel", 0))
        note = FORMAT_NOTE.get(nxt.get("format", ""), "")
        return f"{text} {note} {nxt.get('matchupText', '')}".strip()

    def meet_text(self, c: dict, row: dict | None) -> str:
        record = ""
        if row and row.get("events"):
            record = (f" In the series so far: {row['events']} events, {row['wins']} "
                      f"win{'s' if row['wins'] != 1 else ''}, {row['points']} points.")
        return f"Let's meet the field. {c['name']}, {c.get('nickname', '')}. {c.get('bio', '')}{record}"
