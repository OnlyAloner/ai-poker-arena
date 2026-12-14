#include "cards.hpp"

#include <algorithm>
#include <cstring>
#include <random>
#include <sstream>
#include <stdexcept>

namespace poker {

namespace {

constexpr char kRanks[] = "23456789TJQKA";
constexpr char kSuits[] = "cdhs";

// Как ранг пишется в описании руки: "10", а не "T".
std::string RankLabel(int rank) {
  if (rank == 8) return "10";
  return std::string(1, kRanks[rank]);
}

// Для английских описаний: "Aces", "Sevens", "Ace".
const char* kRankWords[] = {"Two", "Three", "Four", "Five", "Six", "Seven", "Eight",
                            "Nine", "Ten", "Jack", "Queen", "King", "Ace"};
std::string Plural(int rank) { return rank == 4 ? "Sixes" : std::string(kRankWords[rank]) + "s"; }

std::string DescribeEnglish(HandScore score) {
  const auto nib = [score](int i) { return static_cast<int>((score >> (16 - 4 * i)) & 0xF); };
  switch (CategoryOf(score)) {
    case Category::kHighCard: return std::string(kRankWords[nib(0)]) + " High";
    case Category::kPair: return "Pair of " + Plural(nib(0));
    case Category::kTwoPair: return "Two Pair, " + Plural(nib(0)) + " and " + Plural(nib(1));
    case Category::kTrips: return "Three " + Plural(nib(0));
    case Category::kStraight: return std::string(kRankWords[nib(0)]) + "-High Straight";
    case Category::kFlush: return std::string(kRankWords[nib(0)]) + "-High Flush";
    case Category::kFullHouse: return "Full House, " + Plural(nib(0)) + " full of " + Plural(nib(1));
    case Category::kQuads: return "Four " + Plural(nib(0));
    case Category::kStraightFlush:
      return nib(0) == 12 ? "Royal Flush" : std::string(kRankWords[nib(0)]) + "-High Straight Flush";
  }
  return {};
}

}  // namespace

std::string CardName(Card c) {
  return {kRanks[Rank(c)], kSuits[Suit(c)]};
}

Card ParseCard(const std::string& name) {
  if (name.size() != 2) throw std::invalid_argument("bad card: " + name);
  const char* r = std::strchr(kRanks, name[0]);
  const char* s = std::strchr(kSuits, name[1]);
  if (!r || !s || !*r || !*s) throw std::invalid_argument("bad card: " + name);
  return MakeCard(static_cast<int>(r - kRanks), static_cast<int>(s - kSuits));
}

std::vector<Card> ParseCards(const std::string& names) {
  std::vector<Card> out;
  std::istringstream in(names);
  std::string token;
  while (in >> token) out.push_back(ParseCard(token));
  return out;
}

HandScore Score5(const Card* c) {
  int counts[13] = {0};
  unsigned mask = 0;
  bool flush = true;
  for (int i = 0; i < 5; ++i) {
    const int r = Rank(c[i]);
    ++counts[r];
    mask |= 1u << r;
    if (Suit(c[i]) != Suit(c[0])) flush = false;
  }

  int straight_high = -1;
  if (__builtin_popcount(mask) == 5) {
    const int high = 31 - __builtin_clz(mask);
    const int low = __builtin_ctz(mask);
    if (high - low == 4) {
      straight_high = high;
    } else if (mask == 0b1000000001111u) {  // A-2-3-4-5: туз снизу
      straight_high = 3;
    }
  }

  // Группы одинаковых рангов: сначала по размеру, потом по рангу.
  std::array<std::pair<int, int>, 5> groups{};
  int n = 0;
  for (int r = 12; r >= 0; --r) {
    if (counts[r]) groups[n++] = {counts[r], r};
  }
  std::stable_sort(groups.begin(), groups.begin() + n,
                   [](const auto& a, const auto& b) { return a.first > b.first; });

  Category cat;
  if (straight_high >= 0 && flush) {
    cat = Category::kStraightFlush;
  } else if (groups[0].first == 4) {
    cat = Category::kQuads;
  } else if (groups[0].first == 3 && groups[1].first == 2) {
    cat = Category::kFullHouse;
  } else if (flush) {
    cat = Category::kFlush;
  } else if (straight_high >= 0) {
    cat = Category::kStraight;
  } else if (groups[0].first == 3) {
    cat = Category::kTrips;
  } else if (groups[0].first == 2 && groups[1].first == 2) {
    cat = Category::kTwoPair;
  } else if (groups[0].first == 2) {
    cat = Category::kPair;
  } else {
    cat = Category::kHighCard;
  }

  HandScore score = static_cast<HandScore>(cat) << 20;
  if (cat == Category::kStraight || cat == Category::kStraightFlush) {
    return score | (static_cast<HandScore>(straight_high) << 16);
  }
  for (int i = 0; i < n; ++i) {
    score |= static_cast<HandScore>(groups[i].second) << (16 - 4 * i);
  }
  return score;
}

BestHand Best(const std::vector<Card>& cards) {
  BestHand best;
  const int n = static_cast<int>(cards.size());
  if (n < 5) return best;
  std::array<Card, 5> pick{};
  // Перебор всех пятёрок: из семи карт это 21 вариант.
  for (int a = 0; a < n; ++a)
    for (int b = a + 1; b < n; ++b)
      for (int c = b + 1; c < n; ++c)
        for (int d = c + 1; d < n; ++d)
          for (int e = d + 1; e < n; ++e) {
            pick = {cards[a], cards[b], cards[c], cards[d], cards[e]};
            const HandScore s = Score5(pick.data());
            if (s > best.score) {
              best.score = s;
              best.cards = pick;
            }
          }
  return best;
}

Category CategoryOf(HandScore score) { return static_cast<Category>(score >> 20); }

std::string Describe(HandScore score, bool english) {
  if (english) return DescribeEnglish(score);
  const auto nib = [score](int i) { return static_cast<int>((score >> (16 - 4 * i)) & 0xF); };
  switch (CategoryOf(score)) {
    case Category::kHighCard:
      return "Старшая " + RankLabel(nib(0));
    case Category::kPair:
      return "Пара " + RankLabel(nib(0));
    case Category::kTwoPair:
      return "Две пары: " + RankLabel(nib(0)) + " и " + RankLabel(nib(1));
    case Category::kTrips:
      return "Сет " + RankLabel(nib(0));
    case Category::kStraight:
      return "Стрит до " + RankLabel(nib(0));
    case Category::kFlush:
      return "Флеш до " + RankLabel(nib(0));
    case Category::kFullHouse:
      return "Фулл-хаус: " + RankLabel(nib(0)) + " на " + RankLabel(nib(1));
    case Category::kQuads:
      return "Каре " + RankLabel(nib(0));
    case Category::kStraightFlush:
      return nib(0) == 12 ? "Роял-флеш" : "Стрит-флеш до " + RankLabel(nib(0));
  }
  return {};
}

Deck::Deck() {
  for (int i = 0; i < kDeckSize; ++i) cards_[i] = static_cast<Card>(i);
}

void Deck::Shuffle() {
  // random_device на Linux — getrandom(): тасовка не предсказывается по прошлым раздачам.
  static thread_local std::random_device rd;
  std::shuffle(cards_.begin(), cards_.end(), rd);
  pos_ = 0;
}

Card Deck::Draw() {
  if (pos_ >= kDeckSize) throw std::logic_error("deck is empty");
  return cards_[pos_++];
}

void Deck::Stack(const std::vector<Card>& top) {
  // Нужные карты — наверх, остальные — следом в прежнем порядке.
  std::vector<Card> rest;
  for (Card c : cards_) {
    if (std::find(top.begin(), top.end(), c) == top.end()) rest.push_back(c);
  }
  int i = 0;
  for (Card c : top) cards_[i++] = c;
  for (Card c : rest) cards_[i++] = c;
  pos_ = 0;
}

}  // namespace poker
