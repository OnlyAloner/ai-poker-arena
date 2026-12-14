#include <map>
#include <set>

#include <userver/formats/json/serialize.hpp>
#include <userver/utest/utest.hpp>

#include "tournament.hpp"

using namespace poker;

namespace {

constexpr std::int64_t kMin = 60 * 1000;

std::vector<Tournament::Entrant> Roster(int n = 6) {
  std::vector<Tournament::Entrant> r;
  for (int i = 0; i < n; ++i) r.push_back({"p" + std::to_string(i), "Player " + std::to_string(i)});
  return r;
}

// Турнир, который уже идёт: шестеро, у каждого стек формата.
Tournament Running(Tournament::Start* start = nullptr, std::int64_t now = 1000 * kMin) {
  Tournament t;
  t.Register(Roster(), now);
  t.StartSoon(now);
  auto s = t.MaybeStart(now, true, 42);
  if (start && s) *start = *s;
  return t;
}

// Раздача по стекам «до» и «после»; победитель банка — тот, кто прибавил больше всех.
HandRecord Hand(const Tournament::Start& start, const std::map<std::string, std::pair<Chips, Chips>>& stacks,
                Chips bb = 100) {
  HandRecord r;
  r.bb = bb;
  r.sb = bb / 2;
  Chips pot = 0;
  int winner = -1;
  Chips best = 0;
  for (const auto& s : start.seats) {
    const auto it = stacks.find(s.key);
    if (it == stacks.end()) continue;
    HandRecord::Player p;
    p.key = s.key;
    p.name = s.name;
    p.seat = s.seat;
    p.start = it->second.first;
    p.end = it->second.second;
    if (p.end > p.start && p.end - p.start > best) {
      best = p.end - p.start;
      winner = p.seat;
    }
    if (p.end < p.start) pot += p.start - p.end;
    r.players.push_back(p);
  }
  r.pots.push_back({pot, {winner}, ""});
  return r;
}

}  // namespace

TEST(Tournament, LevelsGrowAndAnteStarts) {
  const Format& f = FormatFor(1);
  EXPECT_EQ(f.LevelAt(0), (Level{50, 100, 0}));
  EXPECT_EQ(f.LevelAt(1), (Level{75, 150, 0}));
  EXPECT_EQ(f.LevelAt(f.ante_from - 1).ante, 0);
  EXPECT_EQ(f.LevelAt(f.ante_from).ante, f.LevelAt(f.ante_from).bb);
  // За концом лестницы — дальше в полтора раза.
  const Level last = f.LevelAt(static_cast<int>(f.bbs.size()) - 1);
  EXPECT_EQ(f.LevelAt(static_cast<int>(f.bbs.size())).bb, last.bb * 3 / 2);
  EXPECT_NE(FormatFor(2).key, FormatFor(1).key);
}

TEST(Tournament, StartsOnScheduleOnlyWhenWatched) {
  Tournament t;
  const std::int64_t now = 1000 * kMin + 17;
  EXPECT_FALSE(t.MaybeStart(now, true, 1));  // состава ещё нет
  t.Register(Roster(), now);
  // Старт — на круглых пяти минутах и не раньше чем через две.
  EXPECT_EQ(t.StartsAt() % (5 * kMin), 0);
  EXPECT_GE(t.StartsAt(), now + 2 * kMin);
  EXPECT_FALSE(t.MaybeStart(t.StartsAt() - 1, true, 1));
  EXPECT_FALSE(t.MaybeStart(t.StartsAt(), false, 1));  // никто не смотрит — ждём
  const auto start = t.MaybeStart(t.StartsAt() + 5, true, 1);
  ASSERT_TRUE(start);
  EXPECT_TRUE(t.Running());
  ASSERT_EQ(start->seats.size(), 6u);
  std::set<int> seats;
  for (const auto& s : start->seats) {
    seats.insert(s.seat);
    EXPECT_EQ(s.stack, FormatFor(1).stack);
  }
  EXPECT_EQ(seats.size(), 6u);
  EXPECT_EQ(start->level, FormatFor(1).LevelAt(0));
  EXPECT_FALSE(t.MaybeStart(t.StartsAt() + 10, true, 1));  // второй раз не начинается
}

TEST(Tournament, EliminationsPlacesAndWinner) {
  Tournament::Start start;
  const std::int64_t now = 1000 * kMin;
  Tournament t = Running(&start, now);
  const Chips s0 = FormatFor(1).stack;

  // Двое вылетают в одной раздаче: у p1 на начало было больше — он выше.
  auto out = t.OnHand(Hand(start, {{"p0", {s0, s0 + 2 * s0 - 3000}}, {"p1", {s0 - 1000, 0}}, {"p2", {s0 - 2000, 0}}}),
                      now + kMin);
  ASSERT_EQ(out.announce.size(), 2u);
  EXPECT_NE(out.announce[0].find("Player 2 is eliminated in 6th place by Player 0"), std::string::npos);
  EXPECT_NE(out.announce[1].find("Player 1 is eliminated in 5th"), std::string::npos);
  EXPECT_FALSE(out.finished);

  out = t.OnHand(Hand(start, {{"p3", {s0, 0}}, {"p4", {s0, 2 * s0}}}), now + 2 * kMin);
  out = t.OnHand(Hand(start, {{"p5", {s0, 0}}, {"p4", {2 * s0, 3 * s0}}}), now + 3 * kMin);
  // Осталось двое — хедз-ап.
  ASSERT_FALSE(out.announce.empty());
  EXPECT_NE(out.announce.back().find("Heads-up for the title"), std::string::npos);

  out = t.OnHand(Hand(start, {{"p0", {3 * s0, 0}}, {"p4", {3 * s0, 6 * s0}}}), now + 30 * kMin);
  EXPECT_TRUE(out.finished);
  EXPECT_FALSE(t.Running());
  EXPECT_EQ(t.EventNo(), 2);
  EXPECT_NE(out.announce.back().find("Player 4 wins Event #1"), std::string::npos);
  // Перерыв не короче шести минут, старт на круглых пяти.
  EXPECT_GE(t.StartsAt(), now + 36 * kMin);
  EXPECT_EQ(t.StartsAt() % (5 * kMin), 0);

  const auto doc = t.ToJson(now + 31 * kMin);
  EXPECT_EQ(doc["phase"].As<std::string>(), "break");
  const auto& places = doc["last"]["places"];
  ASSERT_EQ(places.GetSize(), 6u);
  EXPECT_EQ(places[0]["key"].As<std::string>(), "p4");
  EXPECT_EQ(places[0]["points"].As<int>(), 10);
  EXPECT_EQ(places[1]["key"].As<std::string>(), "p0");
  EXPECT_EQ(places[4]["key"].As<std::string>(), "p1");
  EXPECT_EQ(places[5]["key"].As<std::string>(), "p2");
  EXPECT_EQ(doc["standings"][0]["key"].As<std::string>(), "p4");
  EXPECT_EQ(doc["standings"][0]["wins"].As<int>(), 1);
  // Решающая раздача попала в хайлайты последней.
  const auto& hl = doc["last"]["highlights"];
  ASSERT_GE(hl.GetSize(), 1u);
  EXPECT_TRUE(hl[hl.GetSize() - 1]["final"].As<bool>());
  EXPECT_EQ(doc["schedule"][0]["no"].As<int>(), 2);
  EXPECT_FALSE(doc["schedule"][0]["approx"].As<bool>());
  EXPECT_TRUE(doc["schedule"][1]["approx"].As<bool>());
}

TEST(Tournament, BlindsGoUpByHands) {
  Tournament::Start start;
  Tournament t = Running(&start);
  const Format& f = FormatFor(1);
  const Chips s0 = f.stack;
  std::optional<Level> up;
  for (int i = 0; i < f.hands_per_level; ++i) {
    auto out = t.OnHand(Hand(start, {{"p0", {s0, s0 + 100}}, {"p1", {s0, s0 - 100}}}), 1000 * kMin + i);
    if (i + 1 < f.hands_per_level) EXPECT_FALSE(out.blinds);
    up = out.blinds;
  }
  ASSERT_TRUE(up);
  EXPECT_EQ(*up, f.LevelAt(1));
  EXPECT_EQ(t.CurrentLevel(), f.LevelAt(1));
}

TEST(Tournament, SuckoutIsAHighlight) {
  Tournament::Start start;
  Tournament t = Running(&start);
  const Chips s0 = FormatFor(1).stack;
  HandRecord r = Hand(start, {{"p0", {s0, 2 * s0 - 2000}}, {"p1", {s0 - 2000, 0}}});
  r.allin_street = "flop";
  r.board = {ParseCard("Kh"), ParseCard("7c"), ParseCard("2d"), ParseCard("9s"), ParseCard("Ac")};
  r.pots.front().hand = "Pair of Aces";
  for (auto& p : r.players) {
    p.showed = true;
    p.allin_equity = p.key == "p0" ? 0.12 : 0.88;
  }
  t.OnHand(r, 1000 * kMin + 1);
  // Досыграть до конца, чтобы увидеть хайлайты итога.
  const std::vector<std::string> rest = {"p2", "p3", "p4", "p5"};
  Chips stack = 2 * s0 - 2000;
  for (const auto& k : rest) {
    t.OnHand(Hand(start, {{"p0", {stack, stack + s0}}, {k, {s0, 0}}}), 1000 * kMin + 2);
    stack += s0;
  }
  EXPECT_FALSE(t.Running());
  const auto doc = t.ToJson(1000 * kMin + 3);
  bool found = false;
  for (const auto& h : doc["last"]["highlights"]) found |= h["kind"].As<std::string>() == "suckout";
  EXPECT_TRUE(found);
}

TEST(Tournament, SurvivesRestartMidway) {
  Tournament::Start start;
  Tournament t = Running(&start);
  const Chips s0 = FormatFor(1).stack;
  t.OnHand(Hand(start, {{"p0", {s0, 2 * s0}}, {"p1", {s0, 0}}}), 1000 * kMin + 1);

  Tournament back;
  back.Load(t.Serialize(), 1000 * kMin + 2);
  EXPECT_TRUE(back.Running());
  const auto resume = back.Resume();
  ASSERT_TRUE(resume);
  EXPECT_EQ(resume->seats.size(), 5u);
  for (const auto& s : resume->seats) {
    EXPECT_NE(s.key, "p1");
    if (s.key == "p0") EXPECT_EQ(s.stack, 2 * s0);
  }
  const auto doc = back.ToJson(1000 * kMin + 3);
  EXPECT_EQ(doc["left"].As<int>(), 5);
  EXPECT_EQ(doc["busts"][0]["key"].As<std::string>(), "p1");
  EXPECT_EQ(doc["events"][doc["events"].GetSize() - 1]["kind"].As<std::string>(), "bust");
}

// Номер турнира с нужным форматом в круге.
std::int64_t EventWith(const std::string& key) {
  for (std::int64_t no = 1; no <= static_cast<std::int64_t>(Formats().size()); ++no) {
    if (FormatFor(no).key == key) return no;
  }
  return 0;
}

// Турнир с заданным номером и историей: грузим файл, как после перезапуска.
Tournament AtEvent(std::int64_t no, const std::vector<Tournament::Entrant>& roster, std::int64_t now,
                   const std::string& history = "[]") {
  Tournament t;
  t.Load(R"({"phase":"break","eventNo":)" + std::to_string(no) + R"(,"startAt":)" + std::to_string(now) +
             R"(,"players":[],"busts":[],"candidates":[],"events":[],"history":)" + history + "}",
         now);
  t.Register(roster, now);
  return t;
}

TEST(Tournament, FormatsMixFieldsAndMechanics) {
  std::set<int> fields;
  bool bounty = false, mystery = false;
  for (const auto& f : Formats()) {
    fields.insert(f.field);
    bounty |= f.bounty;
    mystery |= f.mystery;
    EXPECT_EQ(static_cast<int>(f.points.size()), f.field) << f.key;
    EXPECT_FALSE(f.blurb.empty()) << f.key;
  }
  EXPECT_TRUE(fields.count(2) && fields.count(6) && fields.count(10));
  EXPECT_TRUE(bounty && mystery);
  EXPECT_EQ(FormatFor(1).key, "classic");
  EXPECT_EQ(FormatByKey("nope").key, "classic");
}

TEST(Tournament, SixOfTenRotateBySittingOut) {
  const std::int64_t now = 1000 * kMin;
  // Прошлый турнир играли p0–p5: теперь первыми садятся четверо, кто сидел.
  const std::string history =
      R"([{"no":1,"format":"classic","startedMs":1,"endedMs":2,"hands":10,"places":[)"
      R"({"key":"p0","name":"A p0","place":1,"points":10},{"key":"p1","name":"A p1","place":2,"points":6},)"
      R"({"key":"p2","name":"A p2","place":3,"points":4},{"key":"p3","name":"A p3","place":4,"points":3},)"
      R"({"key":"p4","name":"A p4","place":5,"points":2},{"key":"p5","name":"A p5","place":6,"points":1}]}])";
  const std::int64_t no = EventWith("turbo");
  Tournament t = AtEvent(no, Roster(10), now, history);
  const auto start = t.MaybeStart(now + 1, true, 7);
  ASSERT_TRUE(start);
  ASSERT_EQ(start->seats.size(), 6u);
  std::set<std::string> keys;
  std::set<int> seats;
  for (const auto& s : start->seats) {
    keys.insert(s.key);
    seats.insert(s.seat);
  }
  for (const auto* k : {"p6", "p7", "p8", "p9"}) EXPECT_TRUE(keys.count(k)) << k;
  EXPECT_EQ(*seats.rbegin(), 5);  // шестеро — на местах 0–5
  const auto doc = t.ToJson(now + 2);
  EXPECT_EQ(doc["sittingOut"].GetSize(), 4u);
  EXPECT_EQ(doc["event"]["field"].As<int>(), 6);
}

TEST(Tournament, FullRingSeatsEveryone) {
  const std::int64_t now = 1000 * kMin;
  Tournament t = AtEvent(EventWith("fullring"), Roster(10), now);
  const auto start = t.MaybeStart(now + 1, true, 3);
  ASSERT_TRUE(start);
  ASSERT_EQ(start->seats.size(), 10u);
  std::set<int> seats;
  for (const auto& s : start->seats) seats.insert(s.seat);
  EXPECT_EQ(seats.size(), 10u);
  EXPECT_EQ(*seats.rbegin(), 9);
  EXPECT_EQ(t.ToJson(now + 2)["event"]["field"].As<int>(), 10);
}

TEST(Tournament, DuelIsARematchOfTheLastFinal) {
  const std::int64_t now = 1000 * kMin;
  // Прошлый финал: p3 обыграл p7 один на один. Дуэль — реванш: p7 против p3.
  const std::string history =
      R"([{"no":1,"format":"classic","startedMs":1,"endedMs":2,"hands":10,"places":[)"
      R"({"key":"p3","name":"A p3","place":1,"points":10},{"key":"p7","name":"A p7","place":2,"points":6},)"
      R"({"key":"p1","name":"A p1","place":3,"points":4}]}])";
  Tournament t = AtEvent(EventWith("duel"), Roster(10), now, history);
  const auto doc = t.ToJson(now);
  EXPECT_EQ(doc["event"]["matchup"].As<std::string>(), "rematch");
  EXPECT_NE(doc["event"]["matchupText"].As<std::string>().find("Rematch"), std::string::npos);
  const auto start = t.MaybeStart(now + 1, true, 5);
  ASSERT_TRUE(start);
  ASSERT_EQ(start->seats.size(), 2u);
  std::set<std::string> keys = {start->seats[0].key, start->seats[1].key};
  EXPECT_TRUE(keys.count("p3") && keys.count("p7"));
  std::set<int> seats = {start->seats[0].seat, start->seats[1].seat};
  EXPECT_EQ(seats, (std::set<int>{2, 5}));  // лицом к лицу
  EXPECT_TRUE(t.ToJson(now + 2)["headsUp"].As<bool>());
  // Дуэль идёт по очкам своего формата: 5 и 2.
  const Chips s0 = FormatFor(EventWith("duel")).stack;
  auto out = t.OnHand(Hand(*start, {{"p3", {s0, 2 * s0}}, {"p7", {s0, 0}}}), now + 10 * kMin);
  EXPECT_TRUE(out.finished);
  const auto last = t.ToJson(now + 11 * kMin)["last"];
  EXPECT_EQ(last["places"][0]["points"].As<int>(), 5);
  EXPECT_EQ(last["places"][1]["points"].As<int>(), 2);
  EXPECT_EQ(last["formatTitle"].As<std::string>(), "Heads-Up Duel");
}

TEST(Tournament, BountyPaysForKnockouts) {
  const std::int64_t now = 1000 * kMin;
  Tournament t = AtEvent(EventWith("bounty"), Roster(6), now);
  const auto start = t.MaybeStart(now + 1, true, 9);
  ASSERT_TRUE(start);
  const Chips s0 = FormatFor(EventWith("bounty")).stack;
  // p0 выбивает всех по очереди: к 10 очкам за победу — 5 нокаутов.
  Chips stack = s0;
  for (const auto* k : {"p1", "p2", "p3", "p4", "p5"}) {
    t.OnHand(Hand(*start, {{"p0", {stack, stack + s0}}, {k, {s0, 0}}}), now + kMin);
    stack += s0;
  }
  ASSERT_FALSE(t.Running());
  const auto last = t.ToJson(now + 2 * kMin)["last"];
  EXPECT_EQ(last["places"][0]["key"].As<std::string>(), "p0");
  EXPECT_EQ(last["places"][0]["kos"].As<int>(), 5);
  EXPECT_EQ(last["places"][0]["points"].As<int>(), 15);
  EXPECT_EQ(t.ToJson(now + 2 * kMin)["standings"][0]["kos"].As<int>(), 5);
}

TEST(Tournament, MysteryStacksAddUp) {
  const std::int64_t now = 1000 * kMin;
  Tournament t = AtEvent(EventWith("mystery"), Roster(6), now);
  const auto start = t.MaybeStart(now + 1, true, 11);
  ASSERT_TRUE(start);
  const Chips s0 = FormatFor(EventWith("mystery")).stack;
  Chips total = 0;
  std::set<Chips> stacks;
  for (const auto& s : start->seats) {
    total += s.stack;
    stacks.insert(s.stack);
  }
  EXPECT_EQ(total, 6 * s0);
  EXPECT_EQ(stacks.size(), 6u);
  EXPECT_EQ(*stacks.begin(), s0 / 2);
  EXPECT_EQ(*stacks.rbegin(), s0 * 3 / 2);
}

TEST(Tournament, OrdinalSuffixes) {
  EXPECT_EQ(Ordinal(1), "1st");
  EXPECT_EQ(Ordinal(2), "2nd");
  EXPECT_EQ(Ordinal(3), "3rd");
  EXPECT_EQ(Ordinal(4), "4th");
  EXPECT_EQ(Ordinal(11), "11th");
  EXPECT_EQ(Ordinal(22), "22nd");
}
