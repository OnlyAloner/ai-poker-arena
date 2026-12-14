#include "table.hpp"

#include <algorithm>
#include <numeric>

#include <userver/formats/json/value_builder.hpp>

#include "utf8.hpp"

namespace poker {

namespace json = USERVER_NAMESPACE::formats::json;

namespace {

constexpr std::size_t kLogSize = 60;
constexpr std::size_t kChatSize = 50;
constexpr std::size_t kChatMaxBytes = 400;
constexpr std::size_t kSpeechSize = 80;  // на две дорожки эфира
constexpr int kBotEquityIterations = 300;

const char* StreetName(Street s) {
  switch (s) {
    case Street::kWaiting: return "waiting";
    case Street::kPreflop: return "preflop";
    case Street::kFlop: return "flop";
    case Street::kTurn: return "turn";
    case Street::kRiver: return "river";
    case Street::kShowdown: return "showdown";
  }
  return "waiting";
}

// Карта для журнала: «10♥», «A♠».
std::string Pretty(Card c) {
  static const char* kRanks[] = {"2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"};
  static const char* kSuits[] = {"♣", "♦", "♥", "♠"};
  return std::string(kRanks[Rank(c)]) + kSuits[Suit(c)];
}

std::string PrettyList(const std::vector<Card>& cards, std::size_t from = 0) {
  std::string out;
  for (std::size_t i = from; i < cards.size(); ++i) {
    if (!out.empty()) out += ' ';
    out += Pretty(cards[i]);
  }
  return out;
}

std::int64_t Ms(std::chrono::steady_clock::duration d) {
  return std::max<std::int64_t>(0, std::chrono::duration_cast<std::chrono::milliseconds>(d).count());
}

}  // namespace

std::string Table::Amount(Chips amount) const {
  if (!config_.english) return ChipsText(amount);
  const std::string digits = std::to_string(amount < 0 ? -amount : amount);
  std::string out;
  const int n = static_cast<int>(digits.size());
  for (int i = 0; i < n; ++i) {
    if (i && (n - i) % 3 == 0) out += ',';
    out += digits[i];
  }
  return amount < 0 ? "-" + out : out;
}

std::string ChipsText(Chips amount) {
  const std::string digits = std::to_string(amount < 0 ? -amount : amount);
  std::string out;
  const int n = static_cast<int>(digits.size());
  for (int i = 0; i < n; ++i) {
    if (i && (n - i) % 3 == 0) out += " ";
    out += digits[i];
  }
  return amount < 0 ? "−" + out : out;
}

Table::Table(TableConfig config) : config_(std::move(config)), rng_(std::random_device{}()) {
  seats_.resize(config_.max_seats);
  min_raise_ = config_.big_blind;
}

// ------------------------------------------------------------------ предикаты

bool Table::InHand(int i) const { return seats_[i] && seats_[i]->in_hand && !seats_[i]->folded; }

bool Table::CanAct(int i) const { return InHand(i) && !seats_[i]->all_in; }

bool Table::Ready(int i) const {
  const auto& s = seats_[i];
  return s && !s->sitting_out && !s->leaving && s->stack > 0;
}

int Table::NextSeat(int from, bool (Table::*pred)(int) const) const {
  const int n = static_cast<int>(seats_.size());
  for (int k = 1; k <= n; ++k) {
    const int i = ((from + k) % n + n) % n;
    if ((this->*pred)(i)) return i;
  }
  return -1;
}

int Table::CountIf(bool (Table::*pred)(int) const) const {
  int count = 0;
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) count += (this->*pred)(i) ? 1 : 0;
  return count;
}

int Table::FindSeat(std::int64_t user_id) const {
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (seats_[i] && seats_[i]->player.id == user_id && !seats_[i]->leaving) return i;
  }
  return -1;
}

int Table::SeatedCount() const {
  int n = 0;
  for (const auto& s : seats_) n += (s && !s->leaving) ? 1 : 0;
  return n;
}

int Table::HumanCount() const {
  int n = 0;
  for (const auto& s : seats_) n += (s && !s->leaving && s->player.Human()) ? 1 : 0;
  return n;
}

int Table::BotCount() const {
  int n = 0;
  for (const auto& s : seats_) n += (s && !s->leaving && s->player.bot) ? 1 : 0;
  return n;
}

Chips Table::Pot() const {
  Chips pot = dead_;
  for (const auto& s : seats_) {
    if (s && s->in_hand) pot += s->committed;
  }
  return pot;
}

void Table::Log(std::string line) {
  log_.push_back({++seq_, std::move(line)});
  while (log_.size() > kLogSize) log_.pop_front();
}

// ------------------------------------------------------------------- команды

std::optional<std::string> Table::Sit(const PlayerInfo& player, int seat, Chips buyin, TimePoint now) {
  if (FindSeat(player.id) >= 0) return "Вы уже сидите за этим столом";
  if (config_.arena != player.agent) {
    return config_.arena ? "За этим столом играют только ИИ — его можно смотреть" : "Агентам сюда нельзя";
  }
  if (seat < 0 || seat >= static_cast<int>(seats_.size())) return "Такого места нет";
  if (seats_[seat]) return "Место занято";
  if (buyin < config_.min_buyin || buyin > config_.max_buyin) {
    return "Бай-ин — от " + ChipsText(config_.min_buyin) + " до " + ChipsText(config_.max_buyin);
  }
  Seat s;
  s.player = player;
  s.stack = buyin;
  s.idle_since = now;
  seats_[seat] = std::move(s);
  if (player.Human()) effects_.push_back({Effect::Kind::kInPlay, player.id, buyin});
  Log(player.name + L(" садится с ", " sits down with ") + Amount(buyin));
  Touch();
  MaybeScheduleStart(now);
  return std::nullopt;
}

std::optional<std::string> Table::TopUp(std::int64_t user_id, Chips amount, TimePoint now) {
  const int i = FindSeat(user_id);
  if (i < 0) return "Вы не за столом";
  auto& s = *seats_[i];
  if (HandRunning() && s.in_hand) return "Докупиться можно между раздачами";
  if (amount <= 0) return "Сколько докупить?";
  if (s.stack + amount > config_.max_buyin) {
    return "На столе можно держать не больше " + ChipsText(config_.max_buyin);
  }
  if (s.stack + amount < config_.min_buyin) {
    return "После докупки должно быть не меньше " + ChipsText(config_.min_buyin);
  }
  const bool was_busted = s.stack == 0;
  s.stack += amount;
  if (was_busted) {
    s.sitting_out = false;
    s.timeouts = 0;
  }
  if (s.player.Human()) effects_.push_back({Effect::Kind::kInPlay, user_id, s.stack});
  Log(s.player.name + L(" докупает ", " tops up ") + Amount(amount));
  Touch();
  MaybeScheduleStart(now);
  return std::nullopt;
}

Chips Table::Leave(std::int64_t user_id, TimePoint now) {
  const int i = FindSeat(user_id);
  if (i < 0) return 0;
  auto& s = *seats_[i];
  const Chips refund = s.stack;
  const PlayerInfo player = s.player;
  const bool live = HandRunning() && street_ != Street::kShowdown && s.in_hand && !s.folded;

  if (HandRunning() && s.in_hand) {
    // Поставленное остаётся в банке, место освободится в конце раздачи.
    s.refunded += refund;
    s.stack = 0;
    s.leaving = true;
    if (live) {
      s.folded = true;
      s.last_action = L("Ушёл", "Left");
    }
  } else {
    seats_[i].reset();
  }
  if (player.Human()) effects_.push_back({Effect::Kind::kRefund, player.id, refund});
  Log(player.name + L(" встаёт из-за стола", " leaves the table"));
  Touch();

  if (live) {
    if (actor_ == i) {
      Continue(i, now);
    } else if (CountIf(&Table::InHand) <= 1) {
      AwardToLast(now);
    }
  }
  if (!HandRunning() && HumanCount() == 0) {
    for (int j = 0; j < static_cast<int>(seats_.size()); ++j) {
      if (seats_[j] && seats_[j]->player.bot) RemoveSeat(j, now);
    }
  }
  return refund;
}

ActionOptions Table::OptionsFor(int i) const {
  ActionOptions o;
  if (i < 0 || i >= static_cast<int>(seats_.size()) || !seats_[i]) return o;
  const auto& s = *seats_[i];
  o.my_turn = i == actor_ && pending_ == Pending::kNone;
  const Chips owed = std::max<Chips>(0, current_bet_ - s.bet);
  o.to_call = std::min(owed, s.stack);
  o.can_check = owed == 0;
  o.max_raise_to = s.bet + s.stack;
  o.min_raise_to = std::min(current_bet_ + min_raise_, o.max_raise_to);
  int others = 0;
  for (int j = 0; j < static_cast<int>(seats_.size()); ++j) others += (j != i && CanAct(j)) ? 1 : 0;
  // Ответить на неполный рейз олл-ином можно только коллом; поднимать
  // против одних олл-инов бессмысленно.
  o.can_raise = !s.acted && s.stack > owed && others > 0;
  return o;
}

std::optional<std::string> Table::Act(std::int64_t user_id, Action action, Chips raise_to, TimePoint now) {
  const int i = FindSeat(user_id);
  if (i < 0) return "Вы не за столом";
  if (i != actor_ || pending_ != Pending::kNone) return "Сейчас не ваш ход";
  const auto o = OptionsFor(i);
  switch (action) {
    case Action::kCheck:
      if (!o.can_check) return "Чек нельзя — на столе ставка";
      break;
    case Action::kCall:
      if (o.can_check) action = Action::kCheck;
      break;
    case Action::kRaise:
      if (!o.can_raise) return "Рейз сейчас недоступен";
      if (raise_to >= o.max_raise_to) {
        raise_to = o.max_raise_to;
      } else if (raise_to < o.min_raise_to) {
        return "Минимальный рейз — до " + ChipsText(o.min_raise_to);
      }
      break;
    case Action::kFold:
    case Action::kAllIn:
      break;
  }
  seats_[i]->timeouts = 0;
  Apply(i, action, raise_to, now);
  return std::nullopt;
}

std::optional<std::string> Table::SetSittingOut(std::int64_t user_id, bool sitting_out, TimePoint now) {
  const int i = FindSeat(user_id);
  if (i < 0) return "Вы не за столом";
  auto& s = *seats_[i];
  if (!sitting_out && s.stack == 0) return "Сначала докупите фишки";
  s.sitting_out = sitting_out;
  s.timeouts = 0;
  s.idle_since = now;
  if (sitting_out && actor_ == i) actor_deadline_ = now;  // ход за него сделает таймер
  Touch();
  if (!sitting_out) MaybeScheduleStart(now);
  return std::nullopt;
}

std::optional<std::string> Table::AddBot(const PlayerInfo& bot, TimePoint now) {
  if (HumanCount() == 0) return "Ботов можно звать, только когда за столом есть люди";
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i]) return Sit(bot, i, config_.max_buyin, now);
  }
  return "Свободных мест нет";
}

void Table::Chat(const PlayerInfo& from, std::string text) {
  text = CleanText(text, kChatMaxBytes);
  if (text.empty()) return;
  chat_.push_back({++seq_, from.id, from.name, std::move(text)});
  while (chat_.size() > kChatSize) chat_.pop_front();
  Touch();
}

// -------------------------------------------------------------------- арена

void Table::SetLive(TimePoint until, TimePoint now) {
  const bool was = Live(now);
  live_until_ = std::max(live_until_, until);
  if (!was && Live(now)) MaybeScheduleStart(now);
}

void Table::SetPaused(bool paused, std::string reason, TimePoint now) {
  if (!paused) reason.clear();
  if (paused == paused_ && reason == pause_reason_) return;
  paused_ = paused;
  pause_reason_ = std::move(reason);
  Touch();
  MaybeScheduleStart(now);
}

void Table::SetThought(std::int64_t user_id, std::string text) {
  const int i = FindSeat(user_id);
  if (i < 0) return;
  text = CleanText(text, kChatMaxBytes);
  if (text.empty()) return;
  seats_[i]->thought = std::move(text);
  seats_[i]->thought_id = ++seq_;
  Touch();
}

std::int64_t Table::AddSpeech(const std::string& who, const std::string& kind, std::string text, std::int64_t ms,
                             bool audio, std::string scene, std::string emo, bool cut, std::string lang) {
  text = CleanText(text, kChatMaxBytes);
  if (text.empty()) return 0;
  if (emo.size() > 16) emo.clear();
  speech_.push_back(
      {++seq_, who, kind, std::move(text), ms, audio, std::move(scene), std::move(emo), cut, std::move(lang)});
  while (speech_.size() > kSpeechSize) speech_.pop_front();
  Touch();
  return speech_.back().id;
}

void Table::SetBlinds(Chips small_blind, Chips big_blind, Chips ante) {
  config_.small_blind = small_blind;
  config_.big_blind = big_blind;
  config_.ante = ante;
  Touch();
}

void Table::Announce(std::string line) {
  Log(std::move(line));
  Touch();
}

void Table::ClearSeats() {
  if (HandRunning()) return;
  for (auto& s : seats_) {
    if (!s) continue;
    if (s->player.Human()) effects_.push_back({Effect::Kind::kRefund, s->player.id, s->stack});
    s.reset();
  }
  pending_ = Pending::kNone;
  hand_no_ = 0;  // новый турнир — раздачи с первой
  Touch();
}

void Table::RecordHand() {
  HandRecord r;
  r.hand_no = hand_no_;
  r.sb = config_.small_blind;
  r.bb = config_.big_blind;
  r.ante = config_.ante;
  r.button = button_;
  r.board = board_;
  r.allin_street = allin_street_;
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i] || !seats_[i]->in_hand) continue;
    const auto& s = *seats_[i];
    HandRecord::Player p;
    p.id = s.player.id;
    p.name = s.player.name;
    p.seat = i;
    p.hole = s.hole;
    p.start = s.start_stack;
    p.end = s.stack;
    p.folded = s.folded;
    p.showed = s.show_cards;
    p.mucked = s.mucked;
    p.hand_name = s.hand_name;
    if (board_.size() >= 3 && s.hole.size() == 2) {
      std::vector<Card> cards = s.hole;
      cards.insert(cards.end(), board_.begin(), board_.end());
      p.category = static_cast<int>(CategoryOf(Best(cards).score));
    }
    if (i < static_cast<int>(allin_equity_.size())) p.allin_equity = allin_equity_[i];
    r.players.push_back(std::move(p));
  }
  for (const auto& pot : results_) r.pots.push_back({pot.amount, pot.winners, pot.hand});
  for (const auto& l : log_) {
    if (l.id > hand_log_from_) r.actions.push_back(l.text);
  }
  record_ = std::move(r);
}

double Table::StrengthFor(int seat) {
  if (seat < 0 || seat >= static_cast<int>(seats_.size()) || !InHand(seat)) return 0;
  return Equity(seat, 600);
}

std::string Table::MadeHand(int seat) const {
  if (seat < 0 || seat >= static_cast<int>(seats_.size()) || !seats_[seat] || board_.size() < 3) return {};
  std::vector<Card> cards = seats_[seat]->hole;
  cards.insert(cards.end(), board_.begin(), board_.end());
  return Describe(Best(cards).score, config_.english);
}

bool Table::CanStart(TimePoint now) const {
  if (CountIf(&Table::Ready) < 2) return false;
  if (config_.arena) return Live(now);
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (Ready(i) && seats_[i]->player.Human()) return true;
  }
  return false;
}

std::vector<double> Table::Equities() const {
  const int n = static_cast<int>(seats_.size());
  std::vector<double> none(n, -1.0);
  if (street_ == Street::kWaiting || street_ == Street::kShowdown) return none;
  std::vector<int> live;
  std::uint64_t mask = 0;
  for (int i = 0; i < n; ++i) {
    if (InHand(i) && seats_[i]->hole.size() == 2) {
      live.push_back(i);
      mask |= 1ull << i;
    }
  }
  if (live.size() < 2) return none;
  const std::uint64_t key = (static_cast<std::uint64_t>(hand_no_) << 24) | (board_.size() << 16) | mask;
  if (key == equity_key_) return equity_;

  // Все известные карты — из колоды вон, сброшенные тоже: их видно, они мёртвые.
  bool used[kDeckSize] = {false};
  for (Card c : board_) used[c] = true;
  for (const auto& s : seats_) {
    if (s && s->in_hand) {
      for (Card c : s->hole) used[c] = true;
    }
  }
  std::vector<Card> rest;
  for (int c = 0; c < kDeckSize; ++c) {
    if (!used[c]) rest.push_back(static_cast<Card>(c));
  }
  const int need = 5 - static_cast<int>(board_.size());
  std::vector<double> wins(live.size(), 0.0);
  std::vector<Card> hand;
  std::vector<HandScore> score(live.size());
  const auto play = [&](const std::vector<Card>& board) {
    HandScore top = 0;
    for (std::size_t k = 0; k < live.size(); ++k) {
      hand = seats_[live[k]]->hole;
      hand.insert(hand.end(), board.begin(), board.end());
      score[k] = Best(hand).score;
      top = std::max(top, score[k]);
    }
    int ties = 0;
    for (const HandScore s : score) ties += s == top ? 1 : 0;
    for (std::size_t k = 0; k < live.size(); ++k) {
      if (score[k] == top) wins[k] += 1.0 / ties;
    }
  };

  double rounds = 0;
  std::vector<Card> board = board_;
  const int r = static_cast<int>(rest.size());
  if (need == 0) {
    play(board);
    rounds = 1;
  } else if (need == 1) {
    for (int a = 0; a < r; ++a) {
      board.resize(board_.size());
      board.push_back(rest[a]);
      play(board);
      rounds += 1;
    }
  } else if (need == 2) {
    for (int a = 0; a < r; ++a) {
      for (int b = a + 1; b < r; ++b) {
        board.resize(board_.size());
        board.push_back(rest[a]);
        board.push_back(rest[b]);
        play(board);
        rounds += 1;
      }
    }
  } else {
    // До флопа досдач слишком много — Монте-Карло с зерном от номера раздачи,
    // чтобы цифры не прыгали от снимка к снимку.
    std::mt19937 rng(static_cast<std::uint32_t>(hand_no_ * 2654435761u));
    constexpr int kIterations = 2500;
    for (int it = 0; it < kIterations; ++it) {
      for (int k = 0; k < need; ++k) {
        std::uniform_int_distribution<int> pick(k, r - 1);
        std::swap(rest[k], rest[pick(rng)]);
      }
      board.resize(board_.size());
      for (int k = 0; k < need; ++k) board.push_back(rest[k]);
      play(board);
    }
    rounds = kIterations;
  }

  equity_ = none;
  for (std::size_t k = 0; k < live.size(); ++k) equity_[live[k]] = wins[k] / rounds;
  equity_key_ = key;
  return equity_;
}

// ------------------------------------------------------------------- таймеры

std::optional<TimePoint> Table::NextDeadline() const {
  if (pending_ != Pending::kNone) return pending_at_;
  if (actor_ >= 0) return actor_deadline_;
  if (street_ == Street::kWaiting) {
    std::optional<TimePoint> earliest;
    for (const auto& s : seats_) {
      if (!s || !s->sitting_out) continue;
      const TimePoint at = s->idle_since + (s->stack == 0 ? config_.busted_kick : config_.sit_out_kick);
      if (!earliest || at < *earliest) earliest = at;
    }
    return earliest;
  }
  return std::nullopt;
}

void Table::Tick(TimePoint now) {
  if (pending_ != Pending::kNone) {
    if (now < pending_at_) return;
    const Pending what = pending_;
    pending_ = Pending::kNone;
    switch (what) {
      case Pending::kStartHand: StartHand(now); break;
      case Pending::kNextStreet: NextStreet(now); break;
      case Pending::kShowdown: Showdown(now); break;
      case Pending::kFinishHand: FinishHand(now); break;
      case Pending::kNone: break;
    }
    return;
  }
  if (actor_ >= 0 && now >= actor_deadline_) {
    const auto& s = *seats_[actor_];
    if (s.player.bot && !s.sitting_out) {
      BotAct(now);
    } else {
      Timeout(now);
    }
    return;
  }
  if (street_ == Street::kWaiting) KickIdle(now);
}

void Table::Timeout(TimePoint now) {
  const int i = actor_;
  auto& s = *seats_[i];
  if (s.player.agent) {
    s.thought = L("…не успел подумать", "...ran out of time");
    s.thought_id = ++seq_;
  } else if (!s.sitting_out && ++s.timeouts >= 2) {
    s.sitting_out = true;
    s.idle_since = now;
    Log(s.player.name + L(" отошёл от стола", " sits out"));
  }
  Apply(i, OptionsFor(i).can_check ? Action::kCheck : Action::kFold, 0, now);
}

// ------------------------------------------------------------------ раздача

void Table::MaybeScheduleStart(TimePoint now) {
  if (street_ != Street::kWaiting || pending_ != Pending::kNone) return;
  if (CanStart(now)) {
    pending_ = Pending::kStartHand;
    pending_at_ = now + config_.start_pause;
    Touch();
  }
}

void Table::StartHand(TimePoint now) {
  if (!CanStart(now)) {
    street_ = Street::kWaiting;
    Touch();
    return;
  }

  ++hand_no_;
  board_.clear();
  results_.clear();
  runout_ = false;
  aggressor_ = -1;
  dead_ = 0;
  allin_equity_.clear();
  allin_street_.clear();
  hand_log_from_ = seq_;
  deck_.Shuffle();
  if (!rigged_.empty()) {
    deck_.Stack(rigged_);
    rigged_.clear();
  }

  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i]) continue;
    auto& s = *seats_[i];
    s.in_hand = Ready(i);
    s.start_stack = s.stack;
    s.refunded = 0;
    s.bet = s.committed = s.won = 0;
    s.folded = s.all_in = s.acted = s.show_cards = s.mucked = false;
    s.hole.clear();
    s.best.clear();
    s.hand_name.clear();
    s.last_action.clear();
    s.thought.clear();
  }

  const auto dealt = [this](int i) { return seats_[i] && seats_[i]->in_hand; };
  const auto next_dealt = [&](int from) {
    const int n = static_cast<int>(seats_.size());
    for (int k = 1; k <= n; ++k) {
      const int i = ((from + k) % n + n) % n;
      if (dealt(i)) return i;
    }
    return -1;
  };
  int players = 0;
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) players += dealt(i) ? 1 : 0;

  button_ = next_dealt(button_);
  // Один на один баттон ставит малый блайнд и ходит первым до флопа.
  const int sb = players == 2 ? button_ : next_dealt(button_);
  const int bb = next_dealt(sb);

  street_ = Street::kPreflop;
  Log(L("Раздача №", "Hand #") + std::to_string(hand_no_));
  PostBlind(sb, config_.small_blind, L("МБ", "SB"));
  PostBlind(bb, config_.big_blind, L("ББ", "BB"));
  if (config_.ante > 0) {
    // Анте большого блайнда: платит ББ за всех, после самого блайнда.
    auto& s = *seats_[bb];
    const Chips pay = std::min(config_.ante, s.stack);
    s.stack -= pay;
    dead_ += pay;
    if (s.stack == 0) s.all_in = true;
  }
  current_bet_ = config_.big_blind;
  min_raise_ = config_.big_blind;

  for (int round = 0; round < 2; ++round) {
    int i = sb;
    for (int k = 0; k < players; ++k) {
      seats_[i]->hole.push_back(deck_.Draw());
      i = next_dealt(i);
    }
  }
  Touch();
  Continue(bb, now);
}

void Table::PostBlind(int seat, Chips amount, const char* label) {
  auto& s = *seats_[seat];
  const Chips pay = std::min(amount, s.stack);
  s.stack -= pay;
  s.bet += pay;
  s.committed += pay;
  if (s.stack == 0) s.all_in = true;
  s.last_action = std::string(label) + " " + Amount(pay);
}

void Table::Apply(int i, Action action, Chips raise_to, TimePoint now) {
  auto& s = *seats_[i];
  const Chips owed = std::max<Chips>(0, current_bet_ - s.bet);
  if (action == Action::kAllIn) {
    if (s.stack <= owed || !OptionsFor(i).can_raise) {
      action = Action::kCall;
    } else {
      action = Action::kRaise;
      raise_to = s.bet + s.stack;
    }
  }
  if (action == Action::kCall && owed == 0) action = Action::kCheck;

  switch (action) {
    case Action::kFold:
      s.folded = true;
      s.last_action = L("Фолд", "Fold");
      Log(s.player.name + L(": фолд", ": folds"));
      break;
    case Action::kCheck:
      s.last_action = L("Чек", "Check");
      Log(s.player.name + L(": чек", ": checks"));
      break;
    case Action::kCall: {
      const Chips pay = std::min(owed, s.stack);
      s.stack -= pay;
      s.bet += pay;
      s.committed += pay;
      if (s.stack == 0) s.all_in = true;
      s.last_action = (s.all_in ? L("Олл-ин ", "All-in ") : L("Колл ", "Call ")) + Amount(pay);
      Log(s.player.name + (s.all_in ? L(": олл-ин, колл ", ": calls all-in ") : L(": колл ", ": calls ")) + Amount(pay));
      break;
    }
    case Action::kRaise: {
      const Chips pay = raise_to - s.bet;
      const bool opened = current_bet_ == 0;
      s.stack -= pay;
      s.bet = raise_to;
      s.committed += pay;
      if (s.stack == 0) s.all_in = true;
      const Chips raise_size = raise_to - current_bet_;
      if (raise_size >= min_raise_) {
        // Полный рейз заново открывает торговлю для всех остальных.
        min_raise_ = raise_size;
        for (int j = 0; j < static_cast<int>(seats_.size()); ++j) {
          if (j != i && CanAct(j)) seats_[j]->acted = false;
        }
      }
      current_bet_ = std::max(current_bet_, raise_to);
      aggressor_ = i;
      if (s.all_in) {
        s.last_action = L("Олл-ин ", "All-in ") + Amount(raise_to);
      } else {
        s.last_action = (opened ? L("Бет ", "Bet ") : L("Рейз до ", "Raise to ")) + Amount(raise_to);
      }
      Log(s.player.name + (s.all_in ? L(": олл-ин ", ": all-in ") : opened ? L(": бет ", ": bets ") : L(": рейз до ", ": raises to ")) +
          Amount(raise_to));
      break;
    }
    case Action::kAllIn:
      break;
  }
  s.acted = true;
  Touch();
  Continue(i, now);
}

bool Table::RoundComplete() const {
  int can_act = 0;
  int last = -1;
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (CanAct(i)) {
      ++can_act;
      last = i;
    }
  }
  if (can_act == 0) return true;
  // Остался один, кто может ставить, и он уже уравнял — ставить не против кого.
  if (can_act == 1 && seats_[last]->bet >= current_bet_) return true;
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (CanAct(i) && (!seats_[i]->acted || seats_[i]->bet < current_bet_)) return false;
  }
  return true;
}

void Table::Continue(int after, TimePoint now) {
  if (CountIf(&Table::InHand) <= 1) {
    AwardToLast(now);
    return;
  }
  if (RoundComplete()) {
    EndStreet(now);
    return;
  }
  const int n = static_cast<int>(seats_.size());
  for (int k = 1; k <= n; ++k) {
    const int j = ((after + k) % n + n) % n;
    if (CanAct(j) && (!seats_[j]->acted || seats_[j]->bet < current_bet_)) {
      SetActor(j, now);
      return;
    }
  }
  EndStreet(now);
}

void Table::SetActor(int i, TimePoint now) {
  actor_ = i;
  actor_started_ = now;
  const auto& s = *seats_[i];
  if (s.sitting_out) {
    actor_deadline_ = now;
  } else if (s.player.bot) {
    std::uniform_int_distribution<std::int64_t> think(config_.bot_think_min.count(),
                                                      std::max(config_.bot_think_min.count(),
                                                               config_.bot_think_max.count()));
    actor_deadline_ = now + std::chrono::milliseconds(think(rng_));
  } else {
    actor_deadline_ = now + config_.turn_time;
  }
  Touch();
}

void Table::ReturnUncalled() {
  int top = -1;
  Chips top_bet = 0;
  Chips second = 0;
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i] || !seats_[i]->in_hand) continue;
    const Chips b = seats_[i]->bet;
    if (b > top_bet) {
      second = top_bet;
      top_bet = b;
      top = i;
    } else if (b > second) {
      second = b;
    }
  }
  if (top < 0 || top_bet <= second) return;
  auto& s = *seats_[top];
  // Ставка сбросившего (ушедшего посреди раздачи) — мёртвые деньги, её не возвращают.
  if (s.folded) return;
  const Chips back = top_bet - second;
  s.bet -= back;
  s.committed -= back;
  s.stack += back;
  if (s.stack > 0) s.all_in = false;
}

void Table::EndStreet(TimePoint now) {
  ReturnUncalled();
  for (auto& s : seats_) {
    if (!s) continue;
    s->bet = 0;
    s->acted = false;
    if (!s->folded && !s->all_in) s->last_action.clear();
  }
  current_bet_ = 0;
  min_raise_ = config_.big_blind;
  actor_ = -1;

  if (street_ == Street::kRiver) {
    if (runout_ && config_.runout_reveal_pause.count() > 0) {
      // Ривер на олл-ине открыт — дать ему прозвучать, потом вскрытие.
      pending_ = Pending::kShowdown;
      pending_at_ = pending_base_ = now + config_.runout_reveal_pause;
      Touch();
      return;
    }
    Showdown(now);
    return;
  }
  if (CountIf(&Table::CanAct) < 2 && !runout_) {
    // Торговли больше не будет: карты вскрываются, борд докладывается сам.
    runout_ = true;
    for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
      if (InHand(i)) seats_[i]->show_cards = true;
    }
    if (config_.arena && CountIf(&Table::InHand) >= 2) {
      allin_equity_ = Equities();
      allin_street_ = StreetName(street_);
    }
  }
  pending_ = Pending::kNextStreet;
  auto pause = runout_ ? config_.runout_pause : config_.street_pause;
  if (runout_ && street_ == Street::kTurn && config_.runout_river_pause.count() > 0) pause = config_.runout_river_pause;
  pending_at_ = pending_base_ = now + pause;
  Touch();
}

bool Table::HoldRunout(TimePoint until) {
  if (!runout_ || config_.runout_hold_max.count() <= 0) return false;
  if (pending_ != Pending::kNextStreet && pending_ != Pending::kShowdown) return false;
  const TimePoint at = std::min(until, pending_base_ + config_.runout_hold_max);
  if (at <= pending_at_) return false;
  pending_at_ = at;
  return true;
}

void Table::NextStreet(TimePoint now) {
  deck_.Draw();  // сжечь карту
  aggressor_ = -1;
  if (street_ == Street::kPreflop) {
    for (int k = 0; k < 3; ++k) board_.push_back(deck_.Draw());
    street_ = Street::kFlop;
    Log(L("Флоп: ", "Flop: ") + PrettyList(board_));
  } else if (street_ == Street::kFlop) {
    board_.push_back(deck_.Draw());
    street_ = Street::kTurn;
    Log(L("Тёрн: ", "Turn: ") + PrettyList(board_, 3));
  } else if (street_ == Street::kTurn) {
    board_.push_back(deck_.Draw());
    street_ = Street::kRiver;
    Log(L("Ривер: ", "River: ") + PrettyList(board_, 4));
  }
  Touch();
  if (CountIf(&Table::CanAct) >= 2) {
    Continue(button_, now);
  } else {
    EndStreet(now);
  }
}

void Table::Showdown(TimePoint now) {
  street_ = Street::kShowdown;
  actor_ = -1;
  const int n = static_cast<int>(seats_.size());
  std::vector<HandScore> score(n, 0);
  for (int i = 0; i < n; ++i) {
    if (!InHand(i)) continue;
    auto& s = *seats_[i];
    std::vector<Card> cards = s.hole;
    cards.insert(cards.end(), board_.begin(), board_.end());
    const BestHand best = Best(cards);
    score[i] = best.score;
    s.hand_name = Describe(best.score, config_.english);
    s.best.assign(best.cards.begin(), best.cards.end());
  }

  // Банки по уровням вложений: побочный банк — для тех, кто вложил больше
  // олл-ина соперника.
  struct Pot {
    Chips amount = 0;
    std::vector<int> eligible;
  };
  std::vector<Pot> pots;
  std::vector<Chips> levels;
  for (int i = 0; i < n; ++i) {
    if (seats_[i] && seats_[i]->in_hand && seats_[i]->committed > 0) levels.push_back(seats_[i]->committed);
  }
  std::sort(levels.begin(), levels.end());
  levels.erase(std::unique(levels.begin(), levels.end()), levels.end());
  Chips prev = 0;
  for (const Chips level : levels) {
    Pot pot;
    for (int i = 0; i < n; ++i) {
      if (!seats_[i] || !seats_[i]->in_hand) continue;
      const Chips c = seats_[i]->committed;
      pot.amount += std::min(c, level) - std::min(c, prev);
      if (InHand(i) && c >= level) pot.eligible.push_back(i);
    }
    prev = level;
    if (pot.amount == 0) continue;
    if (pot.eligible.empty()) {
      if (!pots.empty()) pots.back().amount += pot.amount;
      continue;
    }
    if (!pots.empty() && pots.back().eligible == pot.eligible) {
      pots.back().amount += pot.amount;
    } else {
      pots.push_back(std::move(pot));
    }
  }

  if (dead_ > 0 && !pots.empty()) pots.front().amount += dead_;

  // Кто открывает карты. Олл-ин и раскрут — уже открыты. Дальше по кругу: первым —
  // последний, кто ставил на ривере (не ставил никто — первый слева от баттона);
  // открывает тот, кто бьёт или делит лучшую открытую руку хоть в одном банке, где
  // участвует, остальные сбрасывают молча — как за живым столом. Победитель всегда открыт.
  std::vector<HandScore> shown_top(pots.size(), 0);
  std::vector<bool> shown_any(pots.size(), false);
  const auto eligible = [&](std::size_t p, int i) {
    return std::find(pots[p].eligible.begin(), pots[p].eligible.end(), i) != pots[p].eligible.end();
  };
  const auto reveal = [&](int i) {
    seats_[i]->show_cards = true;
    for (std::size_t p = 0; p < pots.size(); ++p) {
      if (!eligible(p, i)) continue;
      shown_top[p] = shown_any[p] ? std::max(shown_top[p], score[i]) : score[i];
      shown_any[p] = true;
    }
  };
  for (int i = 0; i < n; ++i) {
    if (InHand(i) && (runout_ || seats_[i]->all_in || seats_[i]->show_cards)) reveal(i);
  }
  const int first = aggressor_ >= 0 && InHand(aggressor_) ? aggressor_ : NextSeat(button_, &Table::InHand);
  for (int k = 0; k < n && first >= 0; ++k) {
    const int i = (first + k) % n;
    if (!InHand(i) || seats_[i]->show_cards) continue;
    bool worth = false;
    for (std::size_t p = 0; p < pots.size(); ++p) {
      if (eligible(p, i) && (!shown_any[p] || score[i] >= shown_top[p])) worth = true;
    }
    if (worth) {
      reveal(i);
      continue;
    }
    auto& s = *seats_[i];
    s.mucked = true;
    s.hand_name.clear();
    s.best.clear();
    Log(s.player.name + L(": сбрасывает карты, не показав", ": mucks"));
  }

  results_.clear();
  for (std::size_t p = 0; p < pots.size(); ++p) {
    const auto& pot = pots[p];
    HandScore top = 0;
    for (int i : pot.eligible) top = std::max(top, score[i]);
    std::vector<int> winners;
    for (int i : pot.eligible) {
      if (score[i] == top) winners.push_back(i);
    }
    // Лишняя фишка при делёжке — первому слева от баттона.
    std::sort(winners.begin(), winners.end(), [&](int a, int b) {
      return (a - button_ - 1 + n) % n < (b - button_ - 1 + n) % n;
    });
    const Chips share = pot.amount / static_cast<Chips>(winners.size());
    Chips odd = pot.amount % static_cast<Chips>(winners.size());
    std::string names;
    for (int w : winners) {
      auto& s = *seats_[w];
      const Chips got = share + (odd > 0 ? 1 : 0);
      if (odd > 0) --odd;
      s.stack += got;
      s.won += got;
      if (!names.empty()) names += ", ";
      names += s.player.name;
    }
    const std::string label = pots.size() == 1 ? L("банк", "the pot") : p == 0 ? L("основной банк", "the main pot")
                                                                                : L("побочный банк", "the side pot");
    Log(names + (winners.size() > 1 ? L(" делят ", " split ") : L(" забирает ", " wins ")) + label + " " +
        Amount(pot.amount) + " — " + Describe(top, config_.english));
    results_.push_back({pot.amount, winners, Describe(top, config_.english)});
  }
  for (auto& s : seats_) {
    if (s) s->bet = 0;
  }
  pending_ = Pending::kFinishHand;
  pending_at_ = now + config_.showdown_pause;
  Touch();
}

void Table::AwardToLast(TimePoint now) {
  ReturnUncalled();
  const int w = NextSeat(-1, &Table::InHand);
  const Chips pot = Pot();
  if (w >= 0) {
    auto& s = *seats_[w];
    s.stack += pot;
    s.won = pot;
    s.all_in = false;
    Log(s.player.name + L(" забирает банк ", " wins the pot ") + Amount(pot));
    results_ = {{pot, {w}, ""}};
  }
  for (auto& s : seats_) {
    if (s) s->bet = 0;
  }
  current_bet_ = 0;
  street_ = Street::kShowdown;
  actor_ = -1;
  pending_ = Pending::kFinishHand;
  pending_at_ = now + config_.fold_win_pause;
  Touch();
}

void Table::FinishHand(TimePoint now) {
  if (config_.arena) RecordHand();
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i]) continue;
    auto& s = *seats_[i];
    if (s.in_hand && s.player.Human()) {
      effects_.push_back({Effect::Kind::kHandResult, s.player.id, s.stack + s.refunded - s.start_stack});
    }
    if (s.in_hand && s.player.agent) {
      effects_.push_back({Effect::Kind::kAgentHand, s.player.id, s.stack + s.refunded - s.start_stack});
    }
    if (s.leaving || (config_.tournament && s.player.agent && s.stack == 0)) {
      // Ушёл или вылетел из турнира — место освобождается; место в итогах назовёт турнир.
      seats_[i].reset();
      continue;
    }
    if (s.in_hand && s.player.Human()) effects_.push_back({Effect::Kind::kInPlay, s.player.id, s.stack});
    s.in_hand = s.folded = s.all_in = s.acted = s.show_cards = s.mucked = false;
    s.bet = s.committed = s.won = s.refunded = 0;
    s.hole.clear();
    s.best.clear();
    s.hand_name.clear();
    s.last_action.clear();
    if (config_.arena && !config_.tournament && s.player.agent && s.stack < config_.big_blind) {
      const Chips add = config_.max_buyin - s.stack;
      s.stack += add;
      effects_.push_back({Effect::Kind::kAgentRebuy, s.player.id, add});
      Log(s.player.name + L(" докупается на ", " rebuys for ") + Amount(add));
    }
    if (s.stack == 0 && !s.sitting_out) {
      s.sitting_out = true;
      s.idle_since = now;
      if (s.player.Human()) Log(s.player.name + L(" остался без фишек", " is out of chips"));
    }
  }
  board_.clear();
  results_.clear();
  street_ = Street::kWaiting;
  runout_ = false;
  aggressor_ = -1;
  dead_ = 0;
  actor_ = -1;
  current_bet_ = 0;
  min_raise_ = config_.big_blind;
  KickIdle(now);
  Touch();
  MaybeScheduleStart(now);
}

void Table::KickIdle(TimePoint now) {
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i]) continue;
    const auto& s = *seats_[i];
    // Бот без фишек сразу уходит, человек — посидев «отошёл» подольше.
    if (s.player.bot && s.stack < config_.big_blind) {
      RemoveSeat(i, now);
      continue;
    }
    if (!s.sitting_out) continue;
    const auto limit = s.stack == 0 ? config_.busted_kick : config_.sit_out_kick;
    if (now - s.idle_since >= limit) RemoveSeat(i, now);
  }
  if (HumanCount() == 0) {
    for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
      if (seats_[i] && seats_[i]->player.bot) RemoveSeat(i, now);
    }
  }
}

void Table::RemoveSeat(int i, TimePoint /*now*/) {
  const auto& s = *seats_[i];
  if (s.player.Human()) effects_.push_back({Effect::Kind::kRefund, s.player.id, s.stack});
  Log(s.player.name + L(" встаёт из-за стола", " leaves the table"));
  seats_[i].reset();
  Touch();
}

std::vector<Effect> Table::TakeEffects() {
  std::vector<Effect> out;
  out.swap(effects_);
  return out;
}

// ---------------------------------------------------------------------- боты

double Table::Equity(int seat, int iterations) {
  const auto& me = *seats_[seat];
  int opponents = CountIf(&Table::InHand) - 1;
  if (opponents <= 0) return 1.0;

  bool used[kDeckSize] = {false};
  for (Card c : me.hole) used[c] = true;
  for (Card c : board_) used[c] = true;
  std::vector<Card> rest;
  for (int c = 0; c < kDeckSize; ++c) {
    if (!used[c]) rest.push_back(static_cast<Card>(c));
  }
  const int need_board = 5 - static_cast<int>(board_.size());
  const int need = need_board + 2 * opponents;

  double wins = 0;
  std::vector<Card> board;
  std::vector<Card> hand;
  for (int it = 0; it < iterations; ++it) {
    // Частичная тасовка: нужны только первые need карт.
    for (int k = 0; k < need; ++k) {
      std::uniform_int_distribution<int> pick(k, static_cast<int>(rest.size()) - 1);
      std::swap(rest[k], rest[pick(rng_)]);
    }
    board = board_;
    for (int k = 0; k < need_board; ++k) board.push_back(rest[k]);

    hand = me.hole;
    hand.insert(hand.end(), board.begin(), board.end());
    const HandScore mine = Best(hand).score;
    HandScore best_other = 0;
    int ties = 0;
    for (int o = 0; o < opponents; ++o) {
      hand = {rest[need_board + 2 * o], rest[need_board + 2 * o + 1]};
      hand.insert(hand.end(), board.begin(), board.end());
      const HandScore theirs = Best(hand).score;
      if (theirs > best_other) {
        best_other = theirs;
        ties = 0;
      }
      if (theirs == mine) ++ties;
    }
    if (mine > best_other) {
      wins += 1.0;
    } else if (mine == best_other) {
      wins += 1.0 / (ties + 1);
    }
  }
  return wins / iterations;
}

void Table::BotAct(TimePoint now) {
  const int i = actor_;
  const auto o = OptionsFor(i);
  const double equity = Equity(i, kBotEquityIterations);
  const int opponents = std::max(1, CountIf(&Table::InHand) - 1);
  // Сила относительно честной доли: 1.0 — середняк против стольких соперников.
  const double strength = equity * (opponents + 1);
  const Chips pot = Pot();
  const double pot_odds = o.to_call > 0 ? static_cast<double>(o.to_call) / static_cast<double>(pot + o.to_call) : 0;
  std::uniform_real_distribution<double> coin(0.0, 1.0);
  const double r = coin(rng_);

  const auto raise_to = [&](double pot_fraction) {
    const Chips size = static_cast<Chips>(static_cast<double>(pot + o.to_call) * pot_fraction);
    return std::clamp(current_bet_ + std::max(size, min_raise_), o.min_raise_to, o.max_raise_to);
  };

  Action action = Action::kFold;
  Chips to = 0;
  if (o.can_raise && strength >= 1.7 && r < 0.85) {
    action = Action::kRaise;
    to = raise_to(r < 0.3 ? 1.0 : 0.66);
    if (equity > 0.85 && r < 0.15) to = o.max_raise_to;
  } else if (o.can_raise && strength >= 1.35 && r < 0.45) {
    action = Action::kRaise;
    to = raise_to(0.5);
  } else if (o.can_check) {
    action = (o.can_raise && r < 0.07) ? Action::kRaise : Action::kCheck;  // изредка блеф
    to = raise_to(0.5);
  } else if (equity >= pot_odds + 0.04 || (r < 0.04 && o.to_call * 8 < seats_[i]->stack)) {
    action = Action::kCall;
  }
  Apply(i, action, to, now);
}

// ----------------------------------------------------------------- состояние

json::Value Table::Snapshot(std::int64_t viewer, TimePoint now, bool god, const std::string& lang) const {
  json::ValueBuilder b(json::Type::kObject);
  b["type"] = "table";
  b["id"] = config_.id;
  b["name"] = config_.name;
  b["sb"] = config_.small_blind;
  b["bb"] = config_.big_blind;
  b["ante"] = config_.ante;
  b["maxSeats"] = config_.max_seats;
  b["minBuyin"] = config_.min_buyin;
  b["maxBuyin"] = config_.max_buyin;
  b["private"] = config_.is_private;
  b["turnMs"] = static_cast<std::int64_t>(config_.turn_time.count());
  b["hand"] = hand_no_;
  b["street"] = StreetName(street_);
  b["version"] = version_;
  if (config_.arena) {
    b["arena"]["live"] = Live(now);
    b["arena"]["paused"] = paused_;
    b["arena"]["reason"] = pause_reason_;
  }

  json::ValueBuilder board(json::Type::kArray);
  for (Card c : board_) board.PushBack(CardName(c));
  b["board"] = std::move(board);

  const Chips pot = Pot();
  Chips on_street = 0;
  for (const auto& s : seats_) {
    if (s && s->in_hand) on_street += s->bet;
  }
  b["pot"] = pot;
  b["potCollected"] = pot - on_street;
  b["currentBet"] = current_bet_;
  b["button"] = button_;
  b["actor"] = pending_ == Pending::kNone ? actor_ : -1;
  b["turnLeftMs"] = actor_ >= 0 ? Ms(actor_started_ + config_.turn_time - now) : 0;

  const int me = FindSeat(viewer);
  const std::vector<double> equity = god ? Equities() : std::vector<double>();
  json::ValueBuilder seats(json::Type::kArray);
  for (int i = 0; i < static_cast<int>(seats_.size()); ++i) {
    if (!seats_[i]) {
      seats.PushBack(json::ValueBuilder(json::Type::kNull));
      continue;
    }
    const auto& s = *seats_[i];
    json::ValueBuilder v(json::Type::kObject);
    v["seat"] = i;
    v["name"] = s.player.name;
    v["avatar"] = s.player.avatar;
    v["bot"] = s.player.bot;
    v["agent"] = s.player.agent;
    v["me"] = i == me;
    v["stack"] = s.stack;
    v["bet"] = s.bet;
    v["folded"] = s.folded;
    v["allIn"] = s.all_in;
    v["sittingOut"] = s.sitting_out;
    v["inHand"] = s.in_hand;
    v["leaving"] = s.leaving;
    v["lastAction"] = s.last_action;
    v["won"] = s.won;
    if (s.mucked) v["mucked"] = true;
    json::ValueBuilder cards(json::Type::kArray);
    if (god && s.in_hand) {
      for (Card c : s.hole) cards.PushBack(CardName(c));  // зритель арены видит всё
    } else if (s.in_hand && !s.folded) {
      const bool open = i == me || s.show_cards;
      for (Card c : s.hole) cards.PushBack(open ? CardName(c) : std::string("xx"));
    } else if (s.in_hand && i == me) {
      for (Card c : s.hole) cards.PushBack(CardName(c));  // свои сброшенные видно тусклыми
    }
    v["cards"] = std::move(cards);
    if (!s.thought.empty()) {
      v["thought"] = s.thought;
      v["thoughtId"] = s.thought_id;
    }
    if (!equity.empty() && equity[i] >= 0) v["equity"] = equity[i];
    if (s.show_cards && !s.hand_name.empty()) {
      v["handName"] = s.hand_name;
      json::ValueBuilder best(json::Type::kArray);
      for (Card c : s.best) best.PushBack(CardName(c));
      v["best"] = std::move(best);
    }
    seats.PushBack(std::move(v));
  }
  b["seats"] = std::move(seats);

  json::ValueBuilder results(json::Type::kArray);
  for (const auto& r : results_) {
    json::ValueBuilder v(json::Type::kObject);
    v["amount"] = r.amount;
    v["hand"] = r.hand;
    json::ValueBuilder winners(json::Type::kArray);
    for (int w : r.winners) winners.PushBack(w);
    v["winners"] = std::move(winners);
    results.PushBack(std::move(v));
  }
  b["results"] = std::move(results);

  json::ValueBuilder log(json::Type::kArray);
  for (const auto& l : log_) {
    json::ValueBuilder v(json::Type::kObject);
    v["id"] = l.id;
    v["text"] = l.text;
    log.PushBack(std::move(v));
  }
  b["log"] = std::move(log);

  json::ValueBuilder chat(json::Type::kArray);
  for (const auto& c : chat_) {
    json::ValueBuilder v(json::Type::kObject);
    v["id"] = c.id;
    v["name"] = c.name;
    v["text"] = c.text;
    v["me"] = c.user_id == viewer;
    chat.PushBack(std::move(v));
  }
  b["chat"] = std::move(chat);

  if (god) {
    json::ValueBuilder speech(json::Type::kArray);
    for (const auto& l : speech_) {
      if (l.lang != lang) continue;
      json::ValueBuilder v(json::Type::kObject);
      v["id"] = l.id;
      v["who"] = l.who;
      v["kind"] = l.kind;
      v["text"] = l.text;
      v["ms"] = l.ms;
      v["audio"] = l.audio;
      if (!l.scene.empty()) v["scene"] = l.scene;
      if (!l.emo.empty()) v["emo"] = l.emo;
      if (l.cut) v["cut"] = true;
      speech.PushBack(std::move(v));
    }
    b["speech"] = std::move(speech);
  }

  json::ValueBuilder you(json::Type::kObject);
  you["seat"] = me;
  if (me >= 0) {
    const auto& s = *seats_[me];
    const auto o = OptionsFor(me);
    you["myTurn"] = o.my_turn;
    you["toCall"] = o.to_call;
    you["canCheck"] = o.can_check;
    you["canRaise"] = o.can_raise;
    you["minRaiseTo"] = o.min_raise_to;
    you["maxRaiseTo"] = o.max_raise_to;
    you["stack"] = s.stack;
    you["sittingOut"] = s.sitting_out;
    you["canTopUp"] = !(HandRunning() && s.in_hand) && s.stack < config_.max_buyin;
  }
  b["you"] = std::move(you);
  return b.ExtractValue();
}

}  // namespace poker
