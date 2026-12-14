"""Комментатор объясняет решения игроков — со стороны, как в телепокере.

Игроки в эфире молчат: ни мыслей, ни реплик. Что задумал персонаж, зритель
узнаёт от Norman Chatt: «Moneytaker had nothing left to lose, so he shoved».
Комментатор видит все карты (снимок зрителя), поэтому может сказать, что у
игрока на руках, блефует ли он и почему так сходил — по намерению хода
(intent) и характеру персонажа.

Здесь же темп: сколько персонаж «думает» перед ходом. Трудное решение
(ставка против него, большой банк, олл-ин) — дольше, рутинный фолд — быстро;
у каждого свой множитель (tempo в characters.py).
"""

from __future__ import annotations

import random

# Намерение хода → как комментатор его объясняет. {name} — короткое имя,
# {hand} — что у игрока, {villain} — главный соперник, {amount} — сумма,
# {he}/{him}/{his} — местоимения персонажа, {why} — черта характера к случаю.
EXPLAIN = {
    "fold": ["{name} lets {hand} go. {Why}.",
             "{name} folds {hand}. Not worth the trouble.",
             "{hand} goes into the muck. {name} is out.",
             "{name} throws away {hand}. {Why}.",
             "No interest from {name}. {hand} is gone."],
    "fold_big": ["{name} gives up {hand}. Facing {amount}, that's too rich for {him}.",
                 "{villain} priced {him} out. {name} folds {hand}.",
                 "{name} thinks it over and lets {hand} go. {Why}.",
             "{name} won't pay {amount} with {hand}. Smart, or scared?",
             "{villain} wins that battle. {name} folds {hand}."],
    "check": ["{name} checks {hand}. Nothing worth betting yet.",
              "A quiet check from {name} with {hand}.",
             "{name} taps the table with {hand}. A free card, please."],
    "trap": ["{name} is sitting on {hand} and just {verb}. {Why}.",
             "Look at that: {name} has {hand} and plays it slow. A trap for {villain}.",
             "{name} {verb} with {hand}. {He} wants {villain} to keep betting.",
             "Sneaky! {name} holds {hand} and {verb}. {Why}.",
             "{name} is slow-playing {hand}. Somebody's about to walk into it."],
    "call": ["{name} calls with {hand}. {Why}.",
             "{name} isn't going anywhere with {hand}. {He} calls.",
             "{name} calls with {hand}. {He} doesn't believe {villain}.",
             "{name} sticks around with {hand}. {Why}.",
             "{name} pays to see what happens next, holding {hand}."],
    "call_cheap": ["{name} calls. Only {amount} to see more with {hand}, the price is too good.",
                   "It's cheap, so {name} comes along with {hand}.",
             "A cheap call from {name} with {hand}. Why not?"],
    "draw": ["{name} is chasing {hand}. The price is right, so {he} calls.",
             "{name} calls with {hand}. One good card and this pot is {his}.",
             "{name} is drawing with {hand}. {He} needs help, and {he}'s paying for it."],
    "value": ["{name} bets {amount} with {hand}. That's pure value, {he} wants a call.",
              "{name} has {hand} and makes {villain} pay: {amount}.",
              "{hand} for {name}, and {he} builds the pot. {Why}.",
             "{name} wants to get paid with {hand}: {amount}.",
             "Value bet from {name}. {Why}, and {he} has {hand}."],
    "open": ["{name} raises to {amount} with {hand}. {Why}.",
             "{name} opens with {hand}.",
             "A raise from {name}, holding {hand}.",
             "{name} steps in with a raise to {amount}. The cards: {hand}.",
             "{name} takes the lead with {hand}."],
    "semibluff": ["{name} bets {amount} on a draw, {hand}. {He} can win it now or hit later.",
                  "Semi-bluff from {name}: just {hand} for now, but plenty of outs.",
             "{name} fires {amount} with {hand}. Not there yet, but plenty of ways to get there."],
    "bluff": ["{name} fires {amount} with nothing but {hand}. Pure bluff! {Why}.",
              "Here's a bluff: {name} has only {hand}, but {he} is representing a monster.",
              "{name} bets with {hand}. That's air, folks. {Why}.",
             "Nothing at all for {name}, just {hand}, and {he} bets {amount} anyway. {Why}.",
             "{name} is bluffing with {hand}. Will {villain} believe it?"],
    "allin_short": ["{name} had almost nothing left to lose, so {he} shoved all in with {hand}.",
                    "Short stack, no fear: {name} goes all in with {hand}. Nothing to lose here.",
             "{name} is out of options, so it's all in with {hand}. Now or never."],
    "allin_value": ["{name} shoves all in with {hand}. {He} has it, and {he} wants everything.",
                    "All in from {name}, and it's no bluff: {hand}.",
             "{name} goes all in with {hand}. That's a monster, and {he} knows it."],
    "allin_bluff": ["{name} moves all in with just {hand}! That's a massive bluff. {Why}.",
                    "All in with {hand}? {name} is trying to steal the whole thing!",
             "This is a huge bluff: {name} shoves with {hand}! {Why}."],
}

# Черта характера к случаю: как комментатор объясняет, почему именно он так сходил.
TRAITS = {
    "hellmouth": {
        "fold": ["The Brat only plays premium hands", "Hellmouth would rather wait all night for aces"],
        "aggr": ["He's convinced he's the best player in the world", "Anything less than a monster bores him"],
        "call": ["He thinks he can read anyone like a book", "Hellmouth hates being bluffed"],
        "trap": ["He wants everyone to think he's weak", "Classic Hellmouth, patient and smug"],
    },
    "negreanoo": {
        "fold": ["He's sure he knows exactly what they have", "Kid Poker doesn't like big pots without a big hand"],
        "aggr": ["Small ball is his whole philosophy", "He likes to stay in control of the pot"],
        "call": ["He's already guessed the other guy's exact cards", "He loves seeing cheap cards in position"],
        "trap": ["Small pot, big hand, that's his style", "He's reading this table like a book"],
    },
    "ivory": {
        "fold": ["The Tiger never pays for a losing hand", "No ego, no hero call"],
        "aggr": ["The Tiger smells weakness", "Pressure is his favorite weapon"],
        "call": ["He'll take it away on a later street", "He never lets anyone push him around"],
        "trap": ["Silent and deadly, as always", "He's waiting for his moment"],
    },
    "dwarn": {
        "fold": ["Even Dwarn has limits", "Somebody check his pulse, Dwarn actually folded"],
        "aggr": ["Folding just isn't in his vocabulary", "Variance is his best friend",
                 "He plays every pot like it's the last one on Earth"],
        "call": ["He'll probably raise the next street anyway", "Dwarn wants to see fireworks"],
        "trap": ["He wants to let them bluff into him", "The fireworks come later"],
    },
    "moneytaker": {
        "fold": ["Even the Accountant can't make those numbers work", "His wife told him to be careful today"],
        "aggr": ["He finally found a hand he likes", "The Accountant is feeling lucky"],
        "call": ["He never met a pair he could fold", "He calls first and does the math later",
                 "The Accountant always wants to see one more card"],
        "trap": ["He's trying very hard to act normal", "Nobody expects the Accountant to trap"],
    },
    "harmless": {
        "fold": ["Patience is her superpower", "She'll wait for a better spot, she always does"],
        "aggr": ["She only bets when the story makes sense", "Polite, and absolutely merciless"],
        "call": ["She doesn't quite believe the story", "She wants to see where this goes"],
        "trap": ["She's setting a trap, as usual", "The Velvet Glove at work"],
    },
    "handsome": {
        "fold": ["Even the Great Dane lets one go now and then", "Don't worry, he'll be back next hand"],
        "aggr": ["He plays any two cards, and he plays them hard", "Fear just isn't part of his game",
                 "The Great Dane never met a bluff he didn't like"],
        "call": ["He calls now and figures it out later", "He's never been scared of a pot"],
        "trap": ["He's letting them lead, for now", "Even a maniac slows down when it suits him"],
    },
    "boree": {
        "fold": ["The math says fold, and she listens to the math", "The Professor never pays for a losing hand"],
        "aggr": ["Her bluffs and her value bets are perfectly balanced", "The numbers are on her side"],
        "call": ["The pot odds say call, so she calls", "She's already done the math on this one"],
        "trap": ["She keeps some strong hands in her checking range", "The Professor wants them to bet into her"],
    },
    "sidle": {
        "fold": ["The Quiet Man can wait all night", "Patience has always been his whole game"],
        "aggr": ["Nobody expects the Quiet Man to bet without a hand", "He's been waiting a long time for this one"],
        "call": ["He doesn't say much, and he doesn't scare either", "He wants one more card, quietly"],
        "trap": ["Nobody hears the Quiet Man coming", "He's letting them do all the talking"],
    },
    "selfbest": {
        "fold": ["Even the Hammer picks her spots", "She'll hit harder next time"],
        "aggr": ["The Hammer loves a big overbet", "Pressure is her whole game plan",
                 "She wants them to decide for their whole stack"],
        "call": ["She isn't about to be pushed around", "She'll take it away on a later street"],
        "trap": ["She's letting them swing first", "The Hammer can wait when she has to"],
    },
}

GROUP = {"fold": "fold", "fold_big": "fold", "check": "trap", "trap": "trap", "call": "call", "call_cheap": "call",
         "draw": "call", "value": "aggr", "open": "aggr", "semibluff": "aggr", "bluff": "aggr",
         "allin_short": "aggr", "allin_value": "aggr", "allin_bluff": "aggr"}

PRONOUNS = {"he": {"he": "he", "him": "him", "his": "his"}, "she": {"he": "she", "him": "her", "his": "her"}}

# Когда комментатор слишком разговорчив — не надо объяснять каждый рутинный фолд.
CHANCE = {"fold": 0.15, "fold_big": 0.8, "check": 0.25, "trap": 0.95, "call": 0.7, "call_cheap": 0.45,
          "draw": 0.8, "value": 0.9, "open": 0.55, "semibluff": 0.9, "bluff": 0.95,
          "allin_short": 1.0, "allin_value": 1.0, "allin_bluff": 1.0}

_last: dict[tuple[str, str], str] = {}


def _pick(pool: list[str], key: tuple[str, str]) -> str:
    fresh = [p for p in pool if p != _last.get(key)] or pool
    choice = random.choice(fresh)
    _last[key] = choice
    return choice


def noun(hand: str) -> str:
    """Рука для фразы: «a pair of nines», «an ace-high flush»; «king high», «pocket kings» — как есть."""
    h = hand.strip()
    if h.startswith(("pair of", "full house", "royal flush", "straight", "flush")) or h.endswith(("straight", "flush")):
        return ("an " if h[0] in "aeiou" else "a ") + h
    return h


def topic(ctx: dict) -> str:
    """Уточнить намерение хода под то, что увидит зритель."""
    intent, bb = ctx["intent"], ctx.get("bb", 100)
    if intent == "allin":
        if ctx.get("stack_before", 0) <= 15 * bb:
            return "allin_short"
        return "allin_value" if ctx.get("strong") else "allin_bluff"
    if intent == "fold" and ctx.get("to_call", 0) >= 4 * bb:
        return "fold_big"
    if intent == "call" and ctx.get("to_call", 0) <= 0.2 * max(ctx.get("pot", 0), 1):
        return "call_cheap"
    return intent


def worth(ctx: dict) -> tuple[str, bool] | None:
    """Стоит ли вообще говорить о ходе (рутинный фолд — нет) и обязательно ли (олл-ин — да).

    Решаем до хода: тогда будка (booth.py) успевает написать объяснение, пока персонаж думает.
    """
    t = topic(ctx)
    if random.random() > CHANCE.get(t, 0.5):
        return None
    return t, t.startswith("allin")


def explain(char: dict, ctx: dict, force: bool = False) -> tuple[str, bool, str] | None:
    """Фраза комментатора о ходе персонажа, обязательна ли она (олл-ин — всегда)
    и тема хода — по ней banter.emotion подберёт лицо и темп.

    ctx: intent, action, hand, villain, amount, to_call, pot, stack_before, strong, bb, street.
    """
    t = topic(ctx)
    if not force and random.random() > CHANCE.get(t, 0.5):
        return None
    line = _pick(EXPLAIN[t], (char["key"], t))
    traits = TRAITS.get(char["key"], {}).get(GROUP.get(t, "call"), [""])
    why = _pick(traits, (char["key"], "why:" + GROUP.get(t, "call"))) if traits else ""
    pron = PRONOUNS[char.get("pronoun", "he")]
    fill = {
        "name": char["short"], "hand": noun(ctx.get("hand", "these cards")), "villain": ctx.get("villain", "the table"),
        "amount": f"{int(ctx.get('amount', 0)):,}", "why": why, "Why": why[:1].upper() + why[1:],
        "verb": "calls" if ctx.get("action") == "call" else "checks",
        **pron, **{k.capitalize(): v.capitalize() for k, v in pron.items()},
    }
    try:
        text = line.format(**fill)
    except (KeyError, IndexError):
        text = line
    text = text.replace(" .", ".").replace("..", ".").replace("just just ", "just ").replace("only just ", "only ").strip()
    return text[:1].upper() + text[1:], t.startswith("allin"), t


def think_time(char: dict, ctx: dict) -> float:
    """Сколько секунд персонаж «думает»: трудное решение дольше, рутина быстрее."""
    bb = ctx.get("bb", 100)
    to_call, pot = ctx.get("to_call", 0), max(ctx.get("pot", 0), 1)
    seconds = 4.0
    if ctx.get("street") != "preflop":
        seconds += 2.0
    if to_call > 0:
        seconds += 2.5
    if to_call >= pot * 0.5 or to_call >= 10 * bb:
        seconds += 4.0
    if pot >= 20 * bb:
        seconds += 2.5
    if ctx.get("action") == "allin" or ctx.get("facing_allin"):
        seconds += 4.0
    if ctx.get("street") == "preflop" and ctx.get("action") == "fold" and to_call < 10 * bb:
        seconds = 3.0  # рутинный фолд до флопа — не тянуть
    seconds *= char.get("tempo", 1.0)
    seconds += random.uniform(-1.0, 1.5)
    return max(2.0, min(seconds, 18.0))
