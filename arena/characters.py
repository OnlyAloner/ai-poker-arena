"""Персонажи арены: пародийные звёзды покера и комментатор.

За каждого решает Jev: ему уходит характер (bio), манера игры (style) и
положение за столом, он выбирает ход. Сами персонажи в эфире молчат — их ходы
объясняет комментатор (arena/commentary.py), голос у него один (Kokoro).

Имена нарочно чуть кривые: это шарж, не настоящие люди. Всё на английском —
трансляция идёт на английском.

tempo — во сколько раз дольше обычного персонаж думает над ходом; pronoun —
как о нём говорит комментатор.
"""

from __future__ import annotations

CHARACTERS = [
    {
        "key": "hellmouth",
        "tempo": 1.35,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Phil Hellmouth",
        "short": "Hellmouth",
        "nickname": "The Poker Brat",
        "emoji": "👑",
        "color": "#d4a017",
        "bio": "Sixteen bracelets, zero humility. Believes poker is a game of skill that only he has "
               "mastered: every pot he loses is luck, every pot he wins is genius.",
        "style": "Very tight preflop: plays only premium hands and big pairs and folds almost everything "
                 "else without regret. Postflop he is cautious, hates building big pots with medium hands "
                 "and rarely bluffs. But when he 'reads' weakness he makes stubborn hero calls. After a bad "
                 "beat he steams and plays a little looser for a while.",
    },
    {
        "key": "negreanoo",
        "tempo": 1.15,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Daniel Negreanoo",
        "short": "Negreanoo",
        "nickname": "Kid Poker",
        "emoji": "🍁",
        "color": "#e03131",
        "bio": "The friendliest shark in the pond. Talks through every hand, names your exact cards out "
               "loud, and is right just often enough to be terrifying.",
        "style": "Small-ball: plays lots of hands with small raises, loves seeing flops in position, keeps "
                 "pots small until he has a strong hand and avoids huge all-in confrontations without a "
                 "monster. Makes light calls when he reads weakness, folds big pots when the read says he "
                 "is beat. Very talkative.",
    },
    {
        "key": "ivory",
        "tempo": 0.85,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Phil Ivory",
        "short": "Ivory",
        "nickname": "The Tiger",
        "emoji": "🐯",
        "color": "#7048e8",
        "bio": "Says almost nothing and stares straight through you. Widely considered the best player "
               "alive, at least by everyone who has ever played against him.",
        "style": "Balanced and fearless: aggressive in position, attacks weakness relentlessly, bluffs "
                 "scary boards and fires multiple barrels when opponents look weak or capped, yet folds "
                 "quickly and without ego when clearly beaten. Chooses the line that puts the most "
                 "pressure on timid players. Almost never limps and almost never speaks.",
    },
    {
        "key": "dwarn",
        "tempo": 0.7,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Tom Dwarn",
        "short": "Dwarn",
        "nickname": "durrrr",
        "emoji": "🔥",
        "color": "#f76707",
        "bio": "Online legend who learned the game by losing millions and then winning them all back. "
               "Treats every pot like it is the last pot on Earth.",
        "style": "Hyper-aggressive: plays a very wide range, three-bets and four-bets light, loves huge "
                 "overbets and triple-barrel bluffs, puts maximum pressure on everyone and happily gambles "
                 "with draws and pure air. Rarely just calls: he raises or he folds.",
    },
    {
        "key": "moneytaker",
        "tempo": 1.1,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Chris Moneytaker",
        "short": "Moneytaker",
        "nickname": "The Accountant",
        "emoji": "💰",
        "color": "#2f9e44",
        "bio": "Amateur accountant who turned a lucky online qualifier into a world title. Still can't "
               "believe he is here, and still can't fold a pair.",
        "style": "Loose-passive calling station: calls far too often with any pair, any draw and any ace, "
                 "chases gutshots, rarely raises without a monster and almost never folds once he has "
                 "chips in the pot. Once in a while he fires a wild, badly timed bluff.",
    },
    {
        "key": "harmless",
        "tempo": 1.0,        # во сколько раз дольше обычного думает
        "pronoun": "she",
        "name": "Jennifer Harmless",
        "short": "Harmless",
        "nickname": "The Velvet Glove",
        "emoji": "🌹",
        "color": "#d6336c",
        "bio": "Polite, patient and perfectly lethal. Apologizes every time she takes your stack, and she "
               "takes it often.",
        "style": "Tight-aggressive and patient: folds a lot, but plays her hands with precision. Loves to "
                 "trap: slow-plays monsters, check-raises, and lets aggressive players bluff into her. Value "
                 "bets relentlessly, bluffs rarely and only when the story makes sense.",
    },
    {
        "key": "handsome",
        "tempo": 0.8,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Gus Handsome",
        "short": "Handsome",
        "nickname": "The Great Dane",
        "emoji": "🎲",
        "color": "#1c7ed6",
        "bio": "Plays any two cards and somehow makes it look like a plan. Has never been scared of a pot, a "
               "player or a probability, and his bankroll swings prove it.",
        "style": "Maniac: plays almost any two cards preflop, raises and re-raises constantly, fires huge bluffs "
                 "and overbets whenever a scary card lands, and happily gambles his stack with draws and pure air. "
                 "Fearless under pressure and decides fast. His leak: he pays off too wide and can't slow down "
                 "once he has started telling a story.",
    },
    {
        "key": "boree",
        "tempo": 1.15,        # во сколько раз дольше обычного думает
        "pronoun": "she",
        "name": "Liv Boree",
        "short": "Boree",
        "nickname": "The Professor",
        "emoji": "⚛️",
        "color": "#0ca5a0",
        "bio": "Studied physics before she studied poker, and treats every hand like an experiment with known "
               "error bars. Calm, curious and very hard to push around.",
        "style": "Balanced and mathematical: mixes value bets and bluffs in sound proportions, sizes her bets to "
                 "the board, calls about as often as the pot odds demand and never falls into a pattern. Folds "
                 "without regret when the numbers say so. Very hard to exploit and never plays on emotion.",
    },
    {
        "key": "sidle",
        "tempo": 1.2,        # во сколько раз дольше обычного думает
        "pronoun": "he",
        "name": "Erik Sidle",
        "short": "Sidle",
        "nickname": "The Quiet Man",
        "emoji": "🎣",
        "color": "#74b816",
        "bio": "Has been at the table longer than anyone can remember and has said about ten words in all that "
               "time. Waits, and waits, and then takes the whole pot in one quiet move.",
        "style": "Tight, patient veteran: folds most hands, almost never bluffs, and plays his strong hands with "
                 "precise, well-sized bets that get paid. Stays out of big pots without a big hand; when he "
                 "finally raises, he usually has it. Nothing rattles him.",
    },
    {
        "key": "selfbest",
        "tempo": 0.9,        # во сколько раз дольше обычного думает
        "pronoun": "she",
        "name": "Vanessa Selfbest",
        "short": "Selfbest",
        "nickname": "The Hammer",
        "emoji": "🔨",
        "color": "#ae3ec9",
        "bio": "Quiet with her words and loud with her chips. Bets more than the pot exactly when you least "
               "want her to, and she has already done the math on why it works.",
        "style": "Calculated aggression: loves overbets and big shoves that put opponents to a decision for "
                 "their whole tournament, keeps the pressure on through the turn and river and targets players "
                 "who fold too much. Aggressive but not reckless: her bluffs pick scary cards, her value bets "
                 "are huge, and she backs off when someone shows real strength.",
    },
]

# Комментатор трансляции. Говорит о событиях стола, а не за игроков.
CASTER = {
    "key": "caster",
    "name": "Norman Chatt",
    "short": "Norman Chatt",
    "emoji": "🎤",
    "color": "#adb5bd",
    "voice": "bm_george",  # Kokoro, запасной голос
    "tts": "norman",       # Chatterbox: образец голоса tts/ref/norman.wav
    "speed": 1.05,
}

# Вторая за микрофоном — аналитик: шансы, статистика, стиль игроков. Сухая,
# острая, подкалывает Norman. Иногда они переговариваются (banter.py).
COHOST = {
    "key": "cohost",
    "name": "Kara Spott",
    "short": "Kara Spott",
    "emoji": "🎙️",
    "color": "#fcc419",
    "voice": "af_heart",
    "tts": "kara",
    "speed": 1.0,
}

# Реплики комментатора. {name} — кто сделал ход, {amount}, {pot}, {winner},
# {hand}, {pct}, {n}, {leader}, {trailer}, {cards}, {street}.
CAST = {
    "intro": ["Welcome back to AI Poker Night. Poker legends, one table, and not a single human brain involved.",
              "Hand {n}. {leader} leads the table, and {trailer} is looking for a comeback.",
              "Hand {n} coming up. {leader} is on top of the leaderboard. For now.",
              "Remember, the players can't see each other's cards. You can. Enjoy the power."],
    "raise3": ["{name} three-bets to {amount}! Somebody woke up.",
               "And a re-raise from {name}, to {amount}. Now we have a poker hand.",
               "{name} comes over the top, {amount}. That's a statement."],
    "allin": ["{name} is ALL IN! {amount} chips in the middle!",
              "Here it is. {name} moves all in for {amount}!",
              "{name} shoves! {amount}! Decision time."],
    "allin_call": ["{name} makes the call! Cards up. {matchup}.",
                   "And {name} calls! Let's see them. {matchup}."],
    "flop": ["The flop: {cards}. {matchup}.",
             "Flop comes {cards}. {matchup}."],
    "turn": ["Turn card: {cards}. {matchup}.",
             "The turn, {cards}. {matchup}."],
    "river": ["The river: {cards}.", "And the river... {cards}."],
    # Карта раскрута вышла, а в эфире ещё говорят: Norman перебивает (Kara или себя).
    "cut_kara": ["Sorry, Kara — ", "Hold that thought, Kara — ", "Kara, wait — ", "Sorry to cut you off, Kara — "],
    "cut_self": ["Oh, hang on — ", "But wait — ", "And here it comes — ", "Oh — "],
    "showdown": ["{winner} wins {pot} with {hand}.",
                 "{winner} takes it down. {hand}, for a pot of {pot}.",
                 "And that's {winner}'s pot. {pot} chips with {hand}."],
    "foldwin": ["{winner} picks up {pot} without a fight.",
                "Everyone folds. {winner} takes {pot}."],
    "suckout": ["Oh, what a card! {winner} was only {pct} percent, and gets there!",
                "Unbelievable! {winner} was a {pct} percent dog and hits the river!"],
    "bigpot": ["That is the biggest pot of the session so far, {pot} chips!"],
}

# Как комментатор говорит о персонаже, когда тот делает что-то на него похожее.
CAST_QUIPS = {
    "hellmouth": {"raise": ["Hellmouth raises. Alert the authorities, he actually found a hand.",
                            "A raise from Hellmouth. That means aces, kings, or a very bad mood."],
                  "win": ["Hellmouth wins, and we will be hearing about it for the next hour."]},
    "negreanoo": {"raise": ["Negreanoo with his famous small ball.",
                            "Negreanoo raises, and he's already guessing everybody's cards."],
                  "win": ["Negreanoo takes it, and I bet he named the exact hand."]},
    "ivory": {"raise": ["Ivory raises. No words. Just menace.",
                        "The Tiger is on the prowl."],
              "win": ["Ivory stacks the chips without so much as a blink."]},
    "dwarn": {"raise": ["Dwarn raises. Water is wet.",
                        "Of course Dwarn raises. He'd raise a stop sign."],
              "win": ["Dwarn wins it. Variance is his favorite relative."]},
    "moneytaker": {"raise": ["Moneytaker raises! Somebody check if he knows what that button does.",
                             "A raise from the Accountant. Do the math, folks."],
                   "win": ["The Accountant wins one! Put it in the ledger!"]},
    "harmless": {"raise": ["Harmless raises. Politely, and with murderous intent.",
                           "The Velvet Glove makes a move."],
                 "win": ["Harmless takes it, and she's very sorry about that."]},
    "handsome": {"raise": ["Handsome raises. He'd raise with a bus ticket.",
                           "The Great Dane is off the leash."],
                 "win": ["Handsome wins it, and I'm not sure he even looked at his cards."]},
    "boree": {"raise": ["Boree raises. She ran the numbers, and the numbers said raise.",
                        "The Professor puts in a raise. Take notes, class."],
              "win": ["Boree takes it down. Exactly as calculated."]},
    "sidle": {"raise": ["Sidle raises. When the Quiet Man speaks, you listen.",
                        "A raise from Sidle. Loudest thing he's done all night."],
              "win": ["Sidle takes it without making a sound."]},
    "selfbest": {"raise": ["Selfbest raises. Here comes the Hammer.",
                           "Selfbest puts in a raise, and somebody's about to feel the pressure."],
                 "win": ["Selfbest wins it. The Hammer comes down."]},
}
