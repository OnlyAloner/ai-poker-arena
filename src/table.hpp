#pragma once

// Стол безлимитного техасского холдема — чистая логика без сети и потоков.
//
// Все команды принимают текущее время снаружи, а таймеры (ход игрока, пауза
// перед следующей улицей, пауза между раздачами) отдаются наружу через
// NextDeadline(): комната ждёт до этого момента и зовёт Tick(). Так логику
// можно гонять в тестах со своими часами.
//
// Деньги стол не трогает: он только сообщает эффекты (вернуть фишки на
// баланс, сколько у игрока на столе, итог раздачи), а комната переносит их в
// хранилище игроков.

#include <chrono>
#include <cstdint>
#include <deque>
#include <optional>
#include <random>
#include <string>
#include <utility>
#include <vector>

#include <userver/formats/json/value.hpp>

#include "cards.hpp"
#include "hand_record.hpp"

namespace poker {

using Clock = std::chrono::steady_clock;
using TimePoint = Clock::time_point;
using Chips = std::int64_t;

struct PlayerInfo {
  std::int64_t id = 0;
  std::string name;
  std::string avatar;
  bool bot = false;
  // ИИ-агент снаружи (арена): ходит через /api/arena, фишки не с баланса.
  bool agent = false;

  bool Human() const { return !bot && !agent; }
};

struct TableConfig {
  std::string id;
  std::string name;
  Chips small_blind = 10;
  Chips big_blind = 20;
  int max_seats = 6;
  Chips min_buyin = 400;
  Chips max_buyin = 2000;
  bool is_private = false;
  std::int64_t owner = 0;
  std::chrono::milliseconds turn_time{25000};
  // Паузы, чтобы глаз успевал за столом; в тестах — нули.
  std::chrono::milliseconds street_pause{700};
  std::chrono::milliseconds runout_pause{1400};
  // Олл-ин, раскрут борда: пауза перед ривером и между ривером и вскрытием —
  // под медленный ривер на трансляции. Ноль — как runout_pause / сразу вскрытие.
  std::chrono::milliseconds runout_river_pause{0};
  std::chrono::milliseconds runout_reveal_pause{0};
  // Арена: раннер придерживает раскрут, пока комментаторы договаривают
  // (HoldRunout), но не дольше этого сверх обычной паузы. Ноль — не ждать.
  std::chrono::milliseconds runout_hold_max{0};
  std::chrono::milliseconds showdown_pause{5000};
  std::chrono::milliseconds fold_win_pause{2500};
  std::chrono::milliseconds start_pause{2000};
  std::chrono::milliseconds bot_think_min{900};
  std::chrono::milliseconds bot_think_max{2600};
  std::chrono::seconds sit_out_kick{300};
  std::chrono::seconds busted_kick{120};
  // Арена: садятся только агенты, раздачи идут без людей, пока стол смотрят
  // и агенты не на паузе; вылетевший агент докупается сам.
  bool arena = false;
  // Журнал, ходы и комбинации — по-английски (арена идёт в эфир на английском).
  bool english = false;
  // Турнир: без докупки, вылетевший уходит из-за стола; анте большого блайнда —
  // мёртвые деньги в основном банке.
  bool tournament = false;
  Chips ante = 0;
};

enum class Action { kFold, kCheck, kCall, kRaise, kAllIn };

enum class Street { kWaiting, kPreflop, kFlop, kTurn, kRiver, kShowdown };

struct Effect {
  enum class Kind {
    kRefund,      // игрок ушёл: amount фишек вернуть на баланс
    kInPlay,      // сейчас на столе у игрока amount (на случай падения)
    kHandResult,  // раздача сыграна: amount — чистый итог (+ выиграл, − проиграл)
    kAgentHand,   // агент сыграл раздачу: amount — его итог
    kAgentRebuy,  // агент вылетел и докупился на amount
  };
  Kind kind;
  std::int64_t user_id;
  Chips amount;
};

struct Seat {
  PlayerInfo player;
  Chips stack = 0;
  Chips start_stack = 0;  // стек в начале раздачи — для итога
  Chips bet = 0;          // поставлено на этой улице
  Chips committed = 0;    // поставлено за раздачу
  Chips won = 0;          // выиграно в этой раздаче
  Chips refunded = 0;     // ушёл посреди раздачи: столько уже вернули на баланс
  bool in_hand = false;   // получил карты в этой раздаче
  bool folded = false;
  bool all_in = false;
  bool acted = false;     // ходил после последнего полного рейза
  bool sitting_out = false;
  bool leaving = false;   // ушёл посреди раздачи; место освободится в конце
  bool show_cards = false;
  bool mucked = false;    // на вскрытии проиграл и сбросил карты, не показав
  int timeouts = 0;
  std::vector<Card> hole;
  std::string last_action;
  std::string hand_name;  // комбинация на вскрытии
  std::vector<Card> best;
  std::string thought;    // мысль агента вслух к последнему ходу
  std::int64_t thought_id = 0;
  TimePoint idle_since{};  // когда сел в «отошёл» или остался без фишек
};

struct ActionOptions {
  bool my_turn = false;
  Chips to_call = 0;
  bool can_check = false;
  bool can_raise = false;
  Chips min_raise_to = 0;
  Chips max_raise_to = 0;
};

class Table {
 public:
  explicit Table(TableConfig config);

  const TableConfig& Config() const { return config_; }

  // Ошибка — текст для игрока, успех — nullopt.
  std::optional<std::string> Sit(const PlayerInfo& player, int seat, Chips buyin, TimePoint now);
  std::optional<std::string> TopUp(std::int64_t user_id, Chips amount, TimePoint now);
  // Встать из-за стола. Возвращает фишки, которые уходят на баланс.
  Chips Leave(std::int64_t user_id, TimePoint now);
  std::optional<std::string> Act(std::int64_t user_id, Action action, Chips raise_to, TimePoint now);
  std::optional<std::string> SetSittingOut(std::int64_t user_id, bool sitting_out, TimePoint now);
  std::optional<std::string> AddBot(const PlayerInfo& bot, TimePoint now);
  void Chat(const PlayerInfo& from, std::string text);

  // Арена. Новая раздача начнётся, только пока now < live_until и нет паузы.
  void SetLive(TimePoint until, TimePoint now);
  void SetPaused(bool paused, std::string reason, TimePoint now);
  bool Live(TimePoint now) const { return !paused_ && now < live_until_; }
  void SetThought(std::int64_t user_id, std::string text);
  // Реплика трансляции (мысль агента, слова комментатора): попадает в снимок
  // зрителя в общем порядке с журналом. Возвращает её номер.
  // scene — что показать на экране перерыва, пока реплика звучит; emo — с каким
  // лицом её говорят (эмоция из tv-faces.js, пусто — спокойно).
  // cut — реплика перебивает ту, что звучит, а неозвученные до неё снимаются
  // (карта раскрута: она важнее недоговорённого про прошлую улицу).
  // lang — дорожка эфира ("en", "ru"): у каждого языка свои комментаторы.
  std::int64_t AddSpeech(const std::string& who, const std::string& kind, std::string text, std::int64_t ms,
                         bool audio, std::string scene = {}, std::string emo = {}, bool cut = false,
                         std::string lang = "en");
  // Олл-ин, раскрут: следующую карту (или вскрытие) — не раньше until, комментатор
  // ещё говорит. Не дальше runout_hold_max сверх обычной паузы; true — придержали.
  bool HoldRunout(TimePoint until);
  // Турнир: блайнды и анте со следующей раздачи, строка дилера в журнал,
  // пересадка к новому турниру (и счёт раздач с первой), баттон перед первой раздачей.
  void SetBlinds(Chips small_blind, Chips big_blind, Chips ante);
  void Announce(std::string line);
  void ClearSeats();
  void SetButton(int seat) { button_ = seat; }
  // Запись последней сыгранной раздачи (для турнира), забирается один раз.
  std::optional<HandRecord> TakeHandRecord() { return std::exchange(record_, std::nullopt); }
  // Сила руки агента против случайных рук оставшихся соперников и что уже собрано.
  double StrengthFor(int seat);
  std::string MadeHand(int seat) const;
  // Шансы на победу каждого, кто в раздаче (−1 — не в раздаче); карты всех
  // видны, поэтому считаем честно: перебор досдач или Монте-Карло до флопа.
  std::vector<double> Equities() const;

  std::optional<TimePoint> NextDeadline() const;
  void Tick(TimePoint now);

  // god — взгляд зрителя арены: карты всех открыты, есть шансы на победу;
  // реплики комментаторов — только дорожки lang.
  USERVER_NAMESPACE::formats::json::Value Snapshot(std::int64_t viewer, TimePoint now, bool god = false,
                                                   const std::string& lang = "en") const;
  std::vector<Effect> TakeEffects();

  // Для лобби и уборки.
  int SeatedCount() const;
  int HumanCount() const;
  int BotCount() const;
  int FindSeat(std::int64_t user_id) const;
  std::int64_t Version() const { return version_; }
  std::int64_t HandNo() const { return hand_no_; }
  Street CurrentStreet() const { return street_; }
  bool HandRunning() const { return street_ != Street::kWaiting; }
  ActionOptions OptionsFor(int seat) const;

  // Для тестов.
  Deck& MutableDeck() { return deck_; }
  const std::optional<Seat>& SeatAt(int i) const { return seats_[i]; }
  const std::vector<Card>& Board() const { return board_; }
  int Actor() const { return actor_; }
  int Button() const { return button_; }
  Chips Pot() const;
  Chips CurrentBet() const { return current_bet_; }
  void SetStackForTest(int seat, Chips stack) { seats_[seat]->stack = stack; }
  // Следующая раздача пойдёт с этих карт сверху колоды.
  void RigNextHand(std::vector<Card> cards) { rigged_ = std::move(cards); }

 private:
  enum class Pending { kNone, kStartHand, kNextStreet, kShowdown, kFinishHand };

  bool Occupied(int i) const { return seats_[i].has_value(); }
  bool InHand(int i) const;   // в раздаче и не сбросил
  bool CanAct(int i) const;   // в раздаче, не сбросил и не олл-ин
  bool Ready(int i) const;    // готов получить карты в следующей раздаче
  bool CanStart(TimePoint now) const;  // можно ли начинать раздачу
  int NextSeat(int from, bool (Table::*pred)(int) const) const;
  int CountIf(bool (Table::*pred)(int) const) const;

  void Touch() { ++version_; }
  // Строка на языке стола и сумма в его записи: «10 000» или «10,000».
  const char* L(const char* ru, const char* en) const { return config_.english ? en : ru; }
  std::string Amount(Chips amount) const;
  void Log(std::string line);
  void MaybeScheduleStart(TimePoint now);
  void StartHand(TimePoint now);
  void PostBlind(int seat, Chips amount, const char* label);
  void Apply(int seat, Action action, Chips raise_to, TimePoint now);
  void Continue(int after, TimePoint now);
  bool RoundComplete() const;
  void SetActor(int seat, TimePoint now);
  void ReturnUncalled();
  void EndStreet(TimePoint now);
  void NextStreet(TimePoint now);
  void Showdown(TimePoint now);
  void AwardToLast(TimePoint now);
  void FinishHand(TimePoint now);
  void RemoveSeat(int seat, TimePoint now);
  void KickIdle(TimePoint now);
  void Timeout(TimePoint now);
  void BotAct(TimePoint now);
  double Equity(int seat, int iterations);

  TableConfig config_;
  std::vector<std::optional<Seat>> seats_;
  Deck deck_;
  std::vector<Card> board_;
  Street street_ = Street::kWaiting;
  int button_ = -1;
  int actor_ = -1;
  TimePoint actor_started_{};
  TimePoint actor_deadline_{};
  Chips current_bet_ = 0;
  Chips min_raise_ = 0;  // размер последнего полного рейза
  Pending pending_ = Pending::kNone;
  TimePoint pending_at_{};
  TimePoint pending_base_{};  // когда открыть бы раскрут без HoldRunout
  bool runout_ = false;  // все, кто может ставить, уже олл-ин — карты открыты
  int aggressor_ = -1;   // кто последним ставил на этой улице — на вскрытии открывает первым
  std::int64_t hand_no_ = 0;
  std::int64_t version_ = 0;

  struct Line {
    std::int64_t id;
    std::string text;
  };
  struct ChatLine {
    std::int64_t id;
    std::int64_t user_id;
    std::string name;
    std::string text;
  };
  std::deque<Line> log_;
  std::deque<ChatLine> chat_;
  struct SpeechLine {
    std::int64_t id;
    std::string who;
    std::string kind;
    std::string text;
    std::int64_t ms;
    bool audio;
    std::string scene;
    std::string emo;
    bool cut;
    std::string lang;
  };
  std::deque<SpeechLine> speech_;
  std::int64_t seq_ = 0;

  struct PotResult {
    Chips amount;
    std::vector<int> winners;
    std::string hand;
  };
  std::vector<PotResult> results_;

  std::vector<Effect> effects_;
  std::vector<Card> rigged_;
  std::mt19937 rng_;

  // Турнир.
  Chips dead_ = 0;                    // анте этой раздачи — в основной банк
  std::vector<double> allin_equity_;  // шансы в момент, когда все ушли в олл-ин
  std::string allin_street_;
  std::int64_t hand_log_from_ = 0;    // с какого номера строки журнала идёт раздача
  std::optional<HandRecord> record_;
  void RecordHand();

  // Арена.
  TimePoint live_until_{};
  bool paused_ = false;
  std::string pause_reason_;
  mutable std::uint64_t equity_key_ = 0;
  mutable std::vector<double> equity_;
};

std::string ChipsText(Chips amount);

}  // namespace poker
