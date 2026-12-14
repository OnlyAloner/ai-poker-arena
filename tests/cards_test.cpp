#include <userver/utest/utest.hpp>

#include "cards.hpp"

using namespace poker;

namespace {
HandScore S(const std::string& cards) { return Best(ParseCards(cards)).score; }
}  // namespace

TEST(Cards, Categories) {
  EXPECT_EQ(CategoryOf(S("As Ks Qs Js Ts")), Category::kStraightFlush);
  EXPECT_EQ(CategoryOf(S("9c 9d 9h 9s 2c")), Category::kQuads);
  EXPECT_EQ(CategoryOf(S("9c 9d 9h 2s 2c")), Category::kFullHouse);
  EXPECT_EQ(CategoryOf(S("2h 7h 9h Jh Kh")), Category::kFlush);
  EXPECT_EQ(CategoryOf(S("5c 6d 7h 8s 9c")), Category::kStraight);
  EXPECT_EQ(CategoryOf(S("Ac 2d 3h 4s 5c")), Category::kStraight);
  EXPECT_EQ(CategoryOf(S("9c 9d 9h 3s 2c")), Category::kTrips);
  EXPECT_EQ(CategoryOf(S("9c 9d 4h 4s 2c")), Category::kTwoPair);
  EXPECT_EQ(CategoryOf(S("9c 9d 4h 5s 2c")), Category::kPair);
  EXPECT_EQ(CategoryOf(S("9c Jd 4h 5s 2c")), Category::kHighCard);
}

TEST(Cards, Ordering) {
  // Колесо — самый младший стрит.
  EXPECT_LT(S("Ac 2d 3h 4s 5c"), S("2c 3d 4h 5s 6c"));
  EXPECT_LT(S("Kc Qd Jh Ts 9c"), S("Ac Kd Qh Js Tc"));
  // Кикеры решают.
  EXPECT_LT(S("Ac Ad 7h 5s 2c"), S("Ac Ad 7h 5s 3c"));
  EXPECT_LT(S("Kc Kd Qh Qs Ac"), S("Ac Ad 2h 2s 3c"));
  EXPECT_EQ(S("Ac Ad 7h 5s 2c"), S("As Ah 7d 5c 2d"));
  EXPECT_LT(S("Tc Td Th 2s 2c"), S("Jc Jd Jh 2s 2c"));
}

TEST(Cards, BestOfSeven) {
  const auto best = Best(ParseCards("Ah Kh 2c 7d Qh Jh Th"));
  EXPECT_EQ(Describe(best.score), "Роял-флеш");
  EXPECT_EQ(Describe(S("Ac Ad Kh Ks 2c 3d 9s")), "Две пары: A и K");
  EXPECT_EQ(Describe(S("Tc Td Th 4s 4c 3d 9s")), "Фулл-хаус: 10 на 4");
  EXPECT_EQ(Describe(S("Ac 2d 3h 4s 5c Kd Qs")), "Стрит до 5");
}

TEST(Cards, DeckDealsAllCards) {
  Deck deck;
  deck.Shuffle();
  bool seen[kDeckSize] = {false};
  for (int i = 0; i < kDeckSize; ++i) {
    const Card c = deck.Draw();
    EXPECT_FALSE(seen[c]);
    seen[c] = true;
  }
  EXPECT_ANY_THROW(deck.Draw());
}

TEST(Cards, DescribeInEnglish) {
  EXPECT_EQ(Describe(Best(ParseCards("As Ad Kc Kd 2h 7s 9c")).score, true), "Two Pair, Aces and Kings");
  EXPECT_EQ(Describe(Best(ParseCards("6s 6d 6c Kd Kh 7s 9c")).score, true), "Full House, Sixes full of Kings");
  EXPECT_EQ(Describe(Best(ParseCards("Ts Js Qs Ks As 2d 3c")).score, true), "Royal Flush");
  EXPECT_EQ(Describe(Best(ParseCards("2s 5d 9c Jd Kh")).score, true), "King High");
}
