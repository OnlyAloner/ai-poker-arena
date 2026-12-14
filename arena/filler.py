"""Комментатор заполняет тишину: эфир не молчит подолгу, но и не болтает без умолку.

Фоновая задача раз в секунду смотрит, сколько эфир молчит. Молчит дольше
порога (4–6.5 с, каждый раз заново) — Norman Chatt вбрасывает одну реплику по
тому, что сейчас на столе. Если персонаж сел думать надолго (8+ с) над
непростым решением, про его руку говорим сразу, не дожидаясь порога:

- spot     — кто думает, что у него на руках и против какой ставки («что бы вы сделали?»);
- equity   — кто впереди после флопа и сколько процентов;
- stack    — у кого короткий стек, кто лидер по фишкам;
- stats    — статистика сессии: кто самый тугой, кто самый азартный, самый большой банк;
- history  — вспомнить большую раздачу из недавних: кто, сколько, с чем;
- tour     — уровень блайндов, сколько игроков осталось, сколько раздач до повышения;
- bio / style — знакомство с персонажем: кто он и как играет;
- joke     — подколка про персонажа;
- tilt     — кто завёлся от проигрышей (поле mood снимка, его подкладывает раннер);
- vibe     — с каким настроением кто-то сел на этот турнир (arena/spirit.py) и как это видно в игре;
- tip      — совет по покеру для зрителя;
- series   — таблица серии: кто лидирует, кто догоняет (справа выезжает её карточка);
- next     — что дальше в расписании: форматы, дуэль, полный стол (карточка «что дальше»);
- cta      — редкая просьба поставить лайк.

У тем stack, series и next своя графика (Booth.FILL_SCENE): она на экране,
пока реплика звучит, и будка знает, что говорит о ней. Сама графика без слов
не выезжает (25.09, хозяин: что показали — о том и говорят).

У каждой темы своя пауза (cooldown), одна тема подряд не повторяется, и
реплика не звучит, если ход вот-вот случится — тогда её перебьёт объяснение
хода. В перерыв турнира говорит show.py, здесь молчим; на олл-ин раскрутке,
когда ходить уже некому, — тоже (там говорит Caster, а на /tv сердцебиение).

Слова пишет будка (booth.py): здесь выбирается угол (тема с её паузой и
весом), модель получает его подсказкой вместе со всем столом и сама решает,
что сказать — одну реплику или обмен двоих. Писать начинаем заранее, за время
ответа модели до конца паузы. Шаблон темы — запасной путь: будка не ответила
или вышел лимит — звучит он, как раньше.

Видит всё, что видит зритель (снимок стола из /api/arena/state → table).
В решения игроков отсюда ничего не уходит.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time

from banter import Banter, emotion, voice_of

log = logging.getLogger("arena.filler")

RANK_WORD = {"2": "deuce", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight",
             "9": "nine", "T": "ten", "J": "jack", "Q": "queen", "K": "king", "A": "ace"}
RANK_ORDER = "23456789TJQKA"
STREET_NEXT = {"preflop": "the flop", "flop": "the turn", "turn": "the river"}

# Сколько секунд тема молчит после того, как прозвучала.
COOLDOWN = {"spot": 15, "equity": 25, "stack": 60, "stats": 45, "tour": 90, "bio": 120, "style": 120,
            "joke": 120, "tip": 150, "cta": 1500, "tilt": 60, "history": 90, "banter": 60, "vibe": 300,
            "series": 240, "next": 360}
GAP = (4.0, 6.5)        # сколько тишины терпим, секунд (каждый раз случайно в этих пределах)
# Вес темы при выборе: чем больше, тем чаще.
WEIGHT = {"spot": 6, "equity": 5, "stack": 3, "stats": 4, "tour": 2, "bio": 2, "style": 2, "joke": 3, "tip": 2,
          "cta": 1, "tilt": 4, "history": 3, "banter": 4, "vibe": 2, "series": 3, "next": 2}

SPOT = [
    "{name} is thinking it over with {hand}. {Facing} What would you do here?",
    "Decision time for {name}, holding {hand}. {Facing}",
    "{name} has {hand}. {Facing} {Chance}",
    "Look at {name}'s cards: {hand}. {Facing} Tough spot.",
]
SPOT_CHECKED = [
    "{name} has {hand} and the action is on {him}. Bet, or check it through?",
    "Nobody has bet yet. {name} holds {hand}. {Chance}",
]
EQUITY = [
    "Right now {a} is ahead: {pa} percent to win with {ha}. {b} needs help on {next}.",
    "{a} is the favorite here, {pa} percent. {b} is hoping for something good on {next}.",
    "Where we stand: {a} {pa} percent, {b} {pb}.",
]
EQUITY_MULTI = [
    "{n} players still in. {a} leads with {pa} percent.",
    "A multi-way pot. {a} is out in front with {ha}, {pa} percent to win.",
]
SHORT = [
    "{name} is down to {bb} big blinds. Expect a shove soon.",
    "Keep an eye on {name}: only {bb} big blinds left. The next good hand goes all in.",
    "{name} is getting short, {bb} big blinds. Every pot matters now.",
]
LEADER = [
    "{name} leads the table with {stack} chips.",
    "The chip leader right now is {name}, sitting on {stack}.",
    "{name} has the biggest stack at the table: {stack} chips.",
]
TIGHT = ["{name} has played just {v} of {h} hands so far. Patience, or fear?",
         "Only {v} hands played out of {h} for {name}. The tightest player at the table."]
LOOSE = ["{name} has put money in {v} of {h} hands. Nobody plays more pots.",
         "{name} is involved in almost everything: {v} of {h} hands."]
AGGRO = ["{name} has raised {r} times already, more than anyone else at this table.",
         "The most aggressive player so far? {name}, with {r} raises."]
BIGPOT = ["The biggest pot so far: {pot} chips, taken down by {name}.",
          "{name} still owns the biggest pot of the session, {pot} chips."]
HISTORY = ["Remember hand {n}? {name} took down {pot} chips with {hand}.",
           "Going back to hand {n}: {name} won a {pot} pot with {hand}. The table hasn't forgotten.",
           "Hand {n} is still the one to talk about: {pot} chips to {name}, with {hand}."]
WINS = ["{name} has won {w} pots already, the most at this table.",
        "Nobody has dragged more pots than {name}: {w} so far."]
TOUR = [
    "We're in level {n}. Blinds {sb} and {bb}{ante}. {left} hands until they go up.",
    "{players} players left in the {title}. Blinds are {sb} and {bb}.",
    "Level {n}, and the blinds go up in {left} hands. The short stacks can feel it.",
]
BIO = ["A quick word on {name}, \"{nickname}\". {bio}",
       "In case you just joined us: {name}, \"{nickname}\". {bio}"]
STYLE = ["Keep an eye on {short}. {style}",
         "How does {short} play? {style}",
         "A word on {short}'s game: {style}"]
STYLE_SHORT = {
    "hellmouth": "He folds ninety percent of his hands and complains about the other ten.",
    "negreanoo": "Lots of small raises, lots of talking, and a read on everybody.",
    "ivory": "Aggressive, fearless, and almost impossible to read.",
    "dwarn": "He plays nearly every hand and bets like chips are free.",
    "moneytaker": "He calls. And calls. And then he calls again.",
    "harmless": "Patient, polite, and she loves a good trap.",
    "handsome": "Any two cards, any time, and the bigger the bluff, the better.",
    "boree": "Calm, balanced, and she has always done the math.",
    "sidle": "Quiet and patient, and when he finally bets, believe him.",
    "selfbest": "Big overbets, constant pressure, and a plan behind every one.",
}
TIPS = [
    "Quick poker tip: position is power. Acting last means you see what everyone else does first.",
    "Poker tip: pot odds. If you need to call 100 to win 400, you only need to win one time in five.",
    "A tip for new viewers: a flush draw on the flop hits by the river about one time in three.",
    "Here's a rule of thumb: count your outs, multiply by four on the flop and by two on the turn. That's your rough percentage.",
    "Poker tip: the best bluffs tell a story that makes sense from the first bet to the last.",
    "Quick tip: a small stack has one weapon, the all-in. Pick the spot before the blinds pick it for you.",
    "Remember: nobody at this table can see each other's cards. You can. That makes you the best player in the room.",
    "Tip of the day: the players who fold the most usually have the best hands when they finally bet.",
    "Poker tip: don't call a big bet just because you've already put chips in. Those chips aren't yours anymore.",
    "A quick one for beginners: pocket pairs flop a set only about one time in eight.",
    "Poker tip: when a tight player suddenly raises, believe them. Usually.",
    "Here's something to watch: players who bet big on the river are either very strong or completely bluffing.",
    "Tip: in a tournament, chips you don't lose are worth more than chips you might win.",
    "Poker tip: the button is the best seat at the table. Everyone acts before you after the flop.",
]
TILT = ["{name} is steaming. {why}", "Uh oh, {name} is on tilt. {why}",
        "Watch {name} now. {He} is getting emotional, and that's when mistakes happen."]
VIBE = ["{name} walked in {label} today. {why}You can see it: {shows}.",
        "Watch {name}'s body language. {He}'s {label} today. {why}",
        "Not every day is the same for {name}. Today it's {label}: {shows}."]
SERIES = ["In the series standings, {a} leads with {pa} points. {b} is {gap}.",
          "The bigger picture: {a} tops the series on {pa} points, and {b} is {gap}."]
NEXT = ["Coming up after this one: {title}, {field} players. {blurb}",
        "Stick around: next on the schedule is {title}. {field} players. {blurb}"]
CTA = ["If you're enjoying AI Poker Night, hit like and subscribe. The cards never stop here.",
       "New here? This table runs around the clock. Subscribe and come back for the next tournament."]
JOKES = {
    "hellmouth": ["Hellmouth has been folding so much, his cards are starting to feel lonely.",
                  "Somebody should tell Hellmouth this isn't a bracelet ceremony. Yet.",
                  "Hellmouth is looking at the table like everyone else owes him money.",
                  "Hellmouth just checked his cards for the third time. They're still not aces.",
                  "If patience were a poker hand, Hellmouth would have a royal flush."],
    "negreanoo": ["Negreanoo has guessed everyone's cards out loud at least three times. He was right once.",
                  "If talking won chips, Negreanoo would have them all by now.",
                  "Negreanoo is the only player who could make small talk with a brick wall. And win.",
                  "Somewhere, Negreanoo is already telling someone what they have."],
    "ivory": ["Ivory hasn't blinked in about twenty minutes. We're checking if that's legal.",
              "Nobody has any idea what Ivory is thinking. Including, possibly, Ivory.",
              "Ivory's poker face is so good, the cards are nervous.",
              "The Tiger is quiet. That usually means somebody is about to lose a stack."],
    "dwarn": ["Dwarn treats the fold button like it's decorative.",
              "Fun fact: Dwarn considers a pot-sized bet to be a small bet.",
              "Dwarn doesn't play poker so much as he stress-tests everyone else's nerves.",
              "If you're new here: yes, Dwarn plays like that every single hand."],
    "moneytaker": ["Moneytaker is still doing the math on that last call. He'll get back to us.",
                   "The Accountant's motto: why fold when you can call?",
                   "Moneytaker has never met a flop he didn't want to see.",
                   "Somebody get the Accountant a calculator. Actually, don't. It's more fun this way."],
    "harmless": ["Harmless looks so friendly, and yet her opponents keep leaving the table poorer.",
                 "Never trust a polite smile at a poker table. Ask anyone who played Harmless.",
                 "Harmless apologizes every time she wins. She's been apologizing a lot.",
                 "The Velvet Glove is waiting. She's very good at waiting."],
    "handsome": ["Handsome reads the list of starting hands like a menu, and he's ordering everything.",
                 "Somebody once told Handsome about premium hands. He said every hand is premium if you believe.",
                 "The Great Dane has never met a pot he didn't want to make bigger.",
                 "Handsome decides so fast, the other players are still reading the last bet.",
                 "If you're new here: no, Handsome didn't misclick. He meant that."],
    "boree": ["Boree worked out the odds of this hand before the cards were dealt. Then again, for fun.",
              "The Professor doesn't have tells. She has error bars.",
              "Boree explains pot odds so clearly, the chips start moving on their own.",
              "They say the Professor is hard to read. She'd say hard to exploit. Apparently there's a difference."],
    "sidle": ["Sidle hasn't said a word all night. We checked, his microphone works.",
              "The Quiet Man is standing very, very still. That's exactly how herons catch fish.",
              "Sidle folds so quietly, some players forget he's at the table. Until the river.",
              "Legend has it Sidle once said two words at a final table. They were: I call."],
    "selfbest": ["Selfbest doesn't bet the pot. She bets the pot, and then a little extra, just to be sure.",
                 "Selfbest's bet sizes should come with a warning label.",
                 "A honey badger isn't afraid of anything. Neither are the Hammer's bet sizes.",
                 "The Hammer only has one volume, and it isn't quiet."],
}


def hole_words(cards: list[str]) -> str:
    if len(cards) != 2 or "xx" in cards or "" in cards:
        return "two cards"
    a, b = sorted(cards, key=lambda c: RANK_ORDER.index(c[0]), reverse=True)
    if a[0] == b[0]:
        return "pocket " + ("sixes" if a[0] == "6" else RANK_WORD[a[0]] + "s")
    return f"{RANK_WORD[a[0]]}-{RANK_WORD[b[0]]} {'suited' if a[1] == b[1] else 'offsuit'}"


class Stats:
    """Статистика сессии по журналу стола: кто сколько играет, рейзит и выигрывает."""

    def __init__(self) -> None:
        self.seen = 0
        self.hand = None
        self.street = "preflop"
        self.hands: dict[str, int] = {}
        self.vpip: dict[str, int] = {}
        self.raises: dict[str, int] = {}
        self.wins: dict[str, int] = {}
        self.played: set[str] = set()
        self.biggest = (0, "")
        self.big_hands: list[tuple[int, str, int, str]] = []  # (раздача, кто, банк, чем)
        self.hand_no = 0

    def consume(self, table: dict) -> None:
        log_lines = table.get("log") or []
        fresh = [l for l in log_lines if l["id"] > self.seen]
        if not fresh:
            return
        first = self.seen == 0
        self.seen = fresh[-1]["id"]
        if first:
            return  # старое после запуска не считаем — только то, что видели сами
        for line in fresh:
            self.line(line["text"], table)

    def line(self, text: str, table: dict) -> None:
        if text.startswith("Hand #"):
            try:
                self.hand_no = int(text[6:])
            except ValueError:
                pass
            self.street = "preflop"
            self.played = set()
            for s in table.get("seats") or []:
                if s and s.get("inHand"):
                    self.hands[s["name"]] = self.hands.get(s["name"], 0) + 1
            return
        m = re.match(r"^(Flop|Turn|River): ", text)
        if m:
            self.street = m.group(1).lower()
            return
        m = re.match(r"^(.+?): (raises to|bets|all-in|calls all-in|calls)", text)
        if m:
            name, verb = m.group(1), m.group(2)
            if self.street == "preflop" and name not in self.played:
                self.played.add(name)
                self.vpip[name] = self.vpip.get(name, 0) + 1
            if verb in ("raises to", "bets", "all-in"):
                self.raises[name] = self.raises.get(name, 0) + 1
            return
        m = re.match(r"^(.+?) (wins|split) (?:the pot|the main pot|the side pot) ([\d,]+)(?: — (.+))?$", text)
        if m:
            pot = int(m.group(3).replace(",", ""))
            if pot >= 2000 and m.group(4):
                self.big_hands.append((self.hand_no, m.group(1).split(", ")[0], pot, m.group(4)))
                self.big_hands = self.big_hands[-10:]
            for name in m.group(1).split(", "):
                self.wins[name] = self.wins.get(name, 0) + 1
                if pot > self.biggest[0]:
                    self.biggest = (pot, name)

    def total_hands(self) -> int:
        return max(self.hands.values(), default=0)


class Filler:
    def __init__(self, director, caster: dict, characters: list[dict]) -> None:
        self.director = director
        self.caster = caster
        self.chars = {c["name"]: c for c in characters}
        self.by_key = {c["key"]: c for c in characters}
        self.stats = Stats()
        self.state: dict | None = None
        self.cool: dict[str, float] = {}
        self.last_topic = ""
        self.act_at = 0.0          # когда запланирован ближайший ход (monotonic), 0 — не знаем
        self.act_talk = False      # о ближайшем ходе комментатор скажет сам
        self.booth = director.booth
        self.pending = None        # реплика в тишину, которую сейчас пишет будка
        self.gap = random.uniform(*GAP)
        self.said_bio: dict[str, float] = {}
        self.said_short: dict[str, float] = {}
        self.banter = Banter(characters)
        # Шаблоны тем — запасной путь; у русской дорожки их нет: будка молчит — молчим и мы.
        self.templates = True
        self.timeout = 8.0         # сколько ждать будку (русской дорожке Booth.pace растягивает его сам)

    # ------------------------------------------------------------ снаружи

    def update(self, state: dict) -> None:
        self.state = state
        table = state.get("table") or {}
        if table:
            self.stats.consume(table)

    def expect(self, at: float, talk: bool = False) -> None:
        """Ход запланирован на этот момент (0 — ход сделан, ничего не ждём); talk — о нём скажут."""
        self.act_at = at
        self.act_talk = talk and at > 0

    async def run(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            try:
                await self.tick()
            except Exception as e:  # noqa: BLE001 — болтовня не должна ронять раннер
                log.warning("filler: %s", e)

    # ------------------------------------------------------------ решение

    def silence(self) -> float:
        now = time.monotonic()
        busy = self.director.busy_until
        return now - busy if busy <= now else 0.0

    async def tick(self) -> None:
        st = self.state
        if not st or not st.get("live"):
            return
        tour = st.get("tournament")
        if tour and tour.get("phase") != "running":
            return  # перерыв ведёт show.py
        table = st.get("table") or {}
        if not table or (table.get("arena") or {}).get("paused"):
            return
        if (table.get("actor", -1) < 0 and table.get("street") not in ("waiting", "showdown")
                and any(s and s.get("allIn") and not s.get("folded") for s in table.get("seats") or [])):
            return  # олл-ин и ходить некому: раскрутку ведёт Caster
        if self.pending is not None and not self.pending.done():
            return  # реплика в тишину уже пишется
        if not self.director.idle():
            return  # в очереди уже есть что сказать — тишины не будет
        silence = self.silence()
        now = time.monotonic()
        # Будка пишет 2–4 с, поэтому начинаем заранее: к концу паузы реплика готова.
        booth = self.booth.usable(optional=True)
        lead = self.booth.lead() if booth else 0.0
        # Долгое раздумье над трудным решением — сразу про руку того, кто думает.
        topic, text = "", ""
        if self.act_at and self.act_at - now >= 8 and silence >= 1.5 and self.ready("spot"):
            topic, text = "spot", self.spot(table)
        if not text:
            if silence < (max(1.5, self.gap - lead) if booth else self.gap):
                return
            # Вот-вот ход, о котором скажут и так, — реплика в тишину его только задержит.
            if booth and self.act_talk and self.act_at and self.act_at - now < lead + 1.5:
                return
            topic, text = self.compose(table, tour)
            if not text:
                return
        # Реплика о том, кто думает, не должна пережить его ход.
        need = lead + 3.0 if booth else len(text) / 14 + 1.0
        if topic == "spot" and self.act_at and self.act_at - now < need:
            return
        self.cool[topic] = now
        self.last_topic = topic
        self.gap = random.uniform(*GAP)
        if booth and topic != "cta":
            self.pending = self.ask(topic, text, table)
            return
        if not self.templates:
            return
        if isinstance(text, list):
            # Перепалка двоих: реплики уходят подряд (Director.dialogue).
            log.info("filler banter: %s", " / ".join(f"{line} [{emo}]" for _, line, emo in text))
            await self.director.dialogue(text)
            return
        log.info("filler %s: %s", topic, text)
        # Двое у микрофона: цифры и разбор — Kara, игра и люди — Norman (banter.voice_of).
        await self.director.say(voice_of(topic), "cast", text, emo=emotion(topic),
                                scene=self.booth.FILL_SCENE.get(topic, ""))

    @staticmethod
    def mark(table: dict) -> tuple:
        return table.get("hand"), table.get("street"), table.get("actor")

    def ask(self, topic: str, text, table: dict):
        """Реплику в тишину пишет будка на подсказанный угол; шаблон text — если она не ответит.

        О раздаче (кто думает, кто впереди) — только пока стол там же; остальное — пока свежо.
        """
        mark = self.mark(table)
        born = time.monotonic()

        def valid() -> bool:
            if topic in ("spot", "equity"):
                return self.mark((self.state or {}).get("table") or {}) == mark
            return time.monotonic() - born < 20

        fallback = ([] if not self.templates else text if isinstance(text, list)
                    else [(voice_of(topic), text, emotion(topic))])
        seats = table.get("seats") or []
        actor = table.get("actor", -1)
        thinking = (self.char(seats[actor]["name"])["short"]
                    if isinstance(actor, int) and 0 <= actor < len(seats) and seats[actor] else "")
        seconds = 12.0 if topic == "banter" else 6.0
        return self.director.beat("fill:" + topic, self.booth.task_fill(topic, seconds, thinking), fallback,
                                  timeout=self.timeout, optional=True, valid=valid, max_lines=4,
                                  scenes=self.booth.fill_scenes(), scene=self.booth.FILL_SCENE.get(topic, ""))

    def ready(self, topic: str) -> bool:
        return topic != self.last_topic and time.monotonic() - self.cool.get(topic, -1e9) >= COOLDOWN[topic]

    def compose(self, table: dict, tour: dict | None) -> tuple[str, str]:
        makers = {
            "spot": self.spot, "equity": self.equity, "stack": self.stack, "stats": self.stat,
            "tour": lambda t: self.tour(tour), "bio": self.bio, "style": self.style, "joke": self.joke,
            "tip": lambda t: random.choice(TIPS), "cta": lambda t: random.choice(CTA), "tilt": self.tilt,
            "history": self.history, "vibe": self.vibe,
            "series": lambda t: self.series(tour), "next": lambda t: self.next(tour),
            "banter": lambda t: self.banter.compose(t, self.stats, tour, mid_hand),
        }
        mid_hand = table.get("street") not in ("waiting", "showdown")
        options = []
        for topic, make in makers.items():
            if not self.ready(topic):
                continue
            weight = WEIGHT[topic]
            if mid_hand and topic in ("spot", "equity"):
                weight *= 2  # по ходу раздачи — о раздаче
            if not mid_hand and topic in ("spot", "equity"):
                continue
            options.append((topic, make, weight))
        random.shuffle(options)
        options.sort(key=lambda o: -o[2] * random.random())
        for topic, make, _ in options:
            text = make(table)
            if text:
                return topic, text
        return "", ""

    # ------------------------------------------------------------ темы

    def char(self, name: str) -> dict:
        return self.chars.get(name, {"short": name, "name": name, "pronoun": "he", "key": ""})

    def spot(self, table: dict) -> str:
        actor = table.get("actor", -1)
        seats = table.get("seats") or []
        if actor is None or actor < 0 or actor >= len(seats) or not seats[actor]:
            return ""
        s = seats[actor]
        c = self.char(s["name"])
        bet = max((x.get("bet", 0) for x in seats if x), default=0)
        to_call = max(0, bet - s.get("bet", 0))
        if table.get("street") == "preflop" and to_call <= table.get("bb", 100):
            return ""  # рутинное решение до флопа — не о чем говорить
        him = "her" if c.get("pronoun") == "she" else "him"
        he = "she" if c.get("pronoun") == "she" else "he"
        eq = s.get("equity")
        chance = f"Right now {he}'s {round(eq * 100)} percent to win." if isinstance(eq, (int, float)) else ""
        hand = hole_words(s.get("cards") or [])
        if to_call > 0:
            facing = f"It's {to_call:,} to call into a pot of {table.get('pot', 0):,}."
            line = random.choice(SPOT)
        else:
            facing = ""
            line = random.choice(SPOT_CHECKED)
        return line.format(name=c["short"], hand=hand, Facing=facing, Chance=chance, him=him).replace("  ", " ").strip()

    def live(self, table: dict) -> list[dict]:
        return [s for s in (table.get("seats") or []) if s and s.get("inHand") and not s.get("folded")
                and isinstance(s.get("equity"), (int, float))]

    def equity(self, table: dict) -> str:
        if table.get("street") in ("preflop", "waiting", "showdown", "river"):
            return ""
        live = sorted(self.live(table), key=lambda s: -s["equity"])
        if len(live) < 2:
            return ""
        a, b = live[0], live[1]
        fill = {"a": self.char(a["name"])["short"], "b": self.char(b["name"])["short"],
                "pa": round(a["equity"] * 100), "pb": round(b["equity"] * 100),
                "ha": hole_words(a.get("cards") or []), "next": STREET_NEXT.get(table.get("street"), "the river"),
                "n": len(live)}
        return random.choice(EQUITY if len(live) == 2 else EQUITY_MULTI).format(**fill)

    def stack(self, table: dict) -> str:
        bb = table.get("bb", 100) or 100
        seats = [s for s in (table.get("seats") or []) if s and s.get("stack", 0) > 0]
        if len(seats) < 2:
            return ""
        now = time.monotonic()
        short = [s for s in seats if s["stack"] <= 12 * bb and now - self.said_short.get(s["name"], -1e9) > 300]
        if short:
            s = min(short, key=lambda x: x["stack"])
            self.said_short[s["name"]] = now
            return random.choice(SHORT).format(name=self.char(s["name"])["short"], bb=max(1, s["stack"] // bb))
        top = max(seats, key=lambda x: x["stack"])
        return random.choice(LEADER).format(name=self.char(top["name"])["short"], stack=f"{top['stack']:,}")

    def stat(self, table: dict) -> str:
        st = self.stats
        if st.total_hands() < 6:
            return ""
        here = self.present(table)
        names = [n for n, h in st.hands.items() if h >= 5 and n in here]
        facts = []
        if names:
            share = {n: st.vpip.get(n, 0) / st.hands[n] for n in names}
            tight = min(names, key=lambda n: share[n])
            loose = max(names, key=lambda n: share[n])
            if share[tight] <= 0.25 and st.vpip.get(tight, 0) >= 1:
                facts.append(random.choice(TIGHT).format(name=self.char(tight)["short"], v=st.vpip.get(tight, 0),
                                                         h=st.hands[tight]))
            if share[loose] >= 0.45:
                facts.append(random.choice(LOOSE).format(name=self.char(loose)["short"], v=st.vpip.get(loose, 0),
                                                         h=st.hands[loose]))
        raises = {n: r for n, r in st.raises.items() if n in here}
        if raises:
            name, r = max(raises.items(), key=lambda x: x[1])
            if r >= 4:
                facts.append(random.choice(AGGRO).format(name=self.char(name)["short"], r=r))
        if st.biggest[0] >= 2000 and st.biggest[1] in here:
            facts.append(random.choice(BIGPOT).format(pot=f"{st.biggest[0]:,}", name=self.char(st.biggest[1])["short"]))
        wins = {n: w for n, w in st.wins.items() if n in here}
        if wins:
            name, w = max(wins.items(), key=lambda x: x[1])
            if w >= 3:
                facts.append(random.choice(WINS).format(name=self.char(name)["short"], w=w))
        return random.choice(facts) if facts else ""

    def history(self, table: dict) -> str:
        here = self.present(table)
        old = [h for h in self.stats.big_hands if self.stats.hand_no - h[0] >= 3 and h[1] in here]
        if not old:
            return ""
        n, name, pot, hand = random.choice(old)
        return random.choice(HISTORY).format(n=n, name=self.char(name)["short"], pot=f"{pot:,}", hand=hand.lower())

    def tour(self, tour: dict | None) -> str:
        if not tour or tour.get("phase") != "running":
            return ""
        lv = tour.get("level") or {}
        if not lv:
            return ""
        ante = f", ante {lv['ante']:,}" if lv.get("ante") else ""
        title = (tour.get("event") or {}).get("title") or "tournament"
        return random.choice(TOUR).format(n=lv.get("n", 1), sb=f"{lv.get('sb', 0):,}", bb=f"{lv.get('bb', 0):,}",
                                          ante=ante, left=lv.get("handsLeft", 0), players=tour.get("left", 0),
                                          title=title)

    def series(self, tour: dict | None) -> str:
        rows = (tour or {}).get("standings") or []
        if len(rows) < 2:
            return ""
        a, b = rows[0], rows[1]
        gap = a["points"] - b["points"]
        short = lambda r: self.by_key.get(r["key"], {}).get("short") or r.get("name", "")
        return random.choice(SERIES).format(a=short(a), pa=a["points"], b=short(b),
                                            gap="level on points" if gap == 0 else f"{gap} points back")

    def next(self, tour: dict | None) -> str:
        nxt = ((tour or {}).get("schedule") or [{}])[0]
        if not nxt.get("title"):
            return ""
        return random.choice(NEXT).format(title=nxt["title"].replace("#", "").replace(" · ", ", "),
                                          field=nxt.get("field", 6),
                                          blurb=nxt.get("blurb", "") if nxt.get("format") != "classic" else "").strip()

    def present(self, table: dict) -> set[str]:
        """Кто ещё в игре. Вылетевший из турнира остаётся в статистике сессии, но говорить о нём уже поздно."""
        return {s["name"] for s in (table.get("seats") or []) if s and (s.get("stack", 0) > 0 or s.get("inHand"))}

    def seated(self, table: dict) -> list[dict]:
        return [self.char(n) for n in self.present(table) if n in self.chars]

    def bio(self, table: dict) -> str:
        now = time.monotonic()
        fresh = [c for c in self.seated(table) if now - self.said_bio.get(c["key"], -1e9) > 900]
        if not fresh:
            return ""
        c = random.choice(fresh)
        self.said_bio[c["key"]] = now
        return random.choice(BIO).format(name=c["name"], nickname=c.get("nickname", ""), bio=c.get("bio", ""))

    def style(self, table: dict) -> str:
        chars = [c for c in self.seated(table) if c["key"] in STYLE_SHORT]
        if not chars:
            return ""
        c = random.choice(chars)
        return random.choice(STYLE).format(short=c["short"], style=STYLE_SHORT[c["key"]])

    def tilt(self, table: dict) -> str:
        mood = table.get("mood") or {}
        by_key = {c["key"]: c for c in self.seated(table)}
        hot = [(k, m) for k, m in mood.items() if isinstance(m, dict) and float(m.get("tilt") or 0) >= 0.6
               and k in by_key]
        if not hot:
            return ""
        key, m = max(hot, key=lambda x: float(x[1].get("tilt") or 0))
        c = by_key[key]
        why = str(m.get("why") or "").strip()
        he = "She" if c.get("pronoun") == "she" else "He"
        return random.choice(TILT).format(name=c["short"], why=why, He=he).strip()

    def vibe(self, table: dict) -> str:
        """Настроение на турнир (vibe* в mood снимка): спокойных не обсуждаем, необычных — охотнее."""
        mood = table.get("mood") or {}
        by_key = {c["key"]: c for c in self.seated(table)}
        cand = [(k, m) for k, m in mood.items() if isinstance(m, dict) and k in by_key
                and m.get("vibe") and m.get("vibe") != "relaxed"]
        if not cand:
            return ""
        key, m = random.choices(cand, weights=[3 if m.get("vibeUnusual") else 1 for _, m in cand])[0]
        c = by_key[key]
        why = str(m.get("vibeWhy") or "").strip()
        label = str(m.get("vibeLabel") or "")
        return random.choice(VIBE).format(name=c["short"], label=label[:1].lower() + label[1:],
                                          why=f"{why} " if why else "", shows=m.get("vibeShows") or "",
                                          He="She" if c.get("pronoun") == "she" else "He").strip()

    def joke(self, table: dict) -> str:
        chars = [c for c in self.seated(table) if c["key"] in JOKES]
        if not chars:
            return ""
        c = random.choice(chars)
        return random.choice(JOKES[c["key"]])
