#include <random>

#include <userver/utest/utest.hpp>

#include "table.hpp"

using namespace poker;
using namespace std::chrono_literals;

namespace {

TableConfig Config(int seats = 6) {
  TableConfig c;
  c.id = "t";
  c.name = "test";
  c.small_blind = 10;
  c.big_blind = 20;
  c.max_seats = seats;
  c.min_buyin = 100;
  c.max_buyin = 100000;
  c.turn_time = 1000ms;
  c.street_pause = c.runout_pause = c.showdown_pause = c.fold_win_pause = c.start_pause = 0ms;
  c.bot_think_min = c.bot_think_max = 0ms;
  return c;
}

PlayerInfo P(std::int64_t id) { return {id, "P" + std::to_string(id), "", false}; }

// Прокрутить таймеры, пока стол не ждёт хода живого игрока (или совсем ничего).
void Settle(Table& t, TimePoint now) {
  for (int i = 0; i < 100; ++i) {
    if (t.Actor() >= 0 && !t.SeatAt(t.Actor())->player.bot) return;
    const auto d = t.NextDeadline();
    if (!d || *d > now) return;
    t.Tick(now);
  }
}

Chips StackOf(const Table& t, int seat) { return t.SeatAt(seat)->stack; }

}  // namespace

TEST(Table, HeadsUpBlindsAndOrder) {
  Table t(Config(2));
  const auto now = Clock::now();
  ASSERT_FALSE(t.Sit(P(1), 0, 1000, now));
  ASSERT_FALSE(t.Sit(P(2), 1, 1000, now));
  Settle(t, now);
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);
  // Один на один: баттон ставит малый и ходит первым.
  EXPECT_EQ(t.Button(), 0);
  EXPECT_EQ(t.SeatAt(0)->bet, 10);
  EXPECT_EQ(t.SeatAt(1)->bet, 20);
  EXPECT_EQ(t.Actor(), 0);
  EXPECT_TRUE(t.Act(2, Action::kCheck, 0, now).has_value());  // не его ход
  ASSERT_FALSE(t.Act(1, Action::kCall, 0, now));
  // ББ получает право хода.
  EXPECT_EQ(t.Actor(), 1);
  ASSERT_FALSE(t.Act(2, Action::kCheck, 0, now));
  Settle(t, now);
  EXPECT_EQ(t.CurrentStreet(), Street::kFlop);
  EXPECT_EQ(t.Board().size(), 3u);
  // После флопа первым ходит ББ (не баттон).
  EXPECT_EQ(t.Actor(), 1);
}

TEST(Table, FoldWinsBlinds) {
  Table t(Config(2));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  Settle(t, now);
  ASSERT_FALSE(t.Act(1, Action::kFold, 0, now));
  EXPECT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_EQ(StackOf(t, 1), 1010);
  EXPECT_EQ(StackOf(t, 0), 990);
  t.Tick(now);  // конец раздачи → следующая
  Settle(t, now);
  EXPECT_EQ(t.CurrentStreet(), Street::kPreflop);
  EXPECT_EQ(t.Button(), 1);
}

TEST(Table, ShowdownPaysBestHand) {
  Table t(Config(2));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  // sb(0): As Ad, bb(1): Kc Kd; борд без помощи королям.
  t.RigNextHand(ParseCards("As Kc Ad Kd 2c 7h 8s 3c 2d 4c Jh 5s"));
  Settle(t, now);
  ASSERT_FALSE(t.Act(1, Action::kRaise, 100, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  for (int street = 0; street < 3; ++street) {
    Settle(t, now);
    ASSERT_FALSE(t.Act(2, Action::kCheck, 0, now));
    ASSERT_FALSE(t.Act(1, Action::kCheck, 0, now));
  }
  EXPECT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_EQ(StackOf(t, 0), 1100);
  EXPECT_EQ(StackOf(t, 1), 900);
  EXPECT_EQ(t.SeatAt(0)->hand_name, "Пара A");
}

TEST(Table, LoserMucksAfterBetterHandShown) {
  Table t(Config(2));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  // sb(0): Kc Kd, bb(1): As Ad. На ривере никто не ставил — первым открывает
  // первый слева от баттона (тузы), короли их не бьют и сбрасываются молча.
  t.RigNextHand(ParseCards("Kc As Kd Ad 2c 7h 8s 3c 2d 4c Jh 5s"));
  Settle(t, now);
  ASSERT_FALSE(t.Act(1, Action::kRaise, 100, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  for (int street = 0; street < 3; ++street) {
    Settle(t, now);
    ASSERT_FALSE(t.Act(2, Action::kCheck, 0, now));
    ASSERT_FALSE(t.Act(1, Action::kCheck, 0, now));
  }
  ASSERT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_EQ(StackOf(t, 1), 1100);
  EXPECT_TRUE(t.SeatAt(1)->show_cards);
  EXPECT_FALSE(t.SeatAt(1)->mucked);
  EXPECT_TRUE(t.SeatAt(0)->mucked);
  EXPECT_FALSE(t.SeatAt(0)->show_cards);
  EXPECT_TRUE(t.SeatAt(0)->hand_name.empty());
}

TEST(Table, RiverBettorShowsFirst) {
  Table t(Config(2));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  // sb(0): As Ad ставит ривер, bb(1): Kc Kd отвечает. Первым открывает ставивший —
  // тузы, и ответившему королям показывать уже нечего.
  t.RigNextHand(ParseCards("As Kc Ad Kd 2c 7h 8s 3c 2d 4c Jh 5s"));
  Settle(t, now);
  ASSERT_FALSE(t.Act(1, Action::kRaise, 100, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  for (int street = 0; street < 2; ++street) {
    Settle(t, now);
    ASSERT_FALSE(t.Act(2, Action::kCheck, 0, now));
    ASSERT_FALSE(t.Act(1, Action::kCheck, 0, now));
  }
  Settle(t, now);
  ASSERT_FALSE(t.Act(2, Action::kCheck, 0, now));
  ASSERT_FALSE(t.Act(1, Action::kRaise, 100, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  ASSERT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_EQ(StackOf(t, 0), 1200);
  EXPECT_TRUE(t.SeatAt(0)->show_cards);
  EXPECT_TRUE(t.SeatAt(1)->mucked);
  EXPECT_FALSE(t.SeatAt(1)->show_cards);
}

TEST(Table, SidePots) {
  Table t(Config(3));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 300, now);
  t.Sit(P(3), 2, 1000, now);
  // Баттон 0, МБ 1 (короткий), ББ 2. Раздача с МБ: 1,2,0,1,2,0.
  // У короткого (1) — тузы, у 2 — короли, у 0 — дамы.
  t.RigNextHand(ParseCards("As Kc Qd Ad Kd Qh 2c 7h 8s 3c 2d 4c Jh 5s"));
  Settle(t, now);
  ASSERT_EQ(t.Actor(), 0);
  ASSERT_FALSE(t.Act(1, Action::kRaise, 600, now));
  ASSERT_FALSE(t.Act(2, Action::kAllIn, 0, now));  // 300 — олл-ин меньше рейза
  ASSERT_FALSE(t.Act(3, Action::kCall, 0, now));
  // Раунд закрыт: 0 и 2 уравняли 600, 1 — олл-ин.
  for (int street = 0; street < 3; ++street) {
    Settle(t, now);
    ASSERT_FALSE(t.Act(3, Action::kCheck, 0, now)) << street;
    ASSERT_FALSE(t.Act(1, Action::kCheck, 0, now)) << street;
  }
  ASSERT_EQ(t.CurrentStreet(), Street::kShowdown);
  // Основной банк 900 — тузам, побочный 600 — королям.
  EXPECT_EQ(StackOf(t, 1), 900);
  EXPECT_EQ(StackOf(t, 2), 400 + 600);
  EXPECT_EQ(StackOf(t, 0), 400);
  // Олл-ин открыт всегда; короли открывают ради побочного банка, дамам бить нечего.
  EXPECT_TRUE(t.SeatAt(1)->show_cards);
  EXPECT_TRUE(t.SeatAt(2)->show_cards);
  EXPECT_TRUE(t.SeatAt(0)->mucked);
}

TEST(Table, MinRaiseAndIncompleteAllIn) {
  Table t(Config(3));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  t.Sit(P(3), 2, 130, now);
  Settle(t, now);
  // Баттон 0 ходит первым: рейз до 30 — меньше минимального (40).
  EXPECT_TRUE(t.Act(1, Action::kRaise, 30, now).has_value());
  ASSERT_FALSE(t.Act(1, Action::kRaise, 100, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  // ББ олл-ин на 130: +30 к 100 — неполный рейз.
  ASSERT_FALSE(t.Act(3, Action::kAllIn, 0, now));
  ASSERT_EQ(t.Actor(), 0);
  const auto o = t.OptionsFor(0);
  EXPECT_FALSE(o.can_raise);  // торговля не открылась заново
  EXPECT_EQ(o.to_call, 30);
  ASSERT_FALSE(t.Act(1, Action::kCall, 0, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  Settle(t, now);
  EXPECT_EQ(t.CurrentStreet(), Street::kFlop);
}

TEST(Table, TimeoutFoldsAndSitsOut) {
  Table t(Config(2));
  auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  Settle(t, now);
  ASSERT_EQ(t.Actor(), 0);
  now += 1001ms;
  t.Tick(now);
  EXPECT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_TRUE(t.SeatAt(0)->folded);
  EXPECT_FALSE(t.SeatAt(0)->sitting_out);  // первый раз прощаем
}

TEST(Table, LeaveMidHandRefundsStack) {
  Table t(Config(3));
  const auto now = Clock::now();
  t.Sit(P(1), 0, 1000, now);
  t.Sit(P(2), 1, 1000, now);
  t.Sit(P(3), 2, 1000, now);
  t.TakeEffects();
  Settle(t, now);
  ASSERT_FALSE(t.Act(1, Action::kRaise, 100, now));
  // МБ уходит посреди раздачи, не дождавшись хода.
  EXPECT_EQ(t.Leave(2, now), 990);
  bool refunded = false;
  for (const auto& e : t.TakeEffects()) {
    if (e.kind == Effect::Kind::kRefund && e.user_id == 2 && e.amount == 990) refunded = true;
  }
  EXPECT_TRUE(refunded);
  EXPECT_EQ(t.Actor(), 2);
  ASSERT_FALSE(t.Act(3, Action::kFold, 0, now));
  EXPECT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_EQ(StackOf(t, 0), 1000 + 10 + 20);
  t.Tick(now);
  EXPECT_FALSE(t.SeatAt(1).has_value());
}

TEST(Table, ChipsAreConservedInRandomPlay) {
  Table t(Config(5));
  auto now = Clock::now();
  Chips total = 0;
  for (int i = 0; i < 5; ++i) {
    t.Sit(P(i + 1), i, 500 + 250 * i, now);
    total += 500 + 250 * i;
  }
  std::mt19937 rng(7);
  int hands_seen = 0;
  for (int step = 0; step < 40000 && hands_seen < 400; ++step) {
    Settle(t, now);
    hands_seen = static_cast<int>(t.HandNo());
    const int a = t.Actor();
    if (t.CurrentStreet() != Street::kShowdown) {
      Chips sum = t.Pot();
      for (int i = 0; i < 5; ++i) {
        if (t.SeatAt(i)) sum += t.SeatAt(i)->stack;
      }
      ASSERT_EQ(sum, total) << "step " << step;
    }
    if (a < 0) {
      // Между раздачами: докупить тех, кто вылетел.
      for (int i = 0; i < 5; ++i) {
        if (t.SeatAt(i) && t.SeatAt(i)->stack == 0 && !t.HandRunning()) {
          ASSERT_FALSE(t.TopUp(i + 1, 500, now));
          total += 500;
          ASSERT_FALSE(t.SetSittingOut(i + 1, false, now));
        }
      }
      now += 1ms;
      t.Tick(now);
      continue;
    }
    const auto o = t.OptionsFor(a);
    const std::int64_t uid = a + 1;
    const int roll = static_cast<int>(rng() % 100);
    if (roll < 15 && !o.can_check) {
      ASSERT_FALSE(t.Act(uid, Action::kFold, 0, now));
    } else if (roll < 30 && o.can_raise) {
      const Chips span = o.max_raise_to - o.min_raise_to;
      const Chips to = o.min_raise_to + (span > 0 ? static_cast<Chips>(rng() % (span + 1)) : 0);
      ASSERT_FALSE(t.Act(uid, Action::kRaise, to, now));
    } else if (roll < 33) {
      ASSERT_FALSE(t.Act(uid, Action::kAllIn, 0, now));
    } else {
      ASSERT_FALSE(t.Act(uid, Action::kCall, 0, now));
    }
  }
  EXPECT_GE(hands_seen, 100);
}

TEST(Table, BotsPlayWithHuman) {
  Table t(Config(4));
  auto now = Clock::now();
  t.Sit(P(1), 0, 50000, now);
  ASSERT_FALSE(t.AddBot({-1, "Бот", "", true}, now));
  ASSERT_FALSE(t.AddBot({-2, "Бот 2", "", true}, now));
  int hands = 0;
  for (int step = 0; step < 5000 && hands < 30; ++step) {
    now += 10ms;
    if (t.Actor() == 0) {
      const auto o = t.OptionsFor(0);
      // Человек только чекает или сбрасывает — теряет не больше блайндов.
      ASSERT_FALSE(t.Act(1, o.can_check ? Action::kCheck : Action::kFold, 0, now));
      continue;
    }
    const auto before = t.CurrentStreet();
    t.Tick(now);
    if (before != Street::kPreflop && t.CurrentStreet() == Street::kPreflop) ++hands;
    if (t.SeatAt(0) && t.SeatAt(0)->stack == 0 && !t.HandRunning()) break;
  }
  EXPECT_GE(hands, 5);
}

// ---------------------------------------------------------------------- арена

namespace {

TableConfig ArenaConfig() {
  TableConfig c = Config(3);
  c.arena = true;
  c.min_buyin = c.max_buyin = 1000;
  return c;
}

PlayerInfo A(std::int64_t id) { return {id, "A" + std::to_string(-id), "model", false, true}; }

}  // namespace

TEST(Arena, OnlyAgentsAndOnlyWhileWatched) {
  Table t(ArenaConfig());
  const auto now = Clock::now();
  EXPECT_TRUE(t.Sit(P(1), 0, 1000, now).has_value());  // людям — только смотреть
  ASSERT_FALSE(t.Sit(A(-1), 0, 1000, now));
  ASSERT_FALSE(t.Sit(A(-2), 1, 1000, now));
  Settle(t, now);
  EXPECT_EQ(t.CurrentStreet(), Street::kWaiting);  // никто не смотрит — стоим

  t.SetLive(now + 60s, now);
  Settle(t, now);
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);
  EXPECT_TRUE(t.TakeEffects().empty());  // фишки агентов мимо баланса людей

  // Пауза не рвёт раздачу, но новая не начнётся.
  t.SetPaused(true, "бюджет", now);
  ASSERT_FALSE(t.Act(t.SeatAt(t.Actor())->player.id, Action::kFold, 0, now));
  t.Tick(now);
  Settle(t, now);
  EXPECT_EQ(t.CurrentStreet(), Street::kWaiting);
  t.SetPaused(false, "", now);
  Settle(t, now);
  EXPECT_EQ(t.CurrentStreet(), Street::kPreflop);

  // Зрители ушли — после этой раздачи стол встанет.
  const auto later = now + 61s;
  ASSERT_FALSE(t.Act(t.SeatAt(t.Actor())->player.id, Action::kFold, 0, later));
  t.Tick(later);
  Settle(t, later);
  EXPECT_EQ(t.CurrentStreet(), Street::kWaiting);
}

TEST(Arena, AgentTimeoutKeepsSeatAndBustedAgentRebuys) {
  Table t(ArenaConfig());
  auto now = Clock::now();
  t.Sit(A(-1), 0, 1000, now);
  t.Sit(A(-2), 1, 1000, now);
  t.SetLive(now + 1h, now);
  Settle(t, now);
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);

  // Агент молчит — за него фолд, но из-за стола он не уходит.
  const int idle = t.Actor();
  ASSERT_EQ(idle, 0);
  now += 2s;
  t.Tick(now);
  EXPECT_FALSE(t.SeatAt(idle)->sitting_out);
  EXPECT_EQ(t.SeatAt(idle)->thought, "…не успел подумать");

  // Следующая раздача: баттон у 1, у него тузы; олл-ин и колл — 0 вылетает и докупается.
  t.RigNextHand(ParseCards("As 7c Ad 2d Ah Kc 3d 9s Jh 4c 5h 8d"));
  Settle(t, now);
  t.TakeEffects();
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);
  ASSERT_EQ(t.Actor(), 1);
  ASSERT_FALSE(t.Act(-2, Action::kAllIn, 0, now));
  ASSERT_FALSE(t.Act(-1, Action::kCall, 0, now));
  for (int i = 0; i < 10 && t.CurrentStreet() != Street::kWaiting; ++i) t.Tick(now);
  int rebuys = 0;
  Chips total = 0;
  for (const auto& e : t.TakeEffects()) {
    if (e.kind == Effect::Kind::kAgentRebuy) ++rebuys;
    if (e.kind == Effect::Kind::kAgentHand) total += e.amount;
  }
  EXPECT_EQ(total, 0);  // сколько один проиграл, столько другой выиграл
  EXPECT_EQ(rebuys, 1);
  EXPECT_EQ(StackOf(t, 0), 1000);
  EXPECT_EQ(StackOf(t, 1), 2000);
  EXPECT_FALSE(t.SeatAt(0)->sitting_out);
}

TEST(Arena, EquitiesAndGodView) {
  Table t(ArenaConfig());
  const auto now = Clock::now();
  t.Sit(A(-1), 0, 1000, now);
  t.Sit(A(-2), 1, 1000, now);
  t.SetLive(now + 1h, now);
  // Раздача с МБ (баттон один на один): МБ получает первую карту.
  t.RigNextHand(ParseCards("As Kc Ad Kd 2c 7h 8s 3c 2d 4c Jh 5s"));
  Settle(t, now);
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);
  const int sb = t.Button();
  const int bb = 1 - sb;

  auto eq = t.Equities();
  EXPECT_NEAR(eq[sb], 0.82, 0.04);  // тузы против королей
  EXPECT_NEAR(eq[sb] + eq[bb], 1.0, 1e-9);
  EXPECT_EQ(eq[2], -1.0);

  // Зритель арены видит обе руки, игрок — только свою.
  const auto god = t.Snapshot(0, now, true);
  EXPECT_EQ(god["seats"][bb]["cards"][0].As<std::string>(), "Kc");
  EXPECT_TRUE(god["seats"][sb].HasMember("equity"));
  const auto mine = t.Snapshot(t.SeatAt(sb)->player.id, now);
  EXPECT_EQ(mine["seats"][bb]["cards"][0].As<std::string>(), "xx");

  // На тёрне шансы считаются перебором: у королей два аута из 44 карт.
  ASSERT_FALSE(t.Act(t.SeatAt(sb)->player.id, Action::kAllIn, 0, now));
  ASSERT_FALSE(t.Act(t.SeatAt(bb)->player.id, Action::kCall, 0, now));
  for (int i = 0; i < 10 && t.Board().size() < 4; ++i) t.Tick(now);
  ASSERT_EQ(t.Board().size(), 4u);
  eq = t.Equities();
  EXPECT_NEAR(eq[bb], 2.0 / 44, 1e-9);
  EXPECT_NEAR(eq[sb], 42.0 / 44, 1e-9);
}

TEST(Arena, AllInRunoutWaitsBeforeAndAfterTheRiver) {
  TableConfig c = ArenaConfig();
  c.runout_pause = 1000ms;
  c.runout_river_pause = 5000ms;
  c.runout_reveal_pause = 3000ms;
  Table t(c);
  const auto now = Clock::now();
  t.Sit(A(-1), 0, 1000, now);
  t.Sit(A(-2), 1, 1000, now);
  t.SetLive(now + 1h, now);
  Settle(t, now);
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);
  ASSERT_FALSE(t.Act(t.SeatAt(t.Actor())->player.id, Action::kAllIn, 0, now));
  ASSERT_FALSE(t.Act(t.SeatAt(t.Actor())->player.id, Action::kCall, 0, now));

  // Флоп и тёрн — через обычную паузу раскрута.
  t.Tick(now + 999ms);
  EXPECT_EQ(t.Board().size(), 0u);
  t.Tick(now + 1000ms);
  EXPECT_EQ(t.Board().size(), 3u);
  t.Tick(now + 2000ms);
  EXPECT_EQ(t.Board().size(), 4u);
  // Перед ривером — дольше.
  t.Tick(now + 6999ms);
  EXPECT_EQ(t.Board().size(), 4u);
  t.Tick(now + 7000ms);
  ASSERT_EQ(t.Board().size(), 5u);
  // Ривер открыт, но вскрытие — после своей паузы.
  EXPECT_EQ(t.CurrentStreet(), Street::kRiver);
  EXPECT_EQ(t.Actor(), -1);
  t.Tick(now + 9999ms);
  EXPECT_EQ(t.CurrentStreet(), Street::kRiver);
  t.Tick(now + 10000ms);
  EXPECT_EQ(t.CurrentStreet(), Street::kShowdown);
  EXPECT_EQ(StackOf(t, 0) + StackOf(t, 1), 2000);
}

TEST(Arena, RunoutWaitsForTheBoothButNotForever) {
  TableConfig c = ArenaConfig();
  c.runout_pause = 1000ms;
  c.runout_hold_max = 3000ms;
  Table t(c);
  const auto now = Clock::now();
  t.Sit(A(-1), 0, 1000, now);
  t.Sit(A(-2), 1, 1000, now);
  t.SetLive(now + 1h, now);
  Settle(t, now);
  // Пока идёт торговля, держать нечего.
  EXPECT_FALSE(t.HoldRunout(now + 5s));
  ASSERT_FALSE(t.Act(t.SeatAt(t.Actor())->player.id, Action::kAllIn, 0, now));
  ASSERT_FALSE(t.Act(t.SeatAt(t.Actor())->player.id, Action::kCall, 0, now));

  // Комментатор договаривает — флоп ждёт его.
  EXPECT_TRUE(t.HoldRunout(now + 2500ms));
  EXPECT_FALSE(t.HoldRunout(now + 500ms));  // раньше обычной паузы не открываем
  t.Tick(now + 2499ms);
  EXPECT_EQ(t.Board().size(), 0u);
  t.Tick(now + 2500ms);
  ASSERT_EQ(t.Board().size(), 3u);
  // Но не дольше потолка: пауза 1 с и 3 с сверху.
  EXPECT_TRUE(t.HoldRunout(now + 1min));
  t.Tick(now + 6499ms);
  EXPECT_EQ(t.Board().size(), 3u);
  t.Tick(now + 6500ms);
  EXPECT_EQ(t.Board().size(), 4u);
}

TEST(Arena, EnglishTableSpeaksEnglish) {
  TableConfig c = ArenaConfig();
  c.english = true;
  Table t(c);
  const auto now = Clock::now();
  t.Sit(A(-1), 0, 1000, now);
  t.Sit(A(-2), 1, 1000, now);
  t.SetLive(now + 1h, now);
  t.RigNextHand(ParseCards("As Kc Ad Kd 2c 7h 8s 3c 2d 4c Jh 5s"));
  Settle(t, now);
  ASSERT_FALSE(t.Act(-1, Action::kRaise, 300, now));
  EXPECT_EQ(t.SeatAt(0)->last_action, "Raise to 300");
  bool seated = false;
  for (const auto& l : t.Snapshot(0, now, true)["log"]) seated |= l["text"].As<std::string>() == "A1 sits down with 1,000";
  EXPECT_TRUE(seated);
  ASSERT_FALSE(t.Act(-2, Action::kCall, 0, now));
  EXPECT_EQ(t.MadeHand(1), "");
  for (int i = 0; i < 3 && t.Board().size() < 3; ++i) t.Tick(now);
  EXPECT_EQ(t.MadeHand(1), "Pair of Kings");
  EXPECT_GT(t.StrengthFor(0), 0.8);
  EXPECT_GT(t.AddSpeech("caster", "cast", "Aces are good here.", 1200, true), 0);
  EXPECT_GT(t.AddSpeech("cohost", "cast", "Oh, that's cruel!", 900, true, {}, "shock"), 0);
  EXPECT_GT(t.AddSpeech("caster", "cast", "The river: seven of clubs!", 900, true, {}, "nervous", true), 0);
  const auto god = t.Snapshot(0, now, true);
  EXPECT_EQ(god["speech"][0]["text"].As<std::string>(), "Aces are good here.");
  EXPECT_FALSE(god["speech"][0].HasMember("emo"));
  EXPECT_FALSE(god["speech"][0].HasMember("cut"));
  EXPECT_EQ(god["speech"][1]["emo"].As<std::string>(), "shock");
  EXPECT_TRUE(god["speech"][2]["cut"].As<bool>(false));
  // Русская дорожка: свои реплики, английскому зрителю их не видно, и наоборот.
  EXPECT_GT(t.AddSpeech("caster", "cast", "Ривер: семёрка треф!", 900, true, {}, "nervous", false, "ru"), 0);
  EXPECT_EQ(t.Snapshot(0, now, true)["speech"].GetSize(), 3u);
  const auto ru = t.Snapshot(0, now, true, "ru");
  ASSERT_EQ(ru["speech"].GetSize(), 1u);
  EXPECT_EQ(ru["speech"][0]["text"].As<std::string>(), "Ривер: семёрка треф!");
  EXPECT_FALSE(t.Snapshot(-1, now).HasMember("speech"));  // агентам реплики трансляции не уходят
  bool english_log = false;
  for (const auto& l : god["log"]) english_log |= l["text"].As<std::string>() == "A1: raises to 300";
  EXPECT_TRUE(english_log);
}

namespace {

TableConfig TourConfig(int seats) {
  TableConfig c = Config(seats);
  c.arena = true;
  c.tournament = true;
  c.english = true;
  return c;
}

PlayerInfo Agent(std::int64_t id) { return {id, "A" + std::to_string(id), "", false, true}; }

}  // namespace

TEST(Table, BigBlindAnteGoesToThePot) {
  Table t(TourConfig(3));
  const auto now = Clock::now();
  t.SetBlinds(10, 20, 20);
  for (int i = 0; i < 3; ++i) ASSERT_FALSE(t.Sit(Agent(i + 1), i, 1000, now));
  t.SetLive(now + std::chrono::hours(1), now);
  Settle(t, now);
  ASSERT_EQ(t.CurrentStreet(), Street::kPreflop);
  // Баттон 0, МБ 1, ББ 2: большой блайнд платит и анте за всех.
  EXPECT_EQ(StackOf(t, 2), 1000 - 20 - 20);
  EXPECT_EQ(t.Pot(), 10 + 20 + 20);
  ASSERT_FALSE(t.Act(1, Action::kFold, 0, now));
  ASSERT_FALSE(t.Act(2, Action::kFold, 0, now));
  Settle(t, now);  // уже идёт следующая раздача — итог смотрим по записи
  const auto record = t.TakeHandRecord();
  ASSERT_TRUE(record);
  EXPECT_EQ(record->ante, 20);
  ASSERT_EQ(record->pots.size(), 1u);
  EXPECT_EQ(record->pots[0].amount, 40);  // неуравненные 10 ББ вернулись ему же
  ASSERT_EQ(record->players.size(), 3u);
  EXPECT_EQ(record->players[2].end, 1000 - 40 + 10 + 40);
  EXPECT_FALSE(t.TakeHandRecord());  // забирается один раз
}

TEST(Table, TournamentBustLeavesTheTable) {
  Table t(TourConfig(2));
  const auto now = Clock::now();
  ASSERT_FALSE(t.Sit(Agent(1), 0, 1000, now));
  ASSERT_FALSE(t.Sit(Agent(2), 1, 500, now));
  // Баттон и МБ — место 0 с тузами, против семь-двойки.
  t.RigNextHand(ParseCards("As 7c Ah 2d 5s Ks 9d 4c 6h 3h 8s Jd"));
  t.SetLive(now + std::chrono::hours(1), now);
  Settle(t, now);
  ASSERT_EQ(t.Actor(), 0);
  ASSERT_FALSE(t.Act(1, Action::kAllIn, 0, now));
  ASSERT_FALSE(t.Act(2, Action::kCall, 0, now));
  Settle(t, now);
  // Без докупки: вылетевший встал, у победителя все фишки.
  EXPECT_FALSE(t.SeatAt(1).has_value());
  EXPECT_EQ(StackOf(t, 0), 1500);
  const auto record = t.TakeHandRecord();
  ASSERT_TRUE(record);
  EXPECT_EQ(record->allin_street, "preflop");
  ASSERT_EQ(record->players.size(), 2u);
  for (const auto& p : record->players) {
    if (p.id == 2) EXPECT_EQ(p.end, 0);
    if (p.id == 1) EXPECT_GT(p.allin_equity, 0.8);
  }
  EXPECT_FALSE(record->actions.empty());
  EXPECT_EQ(t.CurrentStreet(), Street::kWaiting);  // один за столом — раздач нет
}
