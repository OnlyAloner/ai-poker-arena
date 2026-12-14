"""Двое у микрофона: Norman Chatt и Kara Spott переговариваются в эфире.

Norman ведёт игру: ходы, олл-ины, улицы, вылеты. Kara — аналитик: шансы,
статистика, стиль игроков, тильт; сухая и подкалывает его. Иногда они
перебрасываются парой фраз — перепалка на 2–4 реплики о том, что видно на
столе (кто играет всё подряд, кто лидер, кто завёлся, кто кого переиграет), или
просто друг о друге. Перепалку вбрасывает filler.py в тишину (тема banter), в
перерыв — show.py. После большого момента второй голос иногда откликается
(react) — одной фразой или коротким обменом.

У каждой реплики своя эмоция: с ней на /tv говорит лицо моржа или снежного барса
(tv-faces.js: радость с подскоком, испуг с дрожью, слёзы, пот), а голос играет
её интонацией (EMO_TAG; у запасного Kokoro — только темп). Остальное делают слова:
междометия, восклицания, перебивки. Эмоция одиночных реплик — по теме
(TOPIC_EMO).

Здесь только тексты и выбор: compose() → [(кто, текст, эмоция), …]. Голос и
очередь — Director.dialogue в agents.py: реплики уходят в эфир подряд, ход
игрока посередине не влезет. Всё без моделей и денег.

В шаблоне {x} — короткое имя, {x_he}/{x_him}/{x_his}/{x_He} — его местоимения;
шаблон берётся, только если все его поля есть (сидит ли персонаж, набралась ли
статистика). {hellmouth} и т. п. — имя персонажа, если он за столом.
"""

from __future__ import annotations

import random
import re
import string
from collections import deque

from characters import CASTER, COHOST

VOICES = {"n": CASTER, "k": COHOST}

# Кто из двоих говорит тему filler.py: Norman — игра и люди, Kara — цифры и разбор.
TOPIC_VOICE = {"spot": "k", "equity": "k", "stats": "k", "style": "k", "tilt": "k", "tip": "k", "history": "k",
               "series": "k", "stack": "n", "tour": "n", "bio": "n", "cta": "n", "vibe": "n", "next": "n"}

# ---------------------------------------------------------------- эмоции
# Эмоция — имя выражения лица из tv-faces.js и подача голоса. Основной голос —
# Chatterbox (сервис tts): эмоция становится меткой стиля в начале реплики
# (EMO_TAG), а звуки по месту ([laugh], [gasp]…) пишет будка прямо в тексте.
# Запасной Kokoro меток не понимает — у него только темп (EMO_SPEED).
EMO_SPEED = {"joy": 1.1, "shock": 1.08, "angry": 1.07, "nervous": 1.06, "happy": 1.03,
             "smug": 0.97, "think": 0.96, "bored": 0.93, "sad": 0.9}
EMO_TAG = {"joy": "[happy]", "happy": "[happy]", "shock": "[surprised]", "angry": "[angry]",
           "nervous": "[fear]", "smug": "[sarcastic]", "sad": "[sigh]"}
SOUNDS = ("laugh", "chuckle", "sigh", "gasp")  # звуки, которые будка ставит в текст
SOUND_TAG = re.compile(r"\s*\[(?:" + "|".join(SOUNDS) + r")\]\s*")


def untag(text: str) -> str:
    """Реплика без меток звуков — для субтитров и Kokoro."""
    return SOUND_TAG.sub(" ", text).strip()

# С каким лицом звучит одиночная реплика темы: ходы и улицы (agents.py, CAST и
# CAST_QUIPS), объяснение хода (commentary.py), турнир (show.py), тишина (filler.py).
TOPIC_EMO = {
    "intro": "happy", "raise3": "happy", "allin": "joy", "allin_call": "nervous", "river": "nervous",
    "suckout": "shock", "bigpot": "joy", "showdown": "happy", "raise": "smug", "win": "happy",
    "fold_big": "sad", "trap": "smug", "draw": "nervous", "value": "happy", "semibluff": "smug",
    "bluff": "shock", "allin_short": "nervous", "allin_value": "joy", "allin_bluff": "shock",
    "start": "joy", "level": "smug", "bust": "sad", "headsup": "joy", "winner": "joy", "results": "happy",
    "highlight": "happy", "countdown": "joy", "meet": "happy",
    "spot": "think", "equity": "think", "tilt": "smug", "cool": "happy", "joke": "smug", "bio": "happy",
    "tip": "happy", "cta": "happy", "vibe": "think", "series": "think", "next": "happy",
}


def emotion(topic: str) -> str:
    """Эмоция одиночной реплики на эту тему; пусто — спокойное лицо."""
    return TOPIC_EMO.get(topic, "")


def speed(who: dict, emo: str) -> float:
    """Темп голоса: свой у комментатора, поправка — по эмоции реплики."""
    return round(who.get("speed", 1.0) * EMO_SPEED.get(emo, 1.0), 3)


def voice_of(topic: str) -> dict:
    """Кто из двоих говорит реплику на эту тему; шутки — кто угодно."""
    return VOICES[TOPIC_VOICE.get(topic) or random.choice("nk")]


# ---------------------------------------------------------------- перепалки
# Каждая — список (кто, эмоция, текст): n — Norman, k — Kara. Хорошая
# перепалка — маленькая сцена: кто-то загорелся, другой остудил; кто-то
# поддел, другой обиделся понарошку.

DUETS = {
    "free": [
        [("k", "smug", "Norman, how many times have you called something the hand of the night tonight?"),
         ("n", "happy", "Just the once!"), ("k", "smug", "Four. It's been four."),
         ("n", "joy", "And every single one of them deserved it, Kara!")],
        [("k", "think", "Pop quiz, Norman! How often do pocket pairs flop a set?"),
         ("n", "happy", "Oh, I know this one. Half the time!"), ("k", "smug", "About one in eight."),
         ("n", "shock", "One in eight? That can't be right. It feels like half!")],
        [("n", "happy", "Quick one for you, Kara. Ace-king against pocket queens, all in before the flop."),
         ("k", "think", "Queens, but barely. About fifty-four percent."), ("n", "joy", "So it's a coin flip!"),
         ("k", "bored", "It's a coin flip with one slightly heavier side, Norman.")],
        [("k", "think", "Pop quiz. Flush draw on the flop, two cards to come. How often does it get there?"),
         ("n", "angry", "Every single time somebody's all in against me!"),
         ("k", "happy", "About one in three, Norman. Breathe.")],
        [("n", "sad", "I played a home game once, Kara. Lost my car."), ("k", "shock", "You've never had a car!"),
         ("n", "sad", "Not since that home game."), ("k", "joy", "Oh, Norman. I'm sorry. I'm laughing, but I'm sorry.")],
        [("k", "happy", "What's the worst beat you ever took, Norman?"),
         ("n", "angry", "Aces against seven-deuce. Seven-deuce made a full house! A full house, Kara!"),
         ("k", "joy", "Oh, that's not a bad beat. That's a documentary."), ("n", "sad", "I still dream about it.")],
        [("n", "happy", "People ask me, Kara, what's the secret to poker."), ("k", "think", "And you tell them?"),
         ("n", "joy", "Get good cards!"), ("k", "bored", "Groundbreaking stuff. Truly.")],
        [("k", "smug", "Norman, you've said what a hand five times tonight."),
         ("n", "happy", "I'm a walrus, Kara! All lungs and nowhere to put them."), ("k", "joy", "Okay, that's fair. That's fair.")],
        [("n", "happy", "You know why a snow leopard can't bluff, Kara?"),
         ("k", "nervous", "Oh no. Please don't."), ("n", "joy", "She always gets spotted!"),
         ("k", "sad", "And that's how we lose viewers, folks.")],
        [("k", "think", "These players decide in a few seconds, Norman."),
         ("n", "smug", "I decide in a few seconds too."), ("k", "smug", "Yes, but theirs are good."),
         ("n", "angry", "Hey! That's hurtful. Accurate, but hurtful.")],
        [("n", "happy", "Remember, folks, the players can't see each other's cards."),
         ("k", "joy", "You can! So if you're yelling at your screen, that's allowed. Encouraged, even!")],
        [("n", "think", "Kara, if you sat down at this table tonight, how would you do?"),
         ("k", "smug", "I'd fold for an hour, then take everybody's chips."), ("n", "happy", "So, Harmless."),
         ("k", "joy", "Harmless with better jokes!")],
        [("k", "think", "What's your poker strategy, Norman? Honestly."), ("n", "happy", "Hope."),
         ("k", "shock", "That's not a strategy!"), ("n", "joy", "It's worked twice!")],
        [("n", "smug", "Poker's a simple game, Kara. Bet when you're strong, fold when you're weak."),
         ("k", "think", "And when you don't know which one you are?"), ("n", "joy", "Then you commentate!")],
        [("k", "smug", "Norman, they play all night and never get tired."), ("n", "happy", "Neither do I!"),
         ("k", "smug", "You fell asleep during the last break."),
         ("n", "angry", "I was resting my eyes. Professionally!")],
        [("n", "joy", "Kara, I have to say it. I love this game!"), ("k", "happy", "You say that every night."),
         ("n", "joy", "And every night I mean it!"), ("k", "happy", "Honestly? Me too.")],
        [("k", "nervous", "Norman, my heart can't take many more all-ins tonight."),
         ("n", "joy", "Oh, it's going to have to!"), ("k", "nervous", "That's exactly what I was afraid of.")],
        [("n", "shock", "Kara, did you just yawn on air?"), ("k", "bored", "I was breathing dramatically."),
         ("n", "smug", "You yawned."), ("k", "angry", "Fine! I yawned! Somebody shove, please!")],
        [("k", "happy", "Name one thing better than a big pot, Norman."), ("n", "think", "A bigger pot."),
         ("k", "joy", "Correct! You're learning!")],
        [("n", "nervous", "Kara, be honest. Am I too loud?"), ("k", "smug", "Norman, the neighbors know the blinds."),
         ("n", "sad", "So that's a yes.")],
    ],
    "loose": [
        [("k", "shock", "Can we talk about {loose}? {lv} of {lh} hands played!"),
         ("n", "happy", "Some people just like to be involved, Kara."), ("k", "smug", "So does a fire alarm.")],
        [("n", "shock", "{loose} has been in {lv} of {lh} hands, Kara!"),
         ("k", "joy", "At some point that's not aggression, Norman. That's cardio!")],
        [("k", "think", "{lv} hands out of {lh} for {loose}."), ("n", "joy", "{loose_He} just loves poker!"),
         ("k", "smug", "Poker does not love {loose_him} back. Not every hand, anyway.")],
        [("n", "happy", "And {loose} is in again!"), ("k", "bored", "Of course {loose_he} is. {lv} out of {lh}."),
         ("n", "joy", "I admire the enthusiasm!"), ("k", "nervous", "I fear for the chips.")],
    ],
    "tight": [
        [("n", "shock", "Kara, has {tight} actually played a hand yet?"), ("k", "think", "{tv} out of {th}."),
         ("n", "joy", "I've seen statues with a wider range!"),
         ("k", "smug", "Laugh now. When {tight_he} finally bets, believe {tight_him}.")],
        [("k", "bored", "Only {tv} hands out of {th} for {tight}."), ("n", "think", "Waiting for aces?"),
         ("k", "smug", "Aces, kings, and a written apology from the deck.")],
        [("n", "bored", "Wake me up when {tight} plays a hand, Kara."),
         ("k", "happy", "I'll set an alarm. It's been {tv} out of {th}."), ("n", "sad", "That's a long nap.")],
    ],
    "aggro": [
        [("n", "shock", "{aggro} has raised {r} times already!"),
         ("k", "angry", "Somebody at this table has to stand up to {aggro_him}!"), ("n", "happy", "{moneytaker} would call."),
         ("k", "bored", "{moneytaker} calls everything, Norman. That's not standing up, that's lying down.")],
        [("k", "think", "{r} raises from {aggro} so far."), ("n", "think", "Is that a lot?"),
         ("k", "shock", "It's the most at the table, and {aggro_he}'s not slowing down!")],
        [("n", "joy", "Another raise from {aggro}! That's {r}!"),
         ("k", "smug", "Pressure works, Norman. Until it runs into a real hand.")],
        [("k", "nervous", "{aggro} again. That's {r} raises."), ("n", "joy", "I love it! Pure chaos!"),
         ("k", "smug", "You love it because they're not your chips.")],
    ],
    "chips": [
        [("n", "happy", "{leader} is sitting on {lstack} chips."),
         ("k", "think", "And {short} has {bb} big blinds. That's this whole table in one sentence."),
         ("n", "sad", "The rich get richer."), ("k", "joy", "Or {short} doubles up twice and we've got a tournament!")],
        [("k", "think", "If you're {short} with {bb} big blinds, what are you looking for, Norman?"),
         ("n", "nervous", "Any ace! Any pair! Any excuse!"), ("k", "happy", "Honestly? That's correct.")],
        [("n", "nervous", "{short} is down to {bb} big blinds, Kara."),
         ("k", "happy", "Short, but not dead! One double up and {short_he}'s back."),
         ("n", "sad", "And one bad call and {short_he}'s at the bar with me.")],
    ],
    "wins": [
        [("n", "joy", "{winsname} has won {w} pots tonight!"), ("k", "think", "Most at the table."),
         ("n", "think", "Skill or luck, Kara?"), ("k", "smug", "Yes.")],
        [("k", "shock", "{w} pots for {winsname}!"), ("n", "joy", "Everything's working for {winsname_him}!"),
         ("k", "nervous", "That's the scary part. {winsname_He} isn't even trying yet.")],
    ],
    "bigpot": [
        [("k", "shock", "I'm still thinking about that {bigpot} chip pot {bigname} took down."),
         ("n", "smug", "So is everybody who paid for it.")],
        [("n", "joy", "{bigpot} chips, Kara! {bigname}! I nearly fell off my ice floe!"),
         ("k", "joy", "You did fall off your ice floe. I saw it.")],
    ],
    "tilted": [
        [("n", "shock", "Kara, look at {tilted}'s face!"), ("k", "smug", "Oh, {tilted_he}'s steaming. Actual steam, Norman."),
         ("n", "nervous", "Should we be worried?"), ("k", "joy", "The other players should. We're fine!")],
        [("k", "smug", "{tilted} is not taking that last hand well."),
         ("n", "sad", "Aw. Somebody get {tilted_him} a glass of water."),
         ("k", "happy", "Somebody get {tilted_him} a glass of patience.")],
        [("n", "nervous", "Uh oh. {tilted} is tilting, Kara."),
         ("k", "think", "And a tilted player bets bigger and folds less."), ("n", "joy", "So wait for a real hand!"),
         ("k", "happy", "Exactly. And then let {tilted_him} pay you.")],
    ],
    "matchup": [
        [("n", "happy", "Kara, {a} and {b} in a big pot. Who are you taking?"), ("k", "smug", "{b}. {b_why}"),
         ("n", "joy", "I'll take {a}! {a_why}"), ("k", "smug", "Bold. Wrong, but bold.")],
        [("k", "think", "Norman, {a} against {b}. Who wins that one?"), ("n", "happy", "{a}. {a_why}"),
         ("k", "think", "Hmm. I'd still take {b}. {b_why}")],
        [("n", "joy", "Dream matchup, Kara! {a} against {b}!"), ("k", "joy", "Oh, don't. I'd pay to watch that."),
         ("n", "happy", "You're watching it for free, Kara. That's the beauty of it.")],
    ],
    "predict": [
        [("k", "happy", "Call it, Norman. Who wins this one?"), ("n", "joy", "{a}! {a_why}"),
         ("k", "smug", "I've got {b}. {b_why}"), ("n", "happy", "Loser buys the coffee!")],
        [("n", "think", "{left} players left, Kara. Who's your pick?"), ("k", "happy", "{b}. {b_why}"),
         ("n", "smug", "I'm sticking with {a}."),
         ("k", "joy", "You said that about the last three players who busted!")],
    ],
    "equity": [
        [("k", "nervous", "Who do you like here, Norman?"), ("n", "happy", "{ea}, {pa} percent."),
         ("k", "think", "The math says {ea}. {eb} is hoping the deck didn't read the math.")],
        [("n", "nervous", "Kara, where are we?"), ("k", "think", "{ea} {pa} percent, {eb} {pb}."),
         ("n", "nervous", "So it's not over!"), ("k", "happy", "It's never over until the river, Norman. Sometimes not even then.")],
        [("n", "nervous", "Oh, I can't look. Kara, tell me."), ("k", "think", "{ea} is ahead, {pa} to {pb}."),
         ("n", "shock", "So {eb} needs a miracle!"), ("k", "smug", "Miracles happen about {pb} percent of the time, Norman.")],
    ],
    "harmless": [
        [("n", "think", "Kara, if you sat at this table, who would you avoid?"),
         ("k", "nervous", "{harmless}. She'd take my stack and apologize so nicely I'd thank her."),
         ("n", "joy", "And then she'd help you carry your empty rack to the door!")],
    ],
    "dwarn": [
        [("k", "think", "Norman, have you ever seen {dwarn} fold?"), ("n", "happy", "Once! He was asleep."),
         ("k", "joy", "I think the chips fell over and it counted as a fold!")],
    ],
    "hellmouth": [
        [("n", "nervous", "{hellmouth} looks unhappy, Kara."),
         ("k", "smug", "He always looks unhappy. It's how he shows he's winning."),
         ("n", "shock", "Then what does he look like when he's losing?"), ("k", "joy", "Oh, you won't need to look. You'll hear it.")],
    ],
    "moneytaker": [
        [("k", "think", "What do you think {moneytaker} does when he's not playing poker?"), ("n", "happy", "Accounting."),
         ("k", "joy", "So, calling! For a living!")],
    ],
    "ivory": [
        [("n", "think", "Can you read {ivory}, Kara?"),
         ("k", "bored", "I watched {ivory} for an hour once, Norman. I learned that he blinks. Twice."),
         ("n", "shock", "Twice? In an hour?"), ("k", "nervous", "It was terrifying.")],
    ],
    "negreanoo": [
        [("k", "shock", "{negreanoo} just guessed somebody's exact hand again!"), ("n", "shock", "How does he do that?"),
         ("k", "smug", "He guesses every hand, Norman. Sometimes he's right, and he never lets you forget it.")],
    ],
    "handsome": [
        [("k", "think", "Norman, does {handsome} ever actually look at his cards?"),
         ("n", "happy", "He looks! He just doesn't let them make the decisions."),
         ("k", "joy", "Any two cards, any time, any amount. It's almost beautiful.")],
    ],
    "boree": [
        [("n", "think", "Kara, you and {boree} both love the math."), ("k", "happy", "She's better at it. Don't tell anyone."),
         ("n", "shock", "Kara Spott, admitting somebody's better at math?"),
         ("k", "smug", "Poker math, Norman. I'm still better than you at yours.")],
    ],
    "sidle": [
        [("n", "think", "Has {sidle} said a single word tonight, Kara?"), ("k", "think", "Not one. He just waits."),
         ("n", "nervous", "It's a little spooky, honestly."),
         ("k", "smug", "The chips find him anyway. That's the spooky part.")],
    ],
    "selfbest": [
        [("k", "joy", "I love watching {selfbest} play, Norman."), ("n", "nervous", "She bets more than the pot! On purpose!"),
         ("k", "smug", "That's the point. Nobody enjoys a decision for their whole stack.")],
    ],
}

# Перерыв: пока ждём следующий турнир (show.py). {champ} — последний чемпион.
BREAK_DUETS = [
    [("n", "joy", "So, Kara! {champ} with the title!"), ("k", "happy", "Deserved it. Played the big pots better than anybody."),
     ("n", "smug", "I picked {champ} from the start."), ("k", "shock", "You picked {other} from the start! I was there!")],
    [("k", "think", "Norman, what did we learn from that one?"), ("n", "happy", "Never bet against {champ}."),
     ("k", "smug", "You bet against {champ} the whole tournament."), ("n", "sad", "And I learned.")],
    [("n", "joy", "What a tournament, Kara! My whiskers are still standing up!"),
     ("k", "happy", "Mine too, honestly. {champ} earned every chip."), ("n", "sad", "I'll miss {other}, though."),
     ("k", "sad", "Me too. Went out swinging.")],
    [("n", "happy", "A few minutes to the next one, Kara. What are you doing with the break?"),
     ("k", "think", "Reading hand histories."), ("n", "joy", "I'm getting a sandwich!"), ("k", "bored", "Of course you are.")],
    [("k", "happy", "Norman, who's your pick for the next event?"), ("n", "joy", "{a}! {a_why}"),
     ("k", "smug", "I like {b}. {b_why}"), ("n", "happy", "We'll see who's buying coffee.")],
    [("k", "happy", "Ready for another one, Norman?"), ("n", "joy", "Kara, I was born ready!"),
     ("k", "smug", "You were born an egg."), ("n", "angry", "A ready egg!")],
]

# Почему комментатор ставит на персонажа.
WHY = {
    "hellmouth": ["He waited all night for a real hand, and he'll get paid when it comes.",
                  "Nobody folds better, and he'll be the first to tell you."],
    "negreanoo": ["He's already guessed everyone's cards, and he's usually close.",
                  "Small pots, sharp reads, no big mistakes."],
    "ivory": ["Nobody reads a table better, and nobody can read him.",
              "He smells weakness from across the room."],
    "dwarn": ["Somebody always pays him off. Somebody always does.",
              "Fearless. Also slightly unhinged, which helps."],
    "moneytaker": ["Never underestimate a man who can't fold.",
                   "The Accountant always gets there. Somehow."],
    "harmless": ["Patient, polite, and completely ruthless.",
                 "She'll trap whoever gets too confident."],
    "handsome": ["Fearless. He'll bluff anybody off anything.",
                 "Any two cards can win, and he loves proving it."],
    "boree": ["Perfectly balanced. There's nothing to exploit.",
              "She's done the math on everybody at this table."],
    "sidle": ["Patient as a heron. He only strikes when he's sure.",
              "He never pays anybody off, and he never misses value."],
    "selfbest": ["Nobody puts more pressure on a table.",
                 "Big bets, cold math, no fear."],
}

# Отклик после большого момента, который назвал Norman: Kara одной фразой,
# иногда Norman отвечает ей — тема → варианты [(кто, эмоция, текст), …].
REACT = {
    "suckout": [
        [("k", "shock", "Oh, that's cruel!")],
        [("k", "shock", "No! The river did not have to do that!"), ("n", "sad", "It did, Kara. It absolutely did.")],
        [("k", "sad", "Oh no. Somebody get that player a hug.")],
        [("k", "shock", "Oh, come on! Are you kidding me?"), ("n", "joy", "And that, folks, is poker!")],
        [("k", "shock", "I did not see that coming. Nobody saw that coming!")],
    ],
    "allin_call": [
        [("k", "nervous", "Here we go!")],
        [("k", "nervous", "Oh, I can't watch. I'm watching.")],
        [("k", "joy", "Big moment! This is what we're here for!")],
        [("k", "nervous", "My heart, Norman."), ("n", "nervous", "Mine too, Kara. Mine too!")],
    ],
    "bigpot": [
        [("k", "shock", "Somebody's going to feel that one.")],
        [("k", "joy", "Whoa! That's the pot of the night!")],
        [("k", "shock", "Look at that pile of chips!"), ("n", "joy", "I'm looking, Kara! I can't stop looking!")],
    ],
    "bust": [
        [("k", "sad", "Aw. Tough way to go.")],
        [("k", "sad", "Rough. But that's tournament poker.")],
        [("k", "sad", "Played it fine. The cards just said no."), ("n", "sad", "Cards can be so rude, Kara.")],
        [("k", "sad", "Oh, I'm going to miss that one."), ("n", "sad", "Me too. Me too.")],
    ],
    "headsup": [
        [("k", "joy", "Heads-up! My favorite part of the night!")],
        [("k", "joy", "Oh, now it gets personal!"), ("n", "joy", "One on one, Kara! Nowhere to hide!")],
        [("k", "nervous", "Two players, one trophy. I've got goosebumps.")],
    ],
    "winner": [
        [("k", "joy", "Well deserved! What a run!")],
        [("k", "joy", "Yes! Nobody played the big pots better!")],
        [("k", "happy", "What a run. I'm honestly a little emotional."), ("n", "shock", "Kara, are you crying?"),
         ("k", "angry", "No! There's snow in my eye!")],
    ],
    "level": [
        [("k", "smug", "Blinds up, patience down.")],
        [("k", "nervous", "Now the short stacks have to do something!")],
        [("k", "smug", "Bigger blinds, Norman. Things are about to get spicy."), ("n", "joy", "Oh, I love spicy!")],
    ],
}
REACT_CHANCE = {"suckout": 0.7, "allin_call": 0.35, "bigpot": 0.5, "bust": 0.45, "headsup": 0.6,
                "winner": 0.8, "level": 0.25}

PRONOUNS = {"he": ("he", "him", "his"), "she": ("she", "her", "her")}


def _fields(line: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(line) if f}


class Banter:
    """Выбор перепалки по тому, что видно на столе; одна и та же не звучит подряд."""

    def __init__(self, characters: list[dict]) -> None:
        self.by_name = {c["name"]: c for c in characters}
        self.by_key = {c["key"]: c for c in characters}
        self.recent: deque[str] = deque(maxlen=14)
        self.last_kind = ""

    # ------------------------------------------------------------ поля

    def _person(self, fill: dict, slot: str, c: dict) -> None:
        he, him, his = PRONOUNS[c.get("pronoun", "he")]
        fill[slot] = c["short"]
        fill.update({f"{slot}_he": he, f"{slot}_him": him, f"{slot}_his": his, f"{slot}_He": he.capitalize()})
        whys = WHY.get(c["key"])
        if whys:
            fill[f"{slot}_why"] = random.choice(whys)

    def facts(self, table: dict, stats=None, tour: dict | None = None) -> dict:
        """Что сейчас можно сказать: поля шаблонов по столу и статистике сессии (filler.Stats)."""
        fill: dict = {}
        seats = [s for s in (table.get("seats") or []) if s and s.get("name") in self.by_name]
        playing = [s for s in seats if s.get("stack", 0) > 0 or s.get("inHand")]
        for s in playing:
            c = self.by_name[s["name"]]
            fill[c["key"]] = c["short"]
        if len(playing) >= 2:
            a, b = random.sample(playing, 2)
            self._person(fill, "a", self.by_name[a["name"]])
            self._person(fill, "b", self.by_name[b["name"]])
        bb = table.get("bb", 100) or 100
        stacked = [s for s in playing if s.get("stack", 0) > 0]
        if len(stacked) >= 3:
            top = max(stacked, key=lambda s: s["stack"])
            low = min(stacked, key=lambda s: s["stack"])
            self._person(fill, "leader", self.by_name[top["name"]])
            fill["lstack"] = f"{top['stack']:,}"
            if low["stack"] <= 15 * bb:
                self._person(fill, "short", self.by_name[low["name"]])
                fill["bb"] = max(1, low["stack"] // bb)
        if tour and tour.get("phase") == "running" and int(tour.get("left") or 0) >= 3:
            fill["left"] = tour["left"]
        live = [s for s in seats if s.get("inHand") and not s.get("folded") and isinstance(s.get("equity"), (int, float))]
        if len(live) == 2 and table.get("street") in ("flop", "turn"):
            live.sort(key=lambda s: -s["equity"])
            fill["ea"], fill["eb"] = (self.by_name[s["name"]]["short"] for s in live)
            fill["pa"], fill["pb"] = (round(s["equity"] * 100) for s in live)
        # Кто завёлся (mood снимка, arena/mood.py) — из тех, кто ещё за столом.
        seated = {self.by_name[s["name"]]["key"] for s in playing}
        hot = [(float(m.get("tilt") or 0), k) for k, m in (table.get("mood") or {}).items()
               if isinstance(m, dict) and k in seated]
        tilt, key = max(hot, default=(0.0, ""))
        if tilt >= 0.6:
            self._person(fill, "tilted", self.by_key[key])
        if stats is not None:
            self._stats(fill, stats, {s["name"] for s in playing})
        return fill

    def _stats(self, fill: dict, st, here: set[str]) -> None:
        """Статистика сессии — только о тех, кто ещё за столом (here): вылетевшего не обсуждаем."""
        if st.total_hands() < 8:
            return
        names = [n for n, h in st.hands.items() if h >= 6 and n in here]
        if names:
            share = {n: st.vpip.get(n, 0) / st.hands[n] for n in names}
            loose = max(names, key=lambda n: share[n])
            tight = min(names, key=lambda n: share[n])
            if share[loose] >= 0.45:
                self._person(fill, "loose", self.by_name[loose])
                fill["lv"], fill["lh"] = st.vpip.get(loose, 0), st.hands[loose]
            if share[tight] <= 0.25 and st.vpip.get(tight, 0) >= 1:
                self._person(fill, "tight", self.by_name[tight])
                fill["tv"], fill["th"] = st.vpip.get(tight, 0), st.hands[tight]
        raises = {n: r for n, r in st.raises.items() if n in here}
        if raises:
            name, r = max(raises.items(), key=lambda x: x[1])
            if r >= 5:
                self._person(fill, "aggro", self.by_name[name])
                fill["r"] = r
        wins = {n: w for n, w in st.wins.items() if n in here}
        if wins:
            name, w = max(wins.items(), key=lambda x: x[1])
            if w >= 3:
                self._person(fill, "winsname", self.by_name[name])
                fill["w"] = w
        pot, name = st.biggest
        if pot >= 3000 and name in here:
            fill["bigpot"], fill["bigname"] = f"{pot:,}", self.by_name[name]["short"]

    # ------------------------------------------------------------ выбор

    def _render(self, duet: list[tuple[str, str, str]], fill: dict) -> list[tuple[dict, str, str]] | None:
        if not all(_fields(text) <= fill.keys() for _, _, text in duet):
            return None
        return [(VOICES[who], text.format(**fill), emo) for who, emo, text in duet]

    def _choose(self, pool: list[tuple[str, list]], fill: dict) -> list[tuple[dict, str, str]]:
        """Случайная перепалка, для которой хватает полей; недавние не повторяем, ту же тему подряд — только если больше нечего."""
        fresh = [(kind, d) for kind, d in pool if repr(d[0]) not in self.recent]
        random.shuffle(fresh)
        fresh.sort(key=lambda kd: kd[0] == self.last_kind)
        for kind, duet in fresh:
            lines = self._render(duet, fill)
            if lines:
                self.recent.append(repr(duet[0]))
                self.last_kind = kind
                return lines
        return []

    def compose(self, table: dict, stats=None, tour: dict | None = None,
                mid_hand: bool = False) -> list[tuple[dict, str, str]]:
        """Перепалка по столу: [(кто, текст, эмоция), …] или [] — если сказать нечего.

        mid_hand — идёт раздача: тогда о ней (кто впереди), а общие темы реже.
        """
        fill = self.facts(table, stats, tour)
        pool = []
        for kind, duets in DUETS.items():
            if kind == "predict" and "left" not in fill:
                continue
            if kind == "equity" and not mid_hand:
                continue
            # По ходу раздачи говорим о раздаче; болтовня «ни о чём» — между раздачами.
            weight = 3 if (kind == "equity") == mid_hand else 1
            if kind == "tilted":
                weight = 3  # кто-то завёлся — это видно всем, грех не обсудить
            pool += [(kind, d) for d in duets] * weight
        return self._choose(pool, fill)

    def intermission(self, champ: str = "", other: str = "", table: dict | None = None) -> list[tuple[dict, str, str]]:
        """Перепалка в перерыве: о чемпионе и о следующем турнире."""
        fill: dict = {}
        if champ:
            fill["champ"] = champ
        if other:
            fill["other"] = other
        chars = list(self.by_key.values())
        if len(chars) >= 2:
            a, b = random.sample(chars, 2)
            self._person(fill, "a", a)
            self._person(fill, "b", b)
        # С чемпионом — о нём; без — о следующем турнире или просто друг о друге.
        pool = [("break", d) for d in BREAK_DUETS if ("{champ}" in repr(d)) == bool(champ)]
        if not champ:
            pool += [("free", d) for d in DUETS["free"]]
        return self._choose(pool, fill)


def react(topic: str) -> list[tuple[dict, str, str]]:
    """Отклик на большой момент, который назвал Norman: [(кто, текст, эмоция), …] или []."""
    bank = REACT.get(topic)
    if not bank or random.random() > REACT_CHANCE.get(topic, 0.3):
        return []
    return [(VOICES[who], text, emo) for who, emo, text in random.choice(bank)]
