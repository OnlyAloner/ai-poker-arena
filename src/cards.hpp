#pragma once

// Карты, колода и оценка покерных комбинаций.
//
// Карта — число 0..51: ранг = card / 4 (0 — двойка, 12 — туз), масть = card % 4.
// Оценка руки — одно 32-битное число: чем больше, тем сильнее рука, равные
// числа — ничья. В старших битах категория (пара, стрит…), ниже — ранги
// по убыванию значимости, по 4 бита на ранг.

#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace poker {

using Card = std::uint8_t;

constexpr int kDeckSize = 52;

inline int Rank(Card c) { return c / 4; }
inline int Suit(Card c) { return c % 4; }
inline Card MakeCard(int rank, int suit) { return static_cast<Card>(rank * 4 + suit); }

// "As", "Td", "7h", "2c" — так карты ходят в JSON к браузеру.
std::string CardName(Card c);
// Обратное к CardName; для тестов. Бросает std::invalid_argument.
Card ParseCard(const std::string& name);
std::vector<Card> ParseCards(const std::string& names);  // "As Kd 7h"

enum class Category {
  kHighCard = 0,
  kPair,
  kTwoPair,
  kTrips,
  kStraight,
  kFlush,
  kFullHouse,
  kQuads,
  kStraightFlush,
};

using HandScore = std::uint32_t;

HandScore Score5(const Card* cards);

struct BestHand {
  HandScore score = 0;
  std::array<Card, 5> cards{};
};

// Лучшая пятёрка из 5..7 карт.
BestHand Best(const std::vector<Card>& cards);

Category CategoryOf(HandScore score);
// "Две пары: K и 7", "Стрит до 9", "Роял-флеш"; english — "Two Pair, Kings and Sevens".
std::string Describe(HandScore score, bool english = false);

class Deck {
 public:
  Deck();
  void Shuffle();
  Card Draw();
  // Для тестов: следующие карты выйдут в этом порядке.
  void Stack(const std::vector<Card>& top);

 private:
  std::array<Card, kDeckSize> cards_{};
  int pos_ = 0;
};

}  // namespace poker
