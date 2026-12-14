"""Настроение персонажа на турнир: с каким настроем он сел за стол сегодня.

Тильт (mood.py) живёт раздачами, настроение — целым турниром. Когда начинается
перерыв, раннер разыгрывает каждому настроение на следующий турнир: от
характера (у Ivory почти всегда ровное, Hellmouth мотает от «короля мира» до
«обиженного») и от прошлого турнира (выиграл — на кураже, вылетел первым —
выбит из колеи или ищет того, кто его выбил).

Что даёт настроение:
- строку в состоянии Jev (`line`) — персонаж сам играет в этом настрое;
- сдвиг вероятностей хода (`bias`): каждое действие не больше чем ×0.7…×1.35,
  чтобы характер не растворился; у «скучающего» и «игривого» ходы разбросаннее,
  у «собранного» — чётче; у «мстителя» сдвиг сильнее, когда ставит его обидчик;
- темп раздумья (`tempo`) и вспыльчивость для тильта (`heat`, её берёт mood.py);
- будке — строку брифа (кто с каким настроем) и изредка намёк связать ход с
  настроением (`fits`); тишине — тему «vibe»; перерыву — угол разговора;
- /tv — ярлык и лицо в карточке игрока (поля `vibe*` в `/api/arena/mood`).

Состояние — `data/arena/spirit.json`: переживает перезапуск контейнера.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

# Настроения. bias — множители вероятностей хода по видам (raise — любая ставка
# или рейз, big — дополнительно к крупным размерам); noise — доля равномерного
# разброса (играет «как попало»); sharp — степень, >1 — решения чётче.
# tempo — множитель раздумья; heat — во сколько раз легче заводится (тильт).
# face — выражение лица в карточке на /tv (tv-faces.js); shows — как это видно
# за столом, словами для комментаторов; play — что это значит для Jev.
MOODS = {
    "relaxed": {
        "label": "Relaxed", "face": "happy", "tempo": 1.0, "heat": 0.6, "bias": {},
        "shows": "easy-going, shrugging off bad beats",
        "play": "You're relaxed and in a good mood today: you play your normal game and shrug off bad luck.",
    },
    "confident": {
        "label": "Confident", "face": "smug", "tempo": 0.9, "heat": 0.9,
        "bias": {"fold": 0.9, "check": 0.9, "raise": 1.15},
        "shows": "taking the initiative, betting good hands with conviction",
        "play": "You feel sharp and in control today: take the initiative, open a few more pots and bet "
                "your good hands with conviction.",
    },
    "cocky": {
        "label": "Cocky", "face": "smug", "tempo": 0.8, "heat": 1.25,
        "bias": {"fold": 0.8, "check": 0.85, "call": 1.05, "raise": 1.25, "big": 1.15, "allin": 1.15},
        "shows": "opening more pots and betting bigger, sure nobody can touch him",
        "play": "You feel untouchable today: you open more pots, bet bigger and look down on folding. "
                "Overconfidence is your leak today, and losing a pot stings more than usual.",
    },
    "fired_up": {
        "label": "Fired up", "face": "joy", "tempo": 0.8, "heat": 1.1,
        "bias": {"fold": 0.8, "check": 0.8, "call": 0.95, "raise": 1.3, "allin": 1.2},
        "shows": "itching for action, raising instead of calling",
        "play": "You're fired up and itching for action today: you want big pots, and you'd rather raise "
                "than call.",
    },
    "lucky": {
        "label": "Feeling lucky", "face": "joy", "tempo": 0.9, "heat": 0.9,
        "bias": {"fold": 0.85, "call": 1.2, "raise": 1.05, "allin": 1.15},
        "shows": "chasing draws and gambling, sure the cards will come",
        "play": "You feel lucky today: you chase draws and gamble more than usual, sure the cards will come.",
    },
    "playful": {
        "label": "Playful", "face": "happy", "tempo": 0.9, "heat": 0.8, "noise": 0.12,
        "bias": {"fold": 0.9, "check": 0.9, "raise": 1.2},
        "shows": "mixing it up, trying fancy plays and bluffs just for fun",
        "play": "You're in a playful mood today: you mix it up and try fancy plays and bluffs you'd normally "
                "skip, just for fun.",
    },
    "focused": {
        "label": "Locked in", "face": "think", "tempo": 1.1, "heat": 0.55, "sharp": 1.35,
        "bias": {"fold": 1.05, "call": 0.95},
        "shows": "disciplined and patient, making the textbook play",
        "play": "You're locked in today: disciplined and patient, you make the textbook decision and don't "
                "chase.",
    },
    "cautious": {
        "label": "Cautious", "face": "nervous", "tempo": 1.2, "heat": 1.0,
        "bias": {"fold": 1.25, "check": 1.15, "call": 0.9, "raise": 0.8, "big": 0.85, "allin": 0.7},
        "shows": "protecting his chips, folding marginal hands and avoiding big pots",
        "play": "You're cautious today: you protect your chips, fold marginal hands and avoid big pots "
                "without a strong hand.",
    },
    "rattled": {
        "label": "Rattled", "face": "nervous", "tempo": 1.25, "heat": 1.35,
        "bias": {"fold": 1.15, "check": 1.1, "call": 1.1, "raise": 0.8, "allin": 0.85},
        "shows": "second-guessing himself: calling when he should raise, folding when he should call",
        "play": "You're rattled today and don't trust your reads: you second-guess yourself, call when you "
                "should raise and fold when you should call.",
    },
    "nervous": {
        "label": "Nervous", "face": "nervous", "tempo": 1.2, "heat": 1.1,
        "bias": {"fold": 1.15, "call": 1.1, "raise": 0.8, "big": 0.85, "allin": 0.7},
        "shows": "feeling out of his depth: fewer hands, scared of big bets",
        "play": "You're nervous today and feel out of your depth: you play fewer hands, call too much when "
                "you do play, and big bets scare you.",
    },
    "grumpy": {
        "label": "Grumpy", "face": "angry", "tempo": 0.9, "heat": 1.4,
        "bias": {"fold": 0.85, "check": 0.9, "call": 1.1, "raise": 1.15, "allin": 1.1},
        "shows": "short on patience, giving nobody credit",
        "play": "You woke up grumpy and short on patience today: you give nobody credit, bet harder and hate "
                "being pushed around.",
    },
    "bored": {
        "label": "Bored", "face": "bored", "tempo": 0.7, "heat": 0.9, "noise": 0.15,
        "bias": {"fold": 1.15, "check": 1.1, "raise": 0.9},
        "shows": "on autopilot: quick folds and the odd lazy call or random bluff",
        "play": "You're bored and a bit checked out today: you play on autopilot, fold marginal spots quickly, "
                "and now and then make a lazy call or a random bluff to wake yourself up.",
    },
    "tired": {
        "label": "Tired", "face": "bored", "tempo": 1.3, "heat": 1.1,
        "bias": {"fold": 1.1, "check": 1.15, "raise": 0.85, "big": 0.9},
        "shows": "slow and flat, less aggression than usual",
        "play": "You're tired today: slower decisions, less aggression, you just want to get through the "
                "tournament without a disaster.",
    },
    "revenge": {
        "label": "Out for revenge", "face": "angry", "tempo": 0.95, "heat": 1.3,
        "bias": {"fold": 0.95, "raise": 1.05},
        "vs_bias": {"fold": 0.7, "check": 0.85, "call": 1.2, "raise": 1.3, "allin": 1.2},
        "shows": "gunning for {vs}, calling lighter and raising more whenever {vs} bets",
        "play": "{vs} knocked you out last time and you want those chips back: against {vs} you call lighter "
                "and raise more; against everyone else you play your normal game.",
    },
}

# Склонности: насколько часто персонажу выпадает настроение (остальное — 0).
# Самое частое — его обычное; редкое (меньше 10 % веса) будка отмечает охотнее.
LEANS = {
    "hellmouth": {"grumpy": 3, "cocky": 3, "confident": 2, "revenge": 1.5, "rattled": 1, "focused": 1,
                  "relaxed": 0.4, "bored": 0.5, "tired": 0.5, "playful": 0.3},
    "negreanoo": {"confident": 3, "playful": 3, "relaxed": 3, "lucky": 1, "fired_up": 1, "cocky": 1,
                  "focused": 1, "tired": 0.8, "bored": 0.5, "grumpy": 0.3},
    "ivory": {"focused": 5, "relaxed": 2, "confident": 2, "bored": 1.5, "playful": 0.8, "fired_up": 0.6,
              "grumpy": 0.3, "rattled": 0.2},
    "dwarn": {"fired_up": 4, "playful": 3, "lucky": 2, "cocky": 2, "bored": 1, "tired": 1, "focused": 0.5,
              "cautious": 0.3},
    "moneytaker": {"nervous": 3, "lucky": 3, "relaxed": 2, "cautious": 1, "confident": 1, "tired": 1,
                   "fired_up": 0.7, "bored": 0.5},
    "harmless": {"focused": 3, "relaxed": 3, "confident": 2, "playful": 1, "cautious": 1, "tired": 0.5,
                 "fired_up": 0.5, "grumpy": 0.4},
    "handsome": {"lucky": 3.5, "fired_up": 3, "playful": 3, "cocky": 2, "confident": 1, "bored": 1, "relaxed": 1,
                 "tired": 0.5, "cautious": 0.2},
    "boree": {"focused": 4, "relaxed": 3, "confident": 2, "playful": 1, "cautious": 1, "tired": 0.6, "bored": 0.5,
              "rattled": 0.3},
    "sidle": {"relaxed": 3.5, "focused": 3, "cautious": 2.5, "tired": 1.5, "bored": 1, "confident": 1,
              "grumpy": 0.4, "playful": 0.2},
    "selfbest": {"confident": 3.5, "fired_up": 3, "focused": 2, "cocky": 2, "revenge": 1.2, "grumpy": 1,
                 "playful": 1, "relaxed": 0.6, "tired": 0.4},
}

# Как прошлый турнир толкает настроение: множители весов.
AFTER_WIN = {"cocky": 3, "confident": 2.5, "relaxed": 1.5, "fired_up": 1.3,
             "rattled": 0.3, "nervous": 0.4, "cautious": 0.3}
AFTER_SECOND = {"fired_up": 1.6, "grumpy": 1.6, "confident": 1.4}
AFTER_FIRST_OUT = {"rattled": 3, "cautious": 2, "grumpy": 2, "revenge": 3, "nervous": 1.5, "tired": 1.3,
                   "cocky": 0.3, "confident": 0.4}
AFTER_EARLY_OUT = {"grumpy": 1.3, "revenge": 1.6, "cautious": 1.3}
AFTER_STREAK = {"cocky": 2, "confident": 1.5}   # второй титул подряд
SAME_AGAIN = 0.7        # то же настроение, что в прошлый раз, — реже: от турнира к турниру оно меняется

# Как часто будка связывает ход с настроением (не на каждом ходу — «иногда»),
# и не чаще раза в FIT_GAP секунд об одном персонаже.
FIT_CHANCE = 0.25
FIT_CHANCE_REVENGE = 0.5
FIT_GAP = 240

KIND = {"fold": "fold", "check": "check", "call": "call", "allin": "allin"}
BIG = {"raise_big", "bet_pot", "overbet"}


def _kind(move: str) -> str:
    return KIND.get(move, "raise")


class Spirit:
    def __init__(self, path: Path, characters: list[dict]) -> None:
        self.path = path
        self.chars = {c["key"]: c for c in characters}
        self.by_short = {c["short"]: c["key"] for c in characters}
        self.event = 0
        self.moods: dict[str, dict] = {}
        self.before: dict[str, str] = {}   # настроение прошлого турнира — «сегодня не такой, как в прошлый раз»
        self.hinted: dict[str, float] = {}  # когда будке последний раз подсказали настроение персонажа
        try:
            raw = json.loads(path.read_text())
            self.event = int(raw.get("event") or 0)
            self.moods = raw.get("moods") or {}
            self.before = raw.get("before") or {}
        except (OSError, ValueError, AttributeError):
            pass

    # ---------------------------------------------------------------- турнир
    def sync(self, tour: dict | None) -> bool:
        """Снимок турнира после каждого опроса. True — разыграли настроение на новый турнир.

        В перерыве `event.no` — номер следующего турнира, так что новое настроение
        выпадает в начале перерыва: ведущим есть о чём поговорить до старта.
        """
        no = int(((tour or {}).get("event") or {}).get("no") or 0)
        if not no or no == self.event:
            return False
        last = (tour or {}).get("last") or {}
        history = (tour or {}).get("history") or []
        self.roll(no, last if last.get("no") == no - 1 else {}, history)
        return True

    def roll(self, no: int, last: dict, history: list[dict]) -> None:
        places = {p.get("key"): p for p in last.get("places") or []}
        entrants = len(places) or len(self.chars)
        title = f"Event {last.get('no')}" if last.get("no") else "the last event"
        streak = ""
        if len(history) >= 2 and history[0].get("winner") and history[0].get("winner") == history[1].get("winner"):
            streak = history[0]["winner"]
        self.before = {k: v.get("mood", "") for k, v in self.moods.items()}
        self.moods = {}
        for key in self.chars:
            weights = dict(LEANS.get(key) or {"relaxed": 1})
            p = places.get(key) or {}
            place = int(p.get("place") or 0)
            push, why = {}, ""
            if place == 1:
                push, why = AFTER_WIN, f"won {title}"
                if streak == key:
                    push = {m: push.get(m, 1) * AFTER_STREAK.get(m, 1) for m in set(push) | set(AFTER_STREAK)}
                    why = f"won {title}, the second title in a row"
            elif place == 2:
                push, why = AFTER_SECOND, f"finished second in {title}"
            elif place and place == entrants:
                push, why = AFTER_FIRST_OUT, f"went out first in {title}"
            elif place and place >= entrants - 2:
                push, why = AFTER_EARLY_OUT, f"went out early in {title}"
            for m, k in push.items():
                if m in weights or m == "revenge":
                    weights[m] = weights.get(m, 0.5) * k
            by = p.get("by") or ""
            if by not in self.chars or by == key:
                weights.pop("revenge", None)
            if self.before.get(key) in weights:
                weights[self.before[key]] *= SAME_AGAIN
            mood = random.choices(list(weights), weights=list(weights.values()))[0]
            if push.get(mood, 1) <= 1:
                why = ""  # прошлый турнир к этому настроению не толкал — не выдаём его за причину
            leans = LEANS.get(key) or {"relaxed": 1}
            usual = max(leans, key=leans.get)
            cur = {"mood": mood, "why": why}
            if mood == "revenge":
                cur.update(vs=by, why=f"{self.short(by)} knocked {self.him(key)} out of {title}", unusual=True)
            elif leans.get(mood, 0) / sum(leans.values()) < 0.1:
                cur.update(unusual=True, usual=usual)  # редкое для него — будка отметит охотнее
            self.moods[key] = cur
        self.event = no
        self.save()

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps({"event": self.event, "moods": self.moods, "before": self.before},
                                            ensure_ascii=False, indent=1))
        except OSError:
            pass

    def follow(self) -> bool:
        """Второй дорожке эфира (dub.py): настроение разыгрывает играющий раннер, здесь — прочесть его файл."""
        try:
            mtime = self.path.stat().st_mtime
            if mtime == getattr(self, "_mtime", None):
                return False
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return False
        self._mtime = mtime
        fresh = int(raw.get("event") or 0) != self.event
        self.event = int(raw.get("event") or 0)
        self.moods = raw.get("moods") or {}
        self.before = raw.get("before") or {}
        return fresh

    # ---------------------------------------------------------------- слова
    def short(self, key: str) -> str:
        return (self.chars.get(key) or {}).get("short", key)

    def him(self, key: str) -> str:
        return "her" if (self.chars.get(key) or {}).get("pronoun") == "she" else "him"

    def spec(self, key: str) -> dict:
        return MOODS.get((self.moods.get(key) or {}).get("mood", ""), MOODS["relaxed"])

    def _text(self, key: str, field: str) -> str:
        m = self.moods.get(key) or {}
        text = self.spec(key)[field].replace("{vs}", self.short(m.get("vs", "")))
        if (self.chars.get(key) or {}).get("pronoun") == "she":
            text = text.replace(" himself", " herself").replace(" his ", " her ").replace(" him", " her")
        return text

    def label(self, key: str) -> str:
        m = self.moods.get(key) or {}
        return self.spec(key)["label"] if m else ""

    def describe(self, key: str) -> str:
        """Для будки: «grumpy (went out first in Event 4): short on patience, giving nobody credit»."""
        m = self.moods.get(key)
        if not m:
            return ""
        word = self.spec(key)["label"].lower()
        why = f" ({m['why']})" if m.get("why") else ""
        text = f"{word}{why}: {self._text(key, 'shows')}"
        if m.get("usual"):
            text += f"; not {self.pronoun(key)} usual {MOODS[m['usual']]['label'].lower()} self"
        elif self.before.get(key) in MOODS and self.before[key] != m.get("mood"):
            text += f"; last event {self.pronoun(key)} mood was {MOODS[self.before[key]]['label'].lower()}"
        return text

    def pronoun(self, key: str) -> str:
        return "her" if (self.chars.get(key) or {}).get("pronoun") == "she" else "his"

    def brief(self, here: set[str] | None = None) -> str:
        """Строка брифа будки: у кого какое настроение сегодня (here — ключи тех, кто за столом)."""
        rows = [f"{self.short(k)} {self.describe(k)}" for k in self.chars
                if self.moods.get(k) and (here is None or k in here)
                and (self.moods[k].get("mood") != "relaxed" or self.moods[k].get("unusual"))]
        return "; ".join(rows)

    def notable(self, here: set[str] | None = None) -> list[str]:
        """О ком стоит сказать: необычное настроение, месть, резкая перемена с прошлого раза."""
        out = []
        for k, m in self.moods.items():
            if here is not None and k not in here:
                continue
            if m.get("unusual") or (self.before.get(k) and self.before[k] != m.get("mood")
                                    and m.get("mood") != "relaxed"):
                out.append(k)
        return out

    # ---------------------------------------------------------------- игра
    def line(self, key: str) -> str | None:
        """Строка для состояния Jev: персонаж знает, с каким настроем сегодня играет."""
        m = self.moods.get(key)
        if not m or m.get("mood") == "relaxed":
            return None
        vs = self.chars.get(m.get("vs", ""), {}).get("name", "")
        play = self.spec(key)["play"].replace("{vs}", vs)
        return f"Mood for this tournament: {self.spec(key)['label'].lower()}. {play} It colors your style, it doesn't replace it."

    def bias(self, key: str, probs: dict[str, float], villain: str = "") -> dict[str, float]:
        """Сдвиг вероятностей хода под настроение. villain — кто давит ставкой (ключ или короткое имя)."""
        m = self.moods.get(key)
        if not m or not probs:
            return probs
        villain = self.by_short.get(villain, villain)
        spec = self.spec(key)
        mult = spec.get("vs_bias") if villain and villain == m.get("vs") and spec.get("vs_bias") else spec["bias"]
        out = {}
        for move, p in probs.items():
            kind = _kind(move)
            k = mult.get(kind, 1.0)
            if kind == "raise" and move in BIG:
                k *= mult.get("big", 1.0)
            out[move] = max(0.0, float(p)) * max(0.7, min(1.35, k))
        sharp = spec.get("sharp")
        if sharp:
            out = {k: v ** sharp for k, v in out.items()}
        noise = spec.get("noise")
        if noise:
            total = sum(out.values())
            even = total / len(out) if out else 0.0
            out = {k: (1 - noise) * v + noise * even for k, v in out.items()}
        return out

    def tempo(self, key: str) -> float:
        return float(self.spec(key).get("tempo", 1.0)) if self.moods.get(key) else 1.0

    def heat(self, key: str) -> float:
        return float(self.spec(key).get("heat", 1.0)) if self.moods.get(key) else 1.0

    def fits(self, key: str, move: dict, villain: str = "") -> str:
        """Ход похож на настроение — подсказка будке связать их. Не всегда: «иногда подмечают»."""
        m = self.moods.get(key)
        if not m:
            return ""
        mood, act = m.get("mood"), move.get("action")
        intent, ctx = move.get("intent", ""), move.get("ctx") or {}
        villain = self.by_short.get(villain, villain) or self.by_short.get(ctx.get("villain", ""), "")
        aggressive = act in ("raise", "allin")
        fit = {
            "cocky": aggressive, "fired_up": aggressive, "confident": aggressive and intent in ("value", "open"),
            "playful": intent in ("bluff", "semibluff"), "lucky": intent == "draw" or act == "allin",
            "grumpy": ctx.get("to_call", 0) > 0 and act in ("raise", "call", "allin"),
            "cautious": act == "fold" and ctx.get("strong"), "rattled": act in ("fold", "call") and ctx.get("strong"),
            "nervous": act == "fold" and ctx.get("to_call", 0) >= 4 * ctx.get("bb", 100),
            "tired": act in ("check", "call") and ctx.get("strong"), "bored": act == "call" and intent == "call",
            "focused": intent in ("value", "trap") or (act == "fold" and not ctx.get("strong")),
            "revenge": bool(villain) and villain == m.get("vs") and act in ("raise", "call", "allin"),
        }.get(mood, False)
        chance = FIT_CHANCE_REVENGE if mood == "revenge" else FIT_CHANCE
        now = time.monotonic()
        if not fit or random.random() >= chance or now - self.hinted.get(key, -1e9) < FIT_GAP:
            return ""
        self.hinted[key] = now
        return self.describe(key)

    # ---------------------------------------------------------------- наружу
    def payload(self) -> dict:
        """Для /tv и шаблона тишины: ярлык, лицо, почему и как видно (сливается с тильтом в /api/arena/mood)."""
        out = {}
        for key, m in self.moods.items():
            why = m.get("why", "")
            if why and m.get("mood") != "revenge":
                why = f"{'She' if (self.chars.get(key) or {}).get('pronoun') == 'she' else 'He'} {why}"
            v = {"vibe": m.get("mood", ""), "vibeLabel": self.label(key), "vibeFace": self.spec(key)["face"],
                 "vibeWhy": f"{why[:1].upper()}{why[1:]}." if why else "", "vibeShows": self._text(key, "shows"),
                 "vibeUnusual": bool(m.get("unusual"))}
            if m.get("mood") == "revenge":
                v["vibeLabel"] = f"Out for revenge on {self.short(m.get('vs', ''))}"
                v["vibeVs"] = m.get("vs", "")  # русский /tv называет обидчика сам
            out[key] = v
        return out
