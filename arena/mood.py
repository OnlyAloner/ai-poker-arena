"""Тильт персонажей: кто заводится после проигрышей и как это меняет игру.

Считаем только то, что игрок за столом знал бы сам: свои банки, сколько
проиграл за раздачу, чем кончилось вскрытие. Бэд-бит — проигрыш после олл-ина,
в котором персонаж был фаворитом: к раскруту все карты участников открыты,
это знание стола, а не подглядывание в снимок зрителя.

Что даёт тильт:
- строку настроения в состоянии Jev (`line`) — персонаж сам «решает» играть злее;
- сдвиг вероятностей хода (`bias`): чаще ставит и коллирует, реже сбрасывает.
  Не больше ±35 %, чтобы характер не растворился;
- лица на /tv: раннер шлёт `payload()` в `/api/arena/mood`, трансляция рисует
  румянец, пар и плашку «tilted»;
- реплику комментатора, когда персонаж перешёл черту (`events`).

Состояние — `data/arena/mood.json`: переживает перезапуск контейнера.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

# Вспыльчивость: во сколько раз сильнее обычного заводится персонаж.
TEMPER = {"hellmouth": 1.7, "negreanoo": 0.8, "ivory": 0.3, "dwarn": 0.65, "moneytaker": 1.15, "harmless": 0.55,
          "handsome": 0.95, "boree": 0.45, "sidle": 0.25, "selfbest": 1.3}
# Как быстро остывает за раздачу (доля злости, что остаётся).
COOL = {"ivory": 0.7, "harmless": 0.8, "boree": 0.78, "sidle": 0.7}
COOL_DEFAULT = 0.88

LEVELS = [(0.8, "on tilt"), (0.6, "tilted"), (0.35, "annoyed")]

# Реплики комментатора: персонаж перешёл черту или остыл.
CAST_TILT = [
    "{name} is steaming. {why}, and you can see it on his face.",
    "Uh oh. {name} is on tilt after {why_low}. Somebody take his chips away.",
    "{name} did not enjoy that. {why}. Watch out, he's about to play every hand.",
]
CAST_TILT_SHE = [
    "{name} is steaming. {why}, and you can see it on her face.",
    "Uh oh. {name} is on tilt after {why_low}. Somebody hide her chips.",
    "{name} did not enjoy that. {why}. Watch out, she's about to play every hand.",
]
CAST_COOL = [
    "{name} has calmed down. The steam is gone, for now.",
    "{name} takes a deep breath. Tilt over.",
]


def level_of(tilt: float) -> str:
    return next((name for edge, name in LEVELS if tilt >= edge), "")


class Mood:
    def __init__(self, path: Path, characters: list[dict], bb: int = 100) -> None:
        self.path = path
        self.chars = {c["key"]: c for c in characters}
        self.by_name = {c["name"]: c["key"] for c in characters}
        self.bb = bb
        self.state: dict[str, dict] = {}
        self.hand = None
        self.start: dict[str, int] = {}     # стек на начало раздачи
        self.fav: dict[str, float] = {}     # лучшие шансы после олл-ина (карты открыты)
        self.done = False
        self.losses: dict[str, int] = {}    # проигранных вскрытий подряд
        self.events: list[tuple[str, str]] = []
        self.spirit = None                  # spirit.Spirit — настроение на турнир: злой заводится легче
        try:
            self.state = json.loads(path.read_text())
        except (OSError, ValueError):
            self.state = {}

    def tilt(self, key: str) -> float:
        return float(self.state.get(key, {}).get("tilt", 0.0))

    def _set(self, key: str, value: float, why: str | None = None) -> None:
        before = self.tilt(key)
        value = max(0.0, min(1.0, value))
        cur = self.state.setdefault(key, {"tilt": 0.0, "why": ""})
        cur["tilt"] = round(value, 3)
        if why:
            cur["why"] = why
        if before < 0.6 <= value:
            self.events.append((key, "tilt"))
        elif before >= 0.6 > value:
            self.events.append((key, "cool"))

    # ---------------------------------------------------------------- раздачи
    def update(self, table: dict) -> bool:
        """Снимок зрителя после каждого опроса. True — настроение поменялось."""
        hand = table.get("hand")
        seats = [s for s in table.get("seats", []) if s and s.get("name") in self.by_name]
        if hand != self.hand:
            if self.hand is not None and hand is not None and hand < self.hand:
                # Новый турнир: злость наполовину остывает, но не пропадает.
                for key in list(self.state):
                    self._set(key, self.tilt(key) * 0.5)
            self.hand = hand
            self.start = {self.by_name[s["name"]]: int(s.get("stack", 0)) + int(s.get("bet", 0)) for s in seats}
            self.fav, self.done = {}, False
        live = [s for s in seats if s.get("inHand") and not s.get("folded")]
        # Олл-ин с открытыми картами: кто был фаворитом.
        if len(live) >= 2 and any(s.get("allIn") for s in live) and sum(1 for s in live if not s.get("allIn")) <= 1:
            for s in live:
                eq = s.get("equity")
                if isinstance(eq, (int, float)):
                    key = self.by_name[s["name"]]
                    self.fav[key] = max(self.fav.get(key, 0.0), float(eq))
        results = table.get("results") or []
        if not results or self.done:
            return False
        self.done = True
        return self._settle(table, results, seats)

    def _settle(self, table: dict, results: list[dict], seats: list[dict]) -> bool:
        before = {k: v.get("tilt", 0.0) for k, v in self.state.items()}
        all_seats = table.get("seats", [])
        winners = {w for r in results for w in r.get("winners", [])}
        winner_names = [all_seats[w]["name"].split()[-1] for w in winners if w < len(all_seats) and all_seats[w]]
        by = winner_names[0] if winner_names else "somebody"
        showdown = any(r.get("hand") for r in results)
        bb = self.bb
        for s in seats:
            key = self.by_name[s["name"]]
            temper = TEMPER.get(key, 1.0) * (self.spirit.heat(key) if self.spirit else 1.0)
            cool = COOL.get(key, COOL_DEFAULT)
            t = self.tilt(key) * cool
            net = int(s.get("stack", 0)) - self.start.get(key, int(s.get("stack", 0)))
            why = None
            won = s["seat"] in winners
            if won:
                t -= 0.08 + (0.25 if net >= 15 * bb else 0.0)
                self.losses[key] = 0
            elif s.get("inHand") and not s.get("folded") and showdown:
                self.losses[key] = self.losses.get(key, 0) + 1
                fav = self.fav.get(key, 0.0)
                if fav >= 0.7:
                    t += 0.42 * temper
                    why = f"a bad beat from {by} — he was {round(fav * 100)} percent to win"
                if net <= -50 * bb:
                    t += 0.3 * temper
                    why = why or f"losing a {abs(net) // bb} big blind pot to {by}"
                elif net <= -20 * bb:
                    t += 0.17 * temper
                    why = why or f"losing a big pot to {by}"
                if self.losses[key] >= 3:
                    t += 0.1 * temper
                    why = why or f"{self.losses[key]} lost showdowns in a row"
            elif net <= -30 * bb:
                # Сбросил после больших вложений — тоже обидно, но меньше.
                t += 0.1 * temper
                why = f"folding after putting {abs(net) // bb} big blinds in"
            if int(s.get("stack", 0)) == 0 and not won:
                # Вылетел: на следующий турнир садится остывшим. Молча — «остыл» про выбывшего не говорят.
                self.state[key] = {"tilt": 0.0, "why": ""}
                self.losses[key] = 0
                continue
            self._set(key, t, why)
        changed = any(abs(before.get(k, 0.0) - v.get("tilt", 0.0)) > 0.005 for k, v in self.state.items())
        if changed:
            self.save()
        return changed

    # ---------------------------------------------------------------- наружу
    def payload(self) -> dict:
        out = {}
        for key, v in self.state.items():
            t = float(v.get("tilt", 0.0))
            out[key] = {"tilt": round(t, 2), "label": level_of(t), "why": v.get("why", "") if t >= 0.35 else ""}
        return out

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.state, ensure_ascii=False, indent=1))
        except OSError:
            pass

    def follow(self) -> bool:
        """Второй дорожке эфира (dub.py): тильт считает играющий раннер, здесь — только прочесть его файл.

        Перешёл черту или остыл — те же события, что у него (events). True — что-то поменялось.
        """
        try:
            mtime = self.path.stat().st_mtime
            if mtime == getattr(self, "_mtime", None):
                return False
            fresh = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return False
        self._mtime = mtime
        before = {k: self.tilt(k) for k in self.state}
        self.state = fresh if isinstance(fresh, dict) else {}
        if not getattr(self, "_seen", False):
            self._seen = True   # первое чтение — не события, а то, что было до нас
            return True
        for key in self.state:
            was, now = before.get(key, 0.0), self.tilt(key)
            if was < 0.6 <= now:
                self.events.append((key, "tilt"))
            elif was >= 0.6 > now and now > 0:
                self.events.append((key, "cool"))  # 0 — вылетел: об этом не говорят
        return True

    def line(self, key: str) -> str | None:
        """Строка для состояния Jev: персонаж знает, что он на взводе."""
        t = self.tilt(key)
        why = self.state.get(key, {}).get("why", "")
        why = why.replace(" — he was", ", when you were").replace(" percent to win", "% to win")
        if t >= 0.6:
            return (f"Mood: you are ON TILT ({round(t * 100)}/100) after {why or 'a string of bad results'}. "
                    f"You are steaming and want your chips back right now: you play more hands, bluff more, "
                    f"call down lighter and hate folding.")
        if t >= 0.35:
            return (f"Mood: annoyed after {why or 'losing a few pots'}; a little more reckless than usual.")
        return None

    def bias(self, key: str, probs: dict[str, float]) -> dict[str, float]:
        """Сдвиг вероятностей хода: злой персонаж чаще давит, реже сбрасывает."""
        t = self.tilt(key)
        if t < 0.35 or not probs:
            return probs
        k = min(0.35, (t - 0.2) * 0.5)
        out = {}
        for move, p in probs.items():
            if move == "fold":
                out[move] = p * (1 - k)
            elif move in ("check",):
                out[move] = p * (1 - k / 2)
            else:
                out[move] = p * (1 + k)
        return out

    def cast(self, key: str, kind: str) -> str:
        c = self.chars.get(key, {})
        name = c.get("short") or c.get("name", key)
        if kind == "cool":
            return random.choice(CAST_COOL).format(name=name)
        why = self.state.get(key, {}).get("why", "") or "a rough stretch"
        bank = CAST_TILT_SHE if c.get("pronoun") == "she" else CAST_TILT
        text = random.choice(bank)
        why_up = why[0].upper() + why[1:]
        # «он был фаворитом» в реплике — о самом персонаже, в его роде.
        if c.get("pronoun") == "she":
            why_up = why_up.replace(" — he was", " — she was")
            why = why.replace(" — he was", " — she was")
        return text.format(name=name, why=why_up, why_low=why)
