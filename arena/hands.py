"""Карты словами и что собрано на руке — для брифа будки (booth.py).

Модель читает карты с ошибками: видит «пару» там, где стрит, или флеш из
четырёх карт. Поэтому всё, что считается, считаем здесь и отдаём ей готовыми
словами: карты, комбинацию каждого игрока, его дро. Её дело — сказать об этом
интересно, а не пересчитывать.
"""

from __future__ import annotations

from collections import Counter

RANK_ORDER = "23456789TJQKA"
RANK_WORD = {"2": "deuce", "3": "three", "4": "four", "5": "five", "6": "six", "7": "seven", "8": "eight",
             "9": "nine", "T": "ten", "J": "jack", "Q": "queen", "K": "king", "A": "ace"}
SUIT_WORD = {"s": "spades", "h": "hearts", "d": "diamonds", "c": "clubs"}
SIGN_SUIT = {"♠": "s", "♥": "h", "♦": "d", "♣": "c"}

CATEGORY = ["high card", "pair", "two pair", "three of a kind", "straight", "flush", "full house",
            "four of a kind", "straight flush"]


def _known(cards: list[str]) -> list[str]:
    return [c for c in cards or [] if c and len(c) == 2 and c[0] in RANK_WORD and c[1] in SUIT_WORD]


def rank_word(r: int | str) -> str:
    return RANK_WORD[RANK_ORDER[r] if isinstance(r, int) else r]


def plural(r: int | str) -> str:
    word = rank_word(r)
    return "sixes" if word == "six" else word + "s"


def card_words(card: str) -> str:
    """«Kh» → «king of hearts»."""
    return f"{RANK_WORD[card[0]]} of {SUIT_WORD[card[1]]}"


def cards_words(cards: list[str]) -> str:
    return ", ".join(card_words(c) for c in _known(cards))


def hole_words(cards: list[str]) -> str:
    """«pocket kings», «ace-king suited», «seven-deuce offsuit»; пусто — карт не видно."""
    cards = _known(cards)
    if len(cards) != 2:
        return ""
    a, b = sorted(cards, key=lambda c: RANK_ORDER.index(c[0]), reverse=True)
    if a[0] == b[0]:
        return "pocket " + plural(a[0])
    return f"{RANK_WORD[a[0]]}-{RANK_WORD[b[0]]} {'suited' if a[1] == b[1] else 'offsuit'}"


def _straight_top(ranks: set[int]) -> int:
    """Старшая карта лучшего стрита или -1; туз бывает и единицей."""
    rs = set(ranks)
    if 12 in rs:
        rs.add(-1)
    for top in range(12, 2, -1):
        if all(r in rs for r in range(top - 4, top + 1)):
            return top
    return -1


def best(cards: list[str]) -> tuple[int, list[int]]:
    """Лучшая комбинация из 5–7 карт: (номер в CATEGORY, старшинство для описания)."""
    cards = _known(cards)
    ranks = [RANK_ORDER.index(c[0]) for c in cards]
    count = Counter(ranks)
    suits = Counter(c[1] for c in cards)
    flush_suit = next((s for s, n in suits.items() if n >= 5), None)
    if flush_suit:
        top = _straight_top({RANK_ORDER.index(c[0]) for c in cards if c[1] == flush_suit})
        if top >= 0:
            return 8, [top]
    groups = sorted(count.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    if groups and groups[0][1] == 4:
        return 7, [groups[0][0]]
    trips = [r for r, n in groups if n >= 3]
    pairs = [r for r, n in groups if n == 2]
    if trips and (len(trips) > 1 or pairs):
        full = max([t for t in trips[1:]] + pairs)
        return 6, [trips[0], full]
    if flush_suit:
        return 5, sorted((RANK_ORDER.index(c[0]) for c in cards if c[1] == flush_suit), reverse=True)[:5]
    top = _straight_top(set(ranks))
    if top >= 0:
        return 4, [top]
    if trips:
        return 3, [trips[0]]
    if len(pairs) >= 2:
        return 2, sorted(pairs, reverse=True)[:2]
    if pairs:
        return 1, [pairs[0]]
    return 0, sorted(ranks, reverse=True)[:1]


def describe(cat: int, ranks: list[int]) -> str:
    if cat == 8:
        return "a royal flush" if ranks[0] == 12 else f"a straight flush, {rank_word(ranks[0])} high"
    if cat == 7:
        return f"four of a kind, {plural(ranks[0])}"
    if cat == 6:
        return f"a full house, {plural(ranks[0])} full of {plural(ranks[1])}"
    if cat == 5:
        return f"a flush, {rank_word(ranks[0])} high"
    if cat == 4:
        low = ranks[0] - 4
        return f"a straight, {'ace' if low < 0 else rank_word(low)} to {rank_word(ranks[0])}"
    if cat == 3:
        return f"three of a kind, {plural(ranks[0])}"
    if cat == 2:
        return f"two pair, {plural(ranks[0])} and {plural(ranks[1])}"
    if cat == 1:
        return f"a pair of {plural(ranks[0])}"
    return f"{rank_word(ranks[0])} high" if ranks else "nothing"


def made(hole: list[str], board: list[str]) -> str:
    """Что собрано к этой улице: «two pair, kings and sevens», «a set of sevens», «nothing, king high».

    Если вся комбинация лежит на столе, так и говорим («the board's pair of sixes»):
    иначе модель похвалит игрока за чужую пару.
    """
    hole, board = _known(hole), _known(board)
    if len(hole) != 2 or len(board) < 3:
        return ""
    cat, ranks = best(hole + board)
    text = describe(cat, ranks)
    mine = {RANK_ORDER.index(c[0]) for c in hole}
    if cat == 3 and hole[0][0] == hole[1][0]:
        text = f"a set of {plural(ranks[0])}"
    if cat == 1 and ranks[0] in mine and hole[0][0] != hole[1][0]:
        # Пара с руки: кикер называем сами, иначе модель выдумает, чей «лучше».
        kick = max(r for r in mine if r != ranks[0])
        text += f", {rank_word(kick)} kicker"
    board_cat, board_ranks = best(board)
    kicker = describe(0, sorted(mine, reverse=True))
    if (cat, ranks) == (board_cat, board_ranks) and cat >= 1:
        text = f"just the board ({text})" + (f", {kicker}" if cat <= 3 else "")
    elif cat in (1, 2) and not (set(ranks) & mine):
        text = f"just the board ({text}), {kicker}"
    elif cat == 0:
        text = f"nothing yet, {describe(0, sorted(mine, reverse=True))}"
    return text


def draws(hole: list[str], board: list[str]) -> list[str]:
    """Дро на флопе и тёрне: флеш-дро, открытое стрит-дро, гатшот."""
    hole, board = _known(hole), _known(board)
    if len(board) < 3 or len(board) >= 5 or len(hole) != 2:
        return []
    out = []
    cards = hole + board
    for suit in "shdc":
        if sum(c[1] == suit for c in cards) == 4 and any(c[1] == suit for c in hole):
            out.append("flush draw")
    ranks = {RANK_ORDER.index(c[0]) for c in cards}
    if _straight_top(ranks) >= 0:
        return out
    if 12 in ranks:
        ranks.add(-1)  # туз снизу
    mine = {RANK_ORDER.index(c[0]) for c in hole}
    best_draw = ""
    for low in range(-1, 9):
        window = set(range(low, low + 5))
        have = window & ranks
        if len(have) == 4 and (have & (mine | ({-1} if 12 in mine else set()))):
            missing = (window - have).pop()
            best_draw = "open-ended straight draw" if missing in (low, low + 4) else best_draw or "gutshot straight draw"
    return out + ([best_draw] if best_draw else [])


def board_words(board: list[str]) -> str:
    """Борд словами с фактурой: «nine of clubs, ten of spades, jack of hearts (rainbow)»."""
    board = _known(board)
    if not board:
        return ""
    text = cards_words(board)
    notes = []
    suits = Counter(c[1] for c in board)
    top_suit, n = suits.most_common(1)[0]
    if n >= 3:
        notes.append(f"{n} {SUIT_WORD[top_suit]}")
    elif len(board) == 3 and n == 1:
        notes.append("rainbow")
    ranks = Counter(c[0] for c in board)
    if max(ranks.values()) >= 2:
        notes.append("paired")
    idx = sorted({RANK_ORDER.index(c[0]) for c in board})
    if _straight_top(set(idx)) < 0 and any(sum(1 for r in idx if low <= r <= low + 4) >= 3 for low in range(-1, 9)):
        notes.append("straight possible")
    return text + (f" ({', '.join(notes)})" if notes else "")


def log_words(text: str) -> str:
    """Строка журнала стола без значков мастей: «Flop: 9♣ 10♠ J♥» → «Flop: nine of clubs, …»."""
    if ":" not in text:
        return text
    head, _, tail = text.partition(": ")
    parts = tail.split()
    if parts and all(p[-1:] in SIGN_SUIT for p in parts):
        cards = [("T" if p[:-1] == "10" else p[:-1]) + SIGN_SUIT[p[-1]] for p in parts]
        if all(c[0] in RANK_WORD for c in cards):
            return f"{head}: {cards_words(cards)}"
    return text
