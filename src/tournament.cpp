#include "tournament.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <random>

#include <userver/formats/json/serialize.hpp>
#include <userver/formats/json/value_builder.hpp>

namespace poker {

namespace json = USERVER_NAMESPACE::formats::json;

namespace {

constexpr const char* kSeries = "AI Poker Night";
constexpr std::size_t kHistory = 200;         // сыгранных турниров в файле
constexpr std::size_t kHistoryHighlights = 12;  // у скольких последних хранить хайлайты
constexpr std::size_t kEvents = 40;
constexpr std::size_t kCandidates = 40;
constexpr int kHighlights = 4;                // хайлайтов на турнир, не считая решающей раздачи
constexpr std::int64_t kDayMs = 24LL * 3600 * 1000;

const std::vector<Chips> kLadder = {100, 150, 200, 300, 400, 600, 800, 1000, 1500, 2000, 3000, 4000, 6000, 8000};

std::string Money(Chips amount) {
  std::string digits = std::to_string(amount < 0 ? -amount : amount);
  std::string out;
  for (std::size_t i = 0; i < digits.size(); ++i) {
    if (i && (digits.size() - i) % 3 == 0) out += ',';
    out += digits[i];
  }
  return (amount < 0 ? "-" : "") + out;
}

std::string BlindsText(const Level& l) {
  std::string s = Money(l.sb) + "/" + Money(l.bb);
  if (l.ante > 0) s += ", ante " + Money(l.ante);
  return s;
}

json::Value LevelJson(const Level& l) {
  json::ValueBuilder b(json::Type::kObject);
  b["sb"] = l.sb;
  b["bb"] = l.bb;
  b["ante"] = l.ante;
  return b.ExtractValue();
}

json::Value CardsJson(const std::vector<Card>& cards) {
  json::ValueBuilder b(json::Type::kArray);
  for (Card c : cards) b.PushBack(CardName(c));
  return b.ExtractValue();
}

json::Value Strings(const std::vector<std::string>& list) {
  json::ValueBuilder b(json::Type::kArray);
  for (const auto& s : list) b.PushBack(s);
  return b.ExtractValue();
}

json::Value EmptyArray() { return json::ValueBuilder(json::Type::kArray).ExtractValue(); }

}  // namespace

std::string Ordinal(int n) {
  const int tens = n % 100;
  const char* suffix = "th";
  if (tens < 11 || tens > 13) {
    if (n % 10 == 1) suffix = "st";
    if (n % 10 == 2) suffix = "nd";
    if (n % 10 == 3) suffix = "rd";
  }
  return std::to_string(n) + suffix;
}

// ------------------------------------------------------------------ форматы

int Format::PointsFor(int place) const {
  return place >= 1 && place <= static_cast<int>(points.size()) ? points[place - 1] : 0;
}

Level Format::LevelAt(int level) const {
  const auto& list = bbs.empty() ? kLadder : bbs;
  Chips bb = list[std::min<std::size_t>(level, list.size() - 1)];
  for (int k = static_cast<int>(list.size()); k <= level; ++k) bb = (bb * 3 / 2 + 99) / 100 * 100;
  return {bb / 2, bb, level >= ante_from ? bb : 0};
}

const std::vector<Format>& Formats() {
  // Круг из десяти (25.09, хозяин: «иногда 1 на 1, вдесятером и прикольные
  // механики»): обычные столы на шестерых вперемешку с дуэлью, полным столом и
  // механиками. Длина под эфир: ~35–45 минут на турнир при раздаче в ~50 секунд
  // (24.09 — прикидка; сверять по длине сыгранных в data/tournament.json).
  // Дуэль и гипертурбо короче, полный стол — длиннее.
  static const std::vector<Format> formats = [] {
    const std::vector<int> six = {10, 6, 4, 3, 2, 1};
    const auto make = [&](std::string key, std::string title, Chips stack, int hpl, int ante_from, int field,
                          std::vector<int> points, std::string blurb) {
      Format f;
      f.key = std::move(key);
      f.title = std::move(title);
      f.stack = stack;
      f.hands_per_level = hpl;
      f.ante_from = ante_from;
      f.bbs = kLadder;
      f.field = field;
      f.points = std::move(points);
      f.blurb = std::move(blurb);
      return f;
    };
    const Format classic = make("classic", "Classic", 10000, 7, 4, 6, six, "Six players, a standard freezeout.");
    const Format turbo = make("turbo", "Turbo", 10000, 5, 3, 6, six, "Blinds go up every five hands.");
    const Format duel = make("duel", "Heads-Up Duel", 6000, 4, 2, 2, {5, 2},
                             "One on one: two players, nowhere to hide.");
    const Format hyper = make("hyper", "Hyper Turbo", 6000, 3, 2, 6, six,
                              "Short stacks, blinds up every three hands. Pure pressure.");
    Format mystery = make("mystery", "Mystery Stacks", 10000, 6, 4, 6, six,
                          "Starting stacks are drawn at random, from 5,000 to 15,000.");
    mystery.mystery = true;
    const Format deep = make("deep", "Deep Stack", 15000, 7, 4, 6, six, "Deep stacks: 150 big blinds to play with.");
    Format bounty = make("bounty", "Bounty Hunter", 10000, 6, 4, 6, six,
                         "Every knockout earns a bonus series point.");
    bounty.bounty = true;
    const Format ring = make("fullring", "Full Ring", 8000, 5, 2, 10, {15, 10, 7, 5, 4, 3, 2, 1, 0, 0},
                             "All ten players at one table.");
    return std::vector<Format>{classic, turbo, duel, hyper, mystery, classic, deep, bounty, duel, ring};
  }();
  return formats;
}

const Format& FormatFor(std::int64_t event_no) {
  const auto& f = Formats();
  return f[static_cast<std::size_t>((event_no - 1) % static_cast<std::int64_t>(f.size()))];
}

const Format& FormatByKey(const std::string& key) {
  for (const auto& f : Formats()) {
    if (f.key == key) return f;
  }
  return Formats().front();
}

// ----------------------------------------------------------------- турнир

Tournament::Tournament(TournamentOptions options) : options_(options) {}

void Tournament::Touch() {
  ++version_;
  dirty_ = true;
}

bool Tournament::TakeDirty() { return std::exchange(dirty_, false); }

int Tournament::Alive() const {
  int n = 0;
  for (const auto& p : players_) n += p.place == 0 ? 1 : 0;
  return n;
}

bool Tournament::Registered(const std::string& key) const {
  return std::any_of(roster_.begin(), roster_.end(), [&](const Entrant& e) { return e.key == key; });
}

Level Tournament::CurrentLevel() const { return CurrentFormat().LevelAt(level_); }

std::string Tournament::Title(std::int64_t no, const std::string& format_key) {
  return "Event #" + std::to_string(no) + " · " + FormatByKey(format_key).title;
}

std::string Tournament::Title(std::int64_t no) { return Title(no, FormatFor(no).key); }

std::int64_t Tournament::NextStartAfter(std::int64_t ms) const {
  const std::int64_t grid = std::max<std::int64_t>(options_.grid_ms, 1000);
  return (ms + grid - 1) / grid * grid;
}

std::int64_t Tournament::AverageMs() const {
  std::int64_t sum = 0;
  int n = 0;
  for (auto it = history_.rbegin(); it != history_.rend() && n < 5; ++it) {
    if (it->ended_ms > it->started_ms) {
      sum += it->ended_ms - it->started_ms;
      ++n;
    }
  }
  return n ? sum / n : 40LL * 60 * 1000;
}

void Tournament::AddEvent(std::string kind, std::string text, std::int64_t ms, json::Value data) {
  events_.push_back({++event_seq_, std::move(kind), std::move(text), ms, std::move(data)});
  while (events_.size() > kEvents) events_.pop_front();
}

void Tournament::Register(const std::vector<Entrant>& roster, std::int64_t now_ms) {
  bool same = roster.size() == roster_.size();
  for (std::size_t i = 0; same && i < roster.size(); ++i) {
    same = roster[i].key == roster_[i].key && roster[i].name == roster_[i].name;
  }
  if (same) return;
  roster_ = roster;
  if (start_at_ == 0) start_at_ = NextStartAfter(now_ms + options_.first_ms);
  if (phase_ == Phase::kBreak) Replan();
  Touch();
}

void Tournament::StartSoon(std::int64_t now_ms) {
  if (phase_ != Phase::kBreak) return;
  start_at_ = now_ms;
  Touch();
}

std::optional<Tournament::Start> Tournament::MaybeStart(std::int64_t now_ms, bool live, std::uint32_t seed) {
  if (phase_ != Phase::kBreak || roster_.size() < 2 || !live) return std::nullopt;
  if (start_at_ == 0) {
    start_at_ = NextStartAfter(now_ms + options_.first_ms);
    Touch();
  }
  if (now_ms < start_at_) return std::nullopt;

  // Состав набран в перерыве (его уже показали и обсудили); устарел — наберём заново.
  const Format& f = FormatFor(event_no_);
  const std::size_t want = std::min<std::size_t>(
      {static_cast<std::size_t>(f.field), roster_.size(), static_cast<std::size_t>(options_.max_seats)});
  bool fresh = plan_.no == event_no_ && plan_.field.size() == want;
  for (const auto& e : plan_.field) fresh = fresh && Registered(e.key);
  if (!fresh) Replan();
  const std::vector<Entrant> field = plan_.field;

  // Места за столом — жребием, как на настоящем турнире; дуэль — лицом к лицу.
  std::mt19937 rng(seed);
  std::vector<int> order = SeatsFor(static_cast<int>(field.size()));
  std::shuffle(order.begin(), order.end(), rng);
  // Стеки жребием: от половины до полутора обычного, ровной лесенкой — в сумме как у всех поровну.
  std::vector<Chips> stacks(field.size(), f.stack);
  if (f.mystery && field.size() > 1) {
    for (std::size_t i = 0; i < field.size(); ++i) {
      const double share = 0.5 + static_cast<double>(i) / static_cast<double>(field.size() - 1);
      stacks[i] = static_cast<Chips>(std::llround(static_cast<double>(f.stack) * share / 500.0)) * 500;
    }
    std::shuffle(stacks.begin(), stacks.end(), rng);
  }

  format_ = f.key;
  phase_ = Phase::kRunning;
  started_ms_ = now_ms;
  level_ = 0;
  hands_in_level_ = 0;
  hands_ = 0;
  heads_up_ = field.size() == 2;
  busts_.clear();
  candidates_.clear();
  players_.clear();
  Start start;
  start.level = f.LevelAt(0);
  json::ValueBuilder stacks_json(json::Type::kObject);
  json::ValueBuilder keys(json::Type::kArray);
  for (std::size_t i = 0; i < field.size(); ++i) {
    players_.push_back({field[i].key, field[i].name, order[i], stacks[i], 0, 0, stacks[i]});
    start.seats.push_back({field[i].key, field[i].name, order[i], stacks[i]});
    stacks_json[field[i].key] = stacks[i];
    keys.PushBack(field[i].key);
  }
  start.button = order[std::uniform_int_distribution<std::size_t>(0, field.size() - 1)(rng)];
  button_ = start.button;

  json::ValueBuilder data(json::Type::kObject);
  data["no"] = event_no_;
  data["title"] = Title(event_no_, format_);
  data["format"] = f.key;
  data["formatTitle"] = f.title;
  data["blurb"] = f.blurb;
  data["field"] = static_cast<std::int64_t>(field.size());
  data["bounty"] = f.bounty;
  data["mystery"] = f.mystery;
  data["stack"] = f.stack;
  data["stacks"] = stacks_json.ExtractValue();
  data["keys"] = keys.ExtractValue();
  data["level"] = LevelJson(start.level);
  data["handsPerLevel"] = f.hands_per_level;
  if (!plan_.matchup.empty()) {
    data["matchup"] = plan_.matchup;
    data["matchupText"] = plan_.matchup_text;
  }
  json::ValueBuilder out(json::Type::kArray);
  for (const auto& e : roster_) {
    if (std::none_of(field.begin(), field.end(), [&](const Entrant& x) { return x.key == e.key; })) out.PushBack(e.key);
  }
  data["sittingOut"] = out.ExtractValue();
  std::string line = Title(event_no_, format_) + " is under way: " + std::to_string(field.size()) + " players, ";
  line += f.mystery ? "stacks drawn at random" : Money(f.stack) + " chips each";
  line += ", blinds " + BlindsText(start.level);
  AddEvent("start", line, now_ms, data.ExtractValue());
  Touch();
  return start;
}

std::vector<int> Tournament::SeatsFor(int field) const {
  // Меньше семи — на местах стола на шестерых (0–5, так их и рисует /tv), больше — подряд.
  static const std::vector<std::vector<int>> kSmall = {
      {}, {0}, {5, 2}, {1, 3, 5}, {0, 1, 3, 4}, {0, 1, 2, 3, 4}, {0, 1, 2, 3, 4, 5}};
  if (field >= 0 && field < static_cast<int>(kSmall.size())) return kSmall[field];
  std::vector<int> seats(std::min(field, options_.max_seats));
  std::iota(seats.begin(), seats.end(), 0);
  return seats;
}

std::vector<Tournament::Row> Tournament::Rows(std::int64_t since_ms) const {
  std::map<std::string, Row> rows;
  for (const auto& r : history_) {
    if (r.ended_ms < since_ms) continue;
    for (const auto& p : r.places) {
      auto& row = rows[p.key];
      row.key = p.key;
      row.name = p.name;
      ++row.events;
      row.points += p.points;
      row.place_sum += p.place;
      row.kos += p.kos;
      row.best = row.best ? std::min(row.best, p.place) : p.place;
      row.last_event = std::max(row.last_event, r.no);
      if (p.place == 1) {
        ++row.wins;
        row.last_win = std::max(row.last_win, r.no);
      }
      if (p.place <= 2) ++row.top2;
    }
  }
  std::vector<Row> sorted;
  for (auto& [_, row] : rows) sorted.push_back(row);
  std::sort(sorted.begin(), sorted.end(), [](const Row& a, const Row& b) {
    if (a.points != b.points) return a.points > b.points;
    if (a.wins != b.wins) return a.wins > b.wins;
    return a.last_win > b.last_win;
  });
  return sorted;
}

Tournament::Plan Tournament::MakePlan() const {
  Plan plan;
  plan.no = event_no_;
  const Format& f = FormatFor(event_no_);
  const std::size_t want = std::min<std::size_t>(
      {static_cast<std::size_t>(f.field), roster_.size(), static_cast<std::size_t>(options_.max_seats)});
  if (roster_.size() <= want) {
    plan.field = roster_;
    return plan;
  }
  const auto entrant = [&](const std::string& key) -> const Entrant* {
    for (const auto& e : roster_) {
      if (e.key == key) return &e;
    }
    return nullptr;
  };
  const auto short_name = [](const std::string& name) {
    const auto space = name.rfind(' ');
    return space == std::string::npos ? name : name.substr(space + 1);
  };

  if (want == 2) {
    // Дуэль: реванш прошлого финала или бой первого и второго в серии — по очереди;
    // та же пара, что в прошлой дуэли, — берём другой повод.
    struct Option {
      std::string kind, a, b, text;
    };
    std::vector<Option> options;
    for (auto it = history_.rbegin(); it != history_.rend(); ++it) {
      if (it->format == "duel" || it->places.size() < 3) continue;
      const Entrant* champ = entrant(it->places[0].key);
      const Entrant* second = entrant(it->places[1].key);
      if (champ && second) {
        options.push_back({"rematch", second->key, champ->key,
                           "Rematch: " + short_name(second->name) + " lost the heads-up for Event #" +
                               std::to_string(it->no) + " to " + short_name(champ->name) +
                               " and gets another shot."});
      }
      break;
    }
    std::vector<const Entrant*> top;
    for (const auto& row : Rows(0)) {
      if (const Entrant* e = entrant(row.key)) top.push_back(e);
      if (top.size() == 2) break;
    }
    if (top.size() == 2) {
      options.push_back({"title", top[1]->key, top[0]->key,
                         "Title fight: series leader " + short_name(top[0]->name) + " against number two " +
                             short_name(top[1]->name) + "."});
    }
    int duels = 0;
    std::string last_a, last_b;
    for (const auto& r : history_) {
      if (r.format != "duel" || r.places.size() != 2) continue;
      ++duels;
      last_a = r.places[0].key;
      last_b = r.places[1].key;
    }
    if (options.size() == 2 && duels % 2 == 1) std::swap(options[0], options[1]);
    const auto same = [&](const Option& o) {
      return (o.a == last_a && o.b == last_b) || (o.a == last_b && o.b == last_a);
    };
    for (const auto& o : options) {
      if (same(o) || o.a == o.b) continue;
      plan.field = {*entrant(o.a), *entrant(o.b)};
      plan.matchup = o.kind;
      plan.matchup_text = o.text;
      return plan;
    }
  }

  // Кто дольше сидел без игры, тот и садится; равные — жребием от номера турнира.
  std::map<std::string, std::int64_t> last;
  std::map<std::string, int> played;
  for (const auto& r : history_) {
    for (const auto& p : r.places) {
      last[p.key] = std::max(last[p.key], r.no);
      ++played[p.key];
    }
  }
  std::vector<Entrant> pool = roster_;
  std::mt19937 rng(static_cast<std::uint32_t>(event_no_ * 7919 + 17));
  std::shuffle(pool.begin(), pool.end(), rng);
  std::stable_sort(pool.begin(), pool.end(), [&](const Entrant& a, const Entrant& b) {
    if (last[a.key] != last[b.key]) return last[a.key] < last[b.key];
    return played[a.key] < played[b.key];
  });
  pool.resize(want);
  // На экране — в порядке состава, а не жребия.
  for (const auto& e : roster_) {
    if (std::any_of(pool.begin(), pool.end(), [&](const Entrant& x) { return x.key == e.key; })) {
      plan.field.push_back(e);
    }
  }
  if (want == 2) {
    plan.matchup = "fresh";
    plan.matchup_text = "Duel: " + short_name(plan.field[0].name) + " against " + short_name(plan.field[1].name) +
                        ", the two who have waited longest for a seat.";
  }
  return plan;
}

void Tournament::Replan() { plan_ = MakePlan(); }

std::optional<Tournament::Start> Tournament::Resume() const {
  if (phase_ != Phase::kRunning) return std::nullopt;
  Start start;
  start.level = CurrentLevel();
  start.button = button_;
  for (const auto& p : players_) {
    if (p.place == 0 && p.stack > 0) start.seats.push_back({p.key, p.name, p.seat, p.stack});
  }
  if (start.seats.empty()) return std::nullopt;
  return start;
}

// ------------------------------------------------------------------ раздача

Tournament::Outcome Tournament::OnHand(const HandRecord& record, std::int64_t now_ms) {
  Outcome out;
  if (phase_ != Phase::kRunning) return out;
  const Format& f = CurrentFormat();
  ++hands_;
  ++hands_in_level_;
  if (record.button >= 0) button_ = record.button;
  const int alive_before = Alive();

  auto find = [&](const std::string& key) -> Player* {
    for (auto& p : players_) {
      if (p.key == key) return &p;
    }
    return nullptr;
  };

  // Стеки и вылеты.
  std::vector<const HandRecord::Player*> busted;
  for (const auto& rp : record.players) {
    Player* p = find(rp.key);
    if (!p || p->place) continue;
    p->stack = rp.end;
    if (rp.end <= 0) busted.push_back(&rp);
  }
  // Кто выбил: у кого больше всех прибыло за раздачу.
  std::string by;
  std::string by_name;
  Chips best_gain = 0;
  for (const auto& rp : record.players) {
    if (rp.end - rp.start > best_gain && rp.end > 0) {
      best_gain = rp.end - rp.start;
      by = rp.key;
      by_name = rp.name;
    }
  }
  // Вылетели разом — выше тот, у кого на начало раздачи было больше.
  std::sort(busted.begin(), busted.end(), [](const auto* a, const auto* b) {
    return a->start != b->start ? a->start < b->start : a->seat < b->seat;
  });
  int place = alive_before;
  std::vector<std::string> busted_keys;
  Player* hunter = by.empty() ? nullptr : find(by);
  for (const auto* rp : busted) {
    Player* p = find(rp->key);
    p->place = place;
    p->stack = 0;
    if (hunter && hunter != p) ++hunter->kos;
    // Охота за головами: у вылетевшего к очкам за место — его нокауты.
    busts_.push_back({p->key, p->name, place, f.PointsFor(place) + (f.bounty ? p->kos : 0), hands_, by, p->kos});
    busted_keys.push_back(p->key);
    json::ValueBuilder data(json::Type::kObject);
    data["key"] = p->key;
    data["name"] = p->name;
    data["place"] = place;
    data["by"] = by;
    data["byName"] = by_name;
    data["hand"] = hands_;
    data["left"] = place - 1;
    data["cards"] = CardsJson(rp->hole);
    data["handName"] = rp->hand_name;
    data["points"] = busts_.back().points;
    if (f.bounty && hunter) {
      data["bounty"] = true;
      data["byKos"] = hunter->kos;
    }
    std::string line = p->name + " is eliminated in " + Ordinal(place) + " place";
    if (!by_name.empty()) line += " by " + by_name;
    if (f.bounty && hunter) line += ", who collects the bounty";
    out.announce.push_back(line);
    AddEvent("bust", line, now_ms, data.ExtractValue());
    --place;
  }

  const int alive = Alive();
  Consider(record, busted_keys, alive <= 1);

  if (alive <= 1) {
    Finish(record, now_ms, out);
    Touch();
    return out;
  }
  if (alive == 2 && !heads_up_) {
    heads_up_ = true;
    std::vector<std::string> names;
    json::ValueBuilder data(json::Type::kObject);
    json::ValueBuilder keys(json::Type::kArray);
    for (const auto& p : players_) {
      if (p.place == 0) {
        names.push_back(p.name);
        keys.PushBack(p.key);
      }
    }
    data["keys"] = std::move(keys);
    const std::string line = "Heads-up for the title: " + names[0] + " vs " + names[1];
    out.announce.push_back(line);
    AddEvent("headsup", line, now_ms, data.ExtractValue());
  }
  if (hands_in_level_ >= f.hands_per_level) {
    ++level_;
    hands_in_level_ = 0;
    const Level next = f.LevelAt(level_);
    out.blinds = next;
    json::ValueBuilder data(json::Type::kObject);
    data["level"] = level_ + 1;
    data["blinds"] = LevelJson(next);
    data["anteStarts"] = level_ == f.ante_from;
    const std::string line = "Level " + std::to_string(level_ + 1) + ": blinds " + BlindsText(next);
    out.announce.push_back(line);
    AddEvent("level", line, now_ms, data.ExtractValue());
  }
  Touch();
  return out;
}

void Tournament::Finish(const HandRecord& record, std::int64_t now_ms, Outcome& out) {
  Player* winner = nullptr;
  for (auto& p : players_) {
    if (p.place == 0) winner = &p;
  }
  const Format& f = CurrentFormat();
  Result r;
  r.no = event_no_;
  r.format = f.key;
  r.started_ms = started_ms_;
  r.ended_ms = now_ms;
  r.hands = hands_;
  if (winner) {
    winner->place = 1;
    Chips total = 0;
    for (const auto& p : players_) total += p.stack;
    winner->stack = total;
    r.places.push_back(
        {winner->key, winner->name, 1, f.PointsFor(1) + (f.bounty ? winner->kos : 0), hands_, "", winner->kos});
  }
  for (auto it = busts_.rbegin(); it != busts_.rend(); ++it) r.places.push_back(*it);

  // Хайлайты: лучшие по очкам, по порядку раздач, и решающая раздача в конце.
  std::vector<Candidate> picked = candidates_;
  std::sort(picked.begin(), picked.end(), [](const auto& a, const auto& b) { return a.score > b.score; });
  const auto final_it = std::find_if(picked.begin(), picked.end(), [&](const auto& c) { return c.hand == hands_; });
  std::optional<Candidate> final_hand;
  if (final_it != picked.end()) {
    final_hand = *final_it;
    picked.erase(final_it);
  }
  if (picked.size() > kHighlights) picked.resize(kHighlights);
  std::sort(picked.begin(), picked.end(), [](const auto& a, const auto& b) { return a.hand < b.hand; });
  if (final_hand) picked.push_back(*final_hand);
  json::ValueBuilder highlights(json::Type::kArray);
  for (const auto& c : picked) highlights.PushBack(c.json);
  r.highlights = highlights.ExtractValue();

  history_.push_back(r);
  while (history_.size() > kHistory) history_.pop_front();
  for (std::size_t i = 0; i + kHistoryHighlights < history_.size(); ++i) history_[i].highlights = EmptyArray();

  const std::string title = Title(event_no_, format_);
  if (winner) {
    const std::string line = winner->name + " wins " + title + "!";
    out.announce.push_back(line);
    json::ValueBuilder data(json::Type::kObject);
    data["key"] = winner->key;
    data["name"] = winner->name;
    data["no"] = event_no_;
    data["title"] = title;
    data["hands"] = hands_;
    data["kos"] = winner->kos;
    data["points"] = r.places.front().points;
    AddEvent("winner", line, now_ms, data.ExtractValue());
  }
  (void)record;
  out.finished = true;
  phase_ = Phase::kBreak;
  ++event_no_;
  start_at_ = NextStartAfter(now_ms + options_.break_ms);
  candidates_.clear();
  Replan();  // состав следующего — сразу: его покажут и обсудят в перерыве
}

// ---------------------------------------------------------------- хайлайты

void Tournament::Consider(const HandRecord& record, const std::vector<std::string>& busted, bool deciding) {
  if (record.players.empty() || record.bb <= 0) return;
  Chips pot = 0;
  for (const auto& p : record.pots) pot += p.amount;
  const double pot_bb = static_cast<double>(pot) / static_cast<double>(record.bb);

  const HandRecord::Player* winner = nullptr;
  if (!record.pots.empty() && !record.pots.front().winners.empty()) {
    const int seat = record.pots.front().winners.front();
    for (const auto& p : record.players) {
      if (p.seat == seat) winner = &p;
    }
  }
  // Главный проигравший — кто больше всех потерял.
  const HandRecord::Player* loser = nullptr;
  for (const auto& p : record.players) {
    if (winner && p.seat == winner->seat) continue;
    if (!loser || p.end - p.start < loser->end - loser->start) loser = &p;
  }
  if (!winner) return;
  const bool showdown = !record.pots.front().hand.empty();
  // Сбросил молча — всё равно дошёл до вскрытия, а зритель его карты видит.
  const bool loser_seen = loser && (loser->showed || loser->mucked);

  std::string kind;
  int score = static_cast<int>(std::min(pot_bb, 100.0));
  if (!record.allin_street.empty() && winner->allin_equity >= 0 && winner->allin_equity < 0.35 && loser &&
      loser->allin_equity > 0.5) {
    kind = "suckout";
    score += 45 + static_cast<int>((0.35 - winner->allin_equity) * 100);
  } else if (showdown && loser_seen && loser->category >= static_cast<int>(Category::kTrips) &&
             winner->category > loser->category && pot_bb >= 20) {
    kind = "cooler";
    score += 30;
  } else if (!showdown && pot_bb >= 12 && record.board.size() >= 3 &&
             winner->category == static_cast<int>(Category::kHighCard)) {
    kind = "bluff";
    score += 30;
  } else if (showdown && loser_seen && winner->category <= static_cast<int>(Category::kPair) &&
             loser->category == static_cast<int>(Category::kHighCard) && pot_bb >= 15) {
    kind = "herocall";
    score += 30;
  } else if (!busted.empty()) {
    kind = "knockout";
  } else if (pot_bb >= 25) {
    kind = "bigpot";
  }
  if (!busted.empty()) score += 25;
  if (deciding) {
    kind = kind.empty() || kind == "knockout" ? "final" : kind;
    score += 1000;
  }
  if (kind.empty()) return;

  json::ValueBuilder h(json::Type::kObject);
  h["kind"] = kind;
  h["hand"] = hands_;
  h["final"] = deciding;
  h["level"] = level_ + 1;
  h["sb"] = record.sb;
  h["bb"] = record.bb;
  h["ante"] = record.ante;
  h["pot"] = pot;
  h["potBb"] = std::round(pot_bb * 10) / 10;
  h["board"] = CardsJson(record.board);
  h["allinStreet"] = record.allin_street;
  h["winner"] = winner->key;
  h["winnerName"] = winner->name;
  h["loser"] = loser ? loser->key : "";
  h["loserName"] = loser ? loser->name : "";
  h["handName"] = record.pots.front().hand;
  h["busted"] = Strings(busted);
  json::ValueBuilder players(json::Type::kArray);
  for (const auto& p : record.players) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = p.key;
    v["name"] = p.name;
    v["cards"] = CardsJson(p.hole);
    v["start"] = p.start;
    v["end"] = p.end;
    v["folded"] = p.folded;
    v["showed"] = p.showed;
    if (p.mucked) v["mucked"] = true;
    v["handName"] = p.hand_name;
    if (p.allin_equity >= 0) v["equity"] = std::round(p.allin_equity * 1000) / 1000;
    players.PushBack(std::move(v));
  }
  h["players"] = std::move(players);
  std::vector<std::string> actions(record.actions.begin(), record.actions.end());
  if (actions.size() > 30) actions.erase(actions.begin(), actions.end() - 30);
  h["actions"] = Strings(actions);
  h["score"] = score;

  candidates_.push_back({score, hands_, h.ExtractValue()});
  if (candidates_.size() > kCandidates) {
    // Выкидываем самый слабый, но не решающий.
    auto weakest = std::min_element(candidates_.begin(), candidates_.end(),
                                    [](const auto& a, const auto& b) { return a.score < b.score; });
    candidates_.erase(weakest);
  }
}

// ------------------------------------------------------------------ снимок

json::Value Tournament::ResultJson(const Result& r, bool full) const {
  json::ValueBuilder b(json::Type::kObject);
  b["no"] = r.no;
  b["title"] = Title(r.no, r.format);
  b["format"] = r.format;
  b["formatTitle"] = FormatByKey(r.format).title;
  b["field"] = static_cast<std::int64_t>(r.places.size());
  b["startedAt"] = r.started_ms;
  b["endedAt"] = r.ended_ms;
  b["hands"] = r.hands;
  json::ValueBuilder places(json::Type::kArray);
  for (const auto& p : r.places) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = p.key;
    v["name"] = p.name;
    v["place"] = p.place;
    v["points"] = p.points;
    v["hand"] = p.hand;
    v["by"] = p.by;
    v["kos"] = p.kos;
    places.PushBack(std::move(v));
  }
  b["places"] = std::move(places);
  if (!r.places.empty()) {
    b["winner"] = r.places.front().key;
    b["winnerName"] = r.places.front().name;
  }
  if (full) b["highlights"] = r.highlights.IsArray() ? r.highlights : EmptyArray();
  return b.ExtractValue();
}

json::Value Tournament::Standings(std::int64_t since_ms) const {
  json::ValueBuilder list(json::Type::kArray);
  for (const auto& row : Rows(since_ms)) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = row.key;
    v["name"] = row.name;
    v["events"] = row.events;
    v["wins"] = row.wins;
    v["top2"] = row.top2;
    v["points"] = row.points;
    v["best"] = row.best;
    v["kos"] = row.kos;
    v["lastEvent"] = row.last_event;
    v["avgPlace"] = row.events ? std::round(10.0 * row.place_sum / row.events) / 10 : 0.0;
    list.PushBack(std::move(v));
  }
  return list.ExtractValue();
}

json::Value Tournament::ToJson(std::int64_t now_ms) const {
  json::ValueBuilder b(json::Type::kObject);
  const Format& f = CurrentFormat();
  b["series"] = kSeries;
  b["now"] = now_ms;
  b["phase"] = phase_ == Phase::kRunning ? "running" : "break";

  // Идущий турнир — его формат; в перерыве — ближайшего.
  const Format& ef = phase_ == Phase::kRunning ? f : FormatFor(event_no_);
  json::ValueBuilder event(json::Type::kObject);
  event["no"] = event_no_;
  event["title"] = Title(event_no_, ef.key);
  event["format"] = ef.key;
  event["formatTitle"] = ef.title;
  event["stack"] = ef.stack;
  event["handsPerLevel"] = ef.hands_per_level;
  event["blurb"] = ef.blurb;
  event["bounty"] = ef.bounty;
  event["mystery"] = ef.mystery;
  event["field"] = static_cast<std::int64_t>(
      phase_ == Phase::kRunning ? players_.size()
                                : std::min<std::size_t>(ef.field, std::max<std::size_t>(roster_.size(), 2)));
  if (plan_.no == event_no_) {
    json::ValueBuilder lineup(json::Type::kArray);
    for (const auto& e : plan_.field) lineup.PushBack(e.key);
    event["lineup"] = lineup.ExtractValue();
    if (!plan_.matchup.empty()) {
      event["matchup"] = plan_.matchup;
      event["matchupText"] = plan_.matchup_text;
    }
  }
  if (phase_ == Phase::kRunning) event["startedAt"] = started_ms_;
  b["event"] = std::move(event);

  if (phase_ == Phase::kRunning) {
    const Level cur = f.LevelAt(level_);
    json::ValueBuilder level(LevelJson(cur));
    level["n"] = level_ + 1;
    level["handsLeft"] = f.hands_per_level - hands_in_level_;
    level["next"] = LevelJson(f.LevelAt(level_ + 1));
    b["level"] = std::move(level);
    b["hand"] = hands_;
    b["entrants"] = static_cast<std::int64_t>(players_.size());
    b["left"] = Alive();
    b["headsUp"] = heads_up_;
    json::ValueBuilder players(json::Type::kArray);
    for (const auto& p : players_) {
      json::ValueBuilder v(json::Type::kObject);
      v["key"] = p.key;
      v["name"] = p.name;
      v["seat"] = p.seat;
      v["stack"] = p.stack;
      v["place"] = p.place;
      v["kos"] = p.kos;
      v["start"] = p.start;
      players.PushBack(std::move(v));
    }
    b["players"] = std::move(players);
    json::ValueBuilder out(json::Type::kArray);
    for (const auto& e : roster_) {
      if (std::none_of(players_.begin(), players_.end(), [&](const Player& p) { return p.key == e.key; })) {
        out.PushBack(e.key);
      }
    }
    b["sittingOut"] = out.ExtractValue();
  } else {
    b["startsAt"] = start_at_;
  }
  json::ValueBuilder busts(json::Type::kArray);
  for (const auto& p : busts_) {
    if (phase_ != Phase::kRunning) break;
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = p.key;
    v["name"] = p.name;
    v["place"] = p.place;
    v["hand"] = p.hand;
    v["by"] = p.by;
    v["kos"] = p.kos;
    busts.PushBack(std::move(v));
  }
  b["busts"] = std::move(busts);

  // Расписание: ближайший — точно, дальше — прикидкой по длине прошлых турниров.
  json::ValueBuilder schedule(json::Type::kArray);
  std::int64_t at = phase_ == Phase::kRunning
                        ? NextStartAfter(std::max(now_ms, started_ms_ + AverageMs()) + options_.break_ms)
                        : start_at_;
  for (int k = 0; k < 4; ++k) {
    const std::int64_t no = event_no_ + (phase_ == Phase::kRunning ? 1 : 0) + k;
    const Format& nf = FormatFor(no);
    json::ValueBuilder v(json::Type::kObject);
    v["no"] = no;
    v["title"] = Title(no);
    v["format"] = nf.key;
    v["formatTitle"] = nf.title;
    v["stack"] = nf.stack;
    v["handsPerLevel"] = nf.hands_per_level;
    v["field"] = static_cast<std::int64_t>(std::min<std::size_t>(nf.field, std::max<std::size_t>(roster_.size(), 2)));
    v["blurb"] = nf.blurb;
    v["bounty"] = nf.bounty;
    v["mystery"] = nf.mystery;
    if (plan_.no == no) {
      json::ValueBuilder lineup(json::Type::kArray);
      for (const auto& e : plan_.field) lineup.PushBack(e.key);
      v["lineup"] = lineup.ExtractValue();
      if (!plan_.matchup_text.empty()) v["matchupText"] = plan_.matchup_text;
    }
    v["at"] = at;
    v["approx"] = !(phase_ == Phase::kBreak && k == 0);
    schedule.PushBack(std::move(v));
    at = NextStartAfter(at + AverageMs() + options_.break_ms);
  }
  b["schedule"] = std::move(schedule);

  // Структура ближайшего (или идущего) турнира.
  const Format& sf = ef;
  json::ValueBuilder structure(json::Type::kArray);
  for (int l = 0; l < 10; ++l) {
    json::ValueBuilder v(LevelJson(sf.LevelAt(l)));
    v["n"] = l + 1;
    structure.PushBack(std::move(v));
  }
  b["structure"] = std::move(structure);

  if (!history_.empty()) b["last"] = ResultJson(history_.back(), true);
  json::ValueBuilder history(json::Type::kArray);
  int shown = 0;
  for (auto it = history_.rbegin(); it != history_.rend() && shown < 8; ++it, ++shown) {
    history.PushBack(ResultJson(*it, false));
  }
  b["history"] = std::move(history);
  b["played"] = static_cast<std::int64_t>(history_.empty() ? 0 : history_.back().no);
  b["standings"] = Standings(0);
  b["today"] = Standings(now_ms - now_ms % kDayMs);

  // Гонка серии: очки лидеров нарастающим итогом после каждого из последних
  // турниров — график на экране перерыва, о нём говорит Kara.
  {
    const auto rows = Rows(0);
    const std::size_t top = std::min<std::size_t>(rows.size(), 6);
    const std::size_t span = std::min<std::size_t>(history_.size(), 12);
    std::map<std::string, int> total;
    std::map<std::string, std::vector<int>> lines;
    json::ValueBuilder nos(json::Type::kArray);
    for (std::size_t i = 0; i < history_.size(); ++i) {
      for (const auto& p : history_[i].places) total[p.key] += p.points;
      if (i + span < history_.size()) continue;
      nos.PushBack(history_[i].no);
      for (std::size_t k = 0; k < top; ++k) lines[rows[k].key].push_back(total[rows[k].key]);
    }
    json::ValueBuilder race(json::Type::kObject);
    race["events"] = nos.ExtractValue();
    json::ValueBuilder list(json::Type::kArray);
    for (std::size_t k = 0; k < top; ++k) {
      json::ValueBuilder v(json::Type::kObject);
      v["key"] = rows[k].key;
      v["name"] = rows[k].name;
      json::ValueBuilder pts(json::Type::kArray);
      for (int x : lines[rows[k].key]) pts.PushBack(x);
      v["points"] = pts.ExtractValue();
      list.PushBack(std::move(v));
    }
    race["lines"] = list.ExtractValue();
    b["race"] = race.ExtractValue();
  }

  json::ValueBuilder events(json::Type::kArray);
  for (const auto& e : events_) {
    json::ValueBuilder v(json::Type::kObject);
    v["id"] = e.id;
    v["kind"] = e.kind;
    v["text"] = e.text;
    v["ms"] = e.ms;
    if (!e.data.IsMissing() && !e.data.IsNull()) v["data"] = e.data;
    events.PushBack(std::move(v));
  }
  b["events"] = std::move(events);
  return b.ExtractValue();
}

// ------------------------------------------------------------- сохранение

std::string Tournament::Serialize() const {
  json::ValueBuilder b(json::Type::kObject);
  b["phase"] = phase_ == Phase::kRunning ? "running" : "break";
  b["eventNo"] = event_no_;
  b["format"] = format_;
  b["startAt"] = start_at_;
  b["startedMs"] = started_ms_;
  b["level"] = level_;
  b["handsInLevel"] = hands_in_level_;
  b["hands"] = hands_;
  b["button"] = button_;
  b["headsUp"] = heads_up_;
  b["eventSeq"] = event_seq_;
  json::ValueBuilder players(json::Type::kArray);
  for (const auto& p : players_) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = p.key;
    v["name"] = p.name;
    v["seat"] = p.seat;
    v["stack"] = p.stack;
    v["place"] = p.place;
    v["kos"] = p.kos;
    v["start"] = p.start;
    players.PushBack(std::move(v));
  }
  b["players"] = std::move(players);
  json::ValueBuilder plan(json::Type::kObject);
  plan["no"] = plan_.no;
  json::ValueBuilder plan_field(json::Type::kArray);
  for (const auto& e : plan_.field) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = e.key;
    v["name"] = e.name;
    plan_field.PushBack(std::move(v));
  }
  plan["field"] = std::move(plan_field);
  plan["matchup"] = plan_.matchup;
  plan["matchupText"] = plan_.matchup_text;
  b["plan"] = std::move(plan);
  const auto places = [](const std::vector<Place>& list) {
    json::ValueBuilder out(json::Type::kArray);
    for (const auto& p : list) {
      json::ValueBuilder v(json::Type::kObject);
      v["key"] = p.key;
      v["name"] = p.name;
      v["place"] = p.place;
      v["points"] = p.points;
      v["hand"] = p.hand;
      v["by"] = p.by;
      v["kos"] = p.kos;
      out.PushBack(std::move(v));
    }
    return out.ExtractValue();
  };
  b["busts"] = places(busts_);
  json::ValueBuilder candidates(json::Type::kArray);
  for (const auto& c : candidates_) {
    json::ValueBuilder v(json::Type::kObject);
    v["score"] = c.score;
    v["hand"] = c.hand;
    v["json"] = c.json;
    candidates.PushBack(std::move(v));
  }
  b["candidates"] = std::move(candidates);
  json::ValueBuilder history(json::Type::kArray);
  for (const auto& r : history_) {
    json::ValueBuilder v(json::Type::kObject);
    v["no"] = r.no;
    v["format"] = r.format;
    v["startedMs"] = r.started_ms;
    v["endedMs"] = r.ended_ms;
    v["hands"] = r.hands;
    v["places"] = places(r.places);
    v["highlights"] = r.highlights.IsArray() ? r.highlights : EmptyArray();
    history.PushBack(std::move(v));
  }
  b["history"] = std::move(history);
  json::ValueBuilder events(json::Type::kArray);
  for (const auto& e : events_) {
    json::ValueBuilder v(json::Type::kObject);
    v["id"] = e.id;
    v["kind"] = e.kind;
    v["text"] = e.text;
    v["ms"] = e.ms;
    if (!e.data.IsMissing() && !e.data.IsNull()) v["data"] = e.data;
    events.PushBack(std::move(v));
  }
  b["events"] = std::move(events);
  return json::ToString(b.ExtractValue());
}

void Tournament::Load(const std::string& contents, std::int64_t now_ms) {
  if (contents.empty()) return;
  const auto doc = json::FromString(contents);
  phase_ = doc["phase"].As<std::string>("break") == "running" ? Phase::kRunning : Phase::kBreak;
  event_no_ = std::max<std::int64_t>(1, doc["eventNo"].As<std::int64_t>(1));
  // До 25.09 ключа формата в файле не было, а по кругу шли только обычные столы на шестерых.
  format_ = doc["format"].As<std::string>(phase_ == Phase::kRunning ? "classic" : "");
  start_at_ = doc["startAt"].As<std::int64_t>(0);
  started_ms_ = doc["startedMs"].As<std::int64_t>(0);
  level_ = doc["level"].As<int>(0);
  hands_in_level_ = doc["handsInLevel"].As<int>(0);
  hands_ = doc["hands"].As<std::int64_t>(0);
  button_ = doc["button"].As<int>(-1);
  heads_up_ = doc["headsUp"].As<bool>(false);
  event_seq_ = doc["eventSeq"].As<std::int64_t>(0);
  const auto places = [](const json::Value& list) {
    std::vector<Place> out;
    for (const auto& v : list) {
      out.push_back({v["key"].As<std::string>(""), v["name"].As<std::string>(""), v["place"].As<int>(0),
                     v["points"].As<int>(0), v["hand"].As<std::int64_t>(0), v["by"].As<std::string>(""),
                     v["kos"].As<int>(0)});
    }
    return out;
  };
  players_.clear();
  for (const auto& v : doc["players"]) {
    players_.push_back({v["key"].As<std::string>(""), v["name"].As<std::string>(""), v["seat"].As<int>(-1),
                        v["stack"].As<Chips>(0), v["place"].As<int>(0), v["kos"].As<int>(0),
                        v["start"].As<Chips>(0)});
  }
  plan_ = {};
  if (const auto& plan = doc["plan"]; plan.IsObject() && plan["field"].IsArray()) {  // до 25.09 плана не было
    plan_.no = plan["no"].As<std::int64_t>(0);
    for (const auto& v : plan["field"]) {
      plan_.field.push_back({v["key"].As<std::string>(""), v["name"].As<std::string>("")});
    }
    plan_.matchup = plan["matchup"].As<std::string>("");
    plan_.matchup_text = plan["matchupText"].As<std::string>("");
  }
  busts_ = places(doc["busts"]);
  candidates_.clear();
  for (const auto& v : doc["candidates"]) {
    candidates_.push_back({v["score"].As<int>(0), v["hand"].As<std::int64_t>(0), v["json"]});
  }
  history_.clear();
  for (const auto& v : doc["history"]) {
    Result r;
    r.no = v["no"].As<std::int64_t>(0);
    r.format = v["format"].As<std::string>("");
    r.started_ms = v["startedMs"].As<std::int64_t>(0);
    r.ended_ms = v["endedMs"].As<std::int64_t>(0);
    r.hands = v["hands"].As<std::int64_t>(0);
    r.places = places(v["places"]);
    r.highlights = v["highlights"].IsArray() ? v["highlights"] : EmptyArray();
    history_.push_back(std::move(r));
  }
  events_.clear();
  for (const auto& v : doc["events"]) {
    events_.push_back({v["id"].As<std::int64_t>(0), v["kind"].As<std::string>(""), v["text"].As<std::string>(""),
                       v["ms"].As<std::int64_t>(0), v["data"]});
  }
  // Турнир, от которого остался один игрок или никого, — не продолжить.
  if (phase_ == Phase::kRunning && Alive() < 2) {
    phase_ = Phase::kBreak;
    start_at_ = NextStartAfter(now_ms + options_.first_ms);
  }
  // Состав ближайшего — если в файле его нет (или он от другого турнира), наберём, когда придёт состав.
  if (phase_ == Phase::kBreak && plan_.no != event_no_ && !roster_.empty()) Replan();
  ++version_;
}

}  // namespace poker
