#include "lobby.hpp"

#include <algorithm>
#include <mutex>
#include <random>

#include <userver/engine/async.hpp>
#include <userver/engine/task/cancel.hpp>
#include <userver/formats/json/serialize.hpp>
#include <userver/formats/json/value_builder.hpp>
#include <userver/logging/log.hpp>

#include "auth.hpp"
#include "utf8.hpp"

namespace poker {

namespace engine = USERVER_NAMESPACE::engine;
namespace json = USERVER_NAMESPACE::formats::json;

namespace {

// Столько стол-арена играет после последнего взгляда зрителя или раннера.
constexpr auto kViewerGrace = std::chrono::seconds(90);
constexpr auto kRunnerGrace = std::chrono::seconds(20);

constexpr auto kPrivateTableTtl = std::chrono::minutes(15);

std::int64_t WallMs() {
  return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch())
      .count();
}
constexpr int kMaxPrivatePerOwner = 3;

const char* kBotNames[] = {"Бот Лёва", "Бот Маша", "Бот Тимур", "Бот Сева",
                           "Бот Нигора", "Бот Паша", "Бот Дина", "Бот Азиз"};

}  // namespace

// ---------------------------------------------------------------- Subscriber

void Subscriber::Notify() {
  dirty_.store(true);
  event_.Send();
}

void Subscriber::Push(std::string message) {
  {
    std::lock_guard lock(mutex_);
    messages_.push_back(std::move(message));
    while (messages_.size() > 50) messages_.pop_front();
  }
  event_.Send();
}

bool Subscriber::WaitUntil(engine::Deadline deadline) { return event_.WaitForEventUntil(deadline); }

std::deque<std::string> Subscriber::TakeMessages() {
  std::lock_guard lock(mutex_);
  std::deque<std::string> out;
  out.swap(messages_);
  return out;
}

// ---------------------------------------------------------------------- Room

Room::Room(TableConfig config, UserStore& store, ArenaStats* arena, Tournament* tournament)
    : config_(config), store_(store), table_(std::move(config)), arena_(arena), tour_(tournament) {
  task_ = engine::CriticalAsyncNoTracing([this] { Loop(); });
}

Room::~Room() { task_.SyncCancel(); }

void Room::Loop() {
  std::unique_lock lock(mutex_);
  while (!engine::current_task::ShouldCancel()) {
    const auto deadline = table_.NextDeadline();
    if (deadline) {
      if (*deadline > Clock::now()) {
        [[maybe_unused]] auto status = cv_.WaitUntil(lock, engine::Deadline::FromTimePoint(*deadline));
      }
    } else {
      [[maybe_unused]] auto status = cv_.Wait(lock);
    }
    if (engine::current_task::ShouldCancel()) break;
    const auto version = table_.Version();
    try {
      table_.Tick(Clock::now());
    } catch (const std::exception& e) {
      LOG_ERROR() << "table " << config_.id << " tick failed: " << e.what();
    }
    AfterChange(version);
  }
}

void Room::AfterChange(std::int64_t old_version) {
  for (const auto& e : table_.TakeEffects()) {
    switch (e.kind) {
      case Effect::Kind::kRefund:
        store_.Credit(e.user_id, e.amount);
        store_.ClearInPlay(e.user_id, config_.id);
        break;
      case Effect::Kind::kInPlay:
        store_.SetInPlay(e.user_id, config_.id, e.amount);
        break;
      case Effect::Kind::kHandResult:
        store_.HandResult(e.user_id, e.amount);
        break;
      case Effect::Kind::kAgentHand:
        if (arena_ && agent_keys_.count(e.user_id)) arena_->Hand(agent_keys_[e.user_id], e.amount);
        break;
      case Effect::Kind::kAgentRebuy:
        if (arena_ && agent_keys_.count(e.user_id)) arena_->Rebuy(agent_keys_[e.user_id]);
        break;
    }
  }
  if (auto record = table_.TakeHandRecord(); record && tour_) TournamentHand(std::move(*record));
  if (table_.Version() == old_version) return;
  subs_.erase(std::remove_if(subs_.begin(), subs_.end(), [](const auto& w) { return w.expired(); }), subs_.end());
  for (const auto& weak : subs_) {
    if (auto sub = weak.lock()) sub->Notify();
  }
  cv_.NotifyAll();  // таймер пересчитает, до какого момента спать
}

std::optional<std::string> Room::Sit(const User& user, int seat, Chips buyin) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  if (table_.FindSeat(user.id) >= 0) return "Вы уже сидите за этим столом";
  if (buyin < config_.min_buyin || buyin > config_.max_buyin) {
    return "Бай-ин — от " + ChipsText(config_.min_buyin) + " до " + ChipsText(config_.max_buyin);
  }
  if (!store_.Debit(user.id, buyin)) {
    const auto fresh = store_.Get(user.id);
    return "Не хватает фишек: на балансе " + ChipsText(fresh ? fresh->balance : 0);
  }
  PlayerInfo player{user.id, user.DisplayName(), user.photo_url, false};
  if (auto error = table_.Sit(player, seat, buyin, Clock::now())) {
    store_.Credit(user.id, buyin);
    return error;
  }
  AfterChange(version);
  return std::nullopt;
}

std::optional<std::string> Room::Leave(std::int64_t user_id) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  if (table_.FindSeat(user_id) < 0) return "Вы не за столом";
  table_.Leave(user_id, Clock::now());
  AfterChange(version);
  return std::nullopt;
}

std::optional<std::string> Room::Act(std::int64_t user_id, Action action, Chips raise_to) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  auto error = table_.Act(user_id, action, raise_to, Clock::now());
  AfterChange(version);
  return error;
}

std::optional<std::string> Room::SitOut(std::int64_t user_id, bool sitting_out) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  auto error = table_.SetSittingOut(user_id, sitting_out, Clock::now());
  AfterChange(version);
  return error;
}

std::optional<std::string> Room::TopUp(std::int64_t user_id, Chips amount) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  if (table_.FindSeat(user_id) < 0) return "Вы не за столом";
  if (amount <= 0) return "Сколько докупить?";
  if (!store_.Debit(user_id, amount)) return "Не хватает фишек на балансе";
  if (auto error = table_.TopUp(user_id, amount, Clock::now())) {
    store_.Credit(user_id, amount);
    return error;
  }
  AfterChange(version);
  return std::nullopt;
}

std::optional<std::string> Room::AddBot(std::int64_t user_id) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  if (table_.FindSeat(user_id) < 0) return "Позвать бота может только тот, кто сидит за столом";
  // Имя — первое, которого сейчас нет за столом.
  std::string name = "Бот";
  for (const char* candidate : kBotNames) {
    bool taken = false;
    for (int i = 0; i < config_.max_seats; ++i) {
      const auto& s = table_.SeatAt(i);
      if (s && s->player.name == candidate) taken = true;
    }
    if (!taken) {
      name = candidate;
      break;
    }
  }
  PlayerInfo bot{-(++bot_seq_), name, "", true};
  auto error = table_.AddBot(bot, Clock::now());
  AfterChange(version);
  return error;
}

std::optional<std::string> Room::Chat(const User& user, std::string text) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  table_.Chat(PlayerInfo{user.id, user.DisplayName(), user.photo_url, false}, std::move(text));
  AfterChange(version);
  return std::nullopt;
}

std::string Room::SnapshotFor(std::int64_t user_id) const {
  json::Value snapshot;
  {
    std::lock_guard lock(mutex_);
    snapshot = table_.Snapshot(user_id, Clock::now());
  }
  json::ValueBuilder b(snapshot);
  const auto user = store_.Get(user_id);
  b["balance"] = user ? user->balance : 0;
  return json::ToString(b.ExtractValue());
}

// --------------------------------------------------------------------- арена

void Room::ArenaTouch(bool viewer) {
  const auto now = Clock::now();
  (viewer ? viewers_until_ : runner_until_) = now + (viewer ? kViewerGrace : kRunnerGrace);
  table_.SetLive(std::min(viewers_until_, runner_until_), now);
  if (tour_) TournamentTick(now);
}

// ------------------------------------------------------------------- турнир

std::int64_t Room::AgentId(const std::string& key) {
  auto [it, fresh] = agent_ids_.try_emplace(key, -1000 - static_cast<std::int64_t>(agent_ids_.size()));
  agent_keys_[it->second] = key;
  return it->second;
}

void Room::TournamentTick(TimePoint now) {
  if (table_.HandRunning()) return;
  // Турнир идёт, а за столом никого (сервис перезапустился) — вернуть игроков с их стеками.
  if (tour_->Running() && table_.SeatedCount() == 0) {
    if (auto resume = tour_->Resume()) {
      bool known = true;
      for (const auto& s : resume->seats) known = known && agent_ids_.count(s.key) > 0;
      if (known) TournamentSeat(*resume, now);
    }
    return;
  }
  thread_local std::mt19937 rng{std::random_device{}()};
  if (auto start = tour_->MaybeStart(WallMs(), table_.Live(now), rng())) {
    table_.ClearSeats();
    TournamentSeat(*start, now);
  }
}

void Room::TournamentSeat(const Tournament::Start& start, TimePoint now) {
  table_.SetBlinds(start.level.sb, start.level.bb, start.level.ante);
  if (start.button >= 0) table_.SetButton(start.button);
  for (const auto& s : start.seats) {
    const std::int64_t id = AgentId(s.key);
    if (table_.FindSeat(id) >= 0) continue;
    if (auto error = table_.Sit(PlayerInfo{id, s.name, s.key, false, true}, s.seat, s.stack, now)) {
      LOG_ERROR() << "tournament: cannot seat " << s.key << ": " << *error;
    }
  }
}

void Room::TournamentHand(HandRecord record) {
  for (auto& p : record.players) {
    const auto it = agent_keys_.find(p.id);
    if (it != agent_keys_.end()) p.key = it->second;
  }
  const auto out = tour_->OnHand(record, WallMs());
  if (out.blinds) table_.SetBlinds(out.blinds->sb, out.blinds->bb, out.blinds->ante);
  for (const auto& line : out.announce) table_.Announce(line);
}

void Room::ArenaStartSoon() {
  std::lock_guard lock(mutex_);
  if (!tour_) return;
  const auto version = table_.Version();
  tour_->StartSoon(WallMs());
  ArenaTouch(false);
  AfterChange(version);
}

std::optional<std::string> Room::TakeTournamentSave() {
  std::lock_guard lock(mutex_);
  if (!tour_ || !tour_->TakeDirty()) return std::nullopt;
  return tour_->Serialize();
}

std::optional<std::string> Room::ArenaLineup(const std::vector<AgentSpec>& agents) {
  std::lock_guard lock(mutex_);
  if (!config_.arena) return "Это не арена";
  const auto version = table_.Version();
  const auto now = Clock::now();
  if (tour_) {
    // Турнир сам решает, кого и когда сажать; здесь только запомнить состав.
    std::vector<Tournament::Entrant> roster;
    for (const auto& a : agents) {
      AgentId(a.key);
      profiles_[a.key] = a.profile;
      if (arena_) arena_->Describe(a.key, a.name, a.model);
      roster.push_back({a.key, a.name});
    }
    tour_->Register(roster, WallMs());
    ArenaTouch(false);
    AfterChange(version);
    return std::nullopt;
  }
  // Кого нет в новом составе — из-за стола.
  for (const auto& [key, id] : agent_ids_) {
    const bool keep = std::any_of(agents.begin(), agents.end(), [&](const AgentSpec& a) { return a.key == key; });
    if (!keep && table_.FindSeat(id) >= 0) table_.Leave(id, now);
  }
  for (const auto& a : agents) {
    auto [it, fresh] = agent_ids_.try_emplace(a.key, -1000 - static_cast<std::int64_t>(agent_ids_.size()));
    agent_keys_[it->second] = a.key;
    profiles_[a.key] = a.profile;
    if (arena_) arena_->Describe(a.key, a.name, a.model);
    if (table_.FindSeat(it->second) >= 0) continue;
    int seat = -1;
    for (int i = 0; i < config_.max_seats && seat < 0; ++i) {
      if (!table_.SeatAt(i)) seat = i;
    }
    if (seat < 0) break;
    table_.Sit(PlayerInfo{it->second, a.name, a.key, false, true}, seat, config_.max_buyin, now);
  }
  ArenaTouch(false);
  AfterChange(version);
  return std::nullopt;
}

std::optional<std::string> Room::ArenaAct(const std::string& key, Action action, Chips raise_to, std::string thought,
                                          std::string say) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  const auto it = agent_ids_.find(key);
  if (it == agent_ids_.end()) return "Нет такого агента";
  const std::int64_t id = it->second;
  const int seat = table_.FindSeat(id);
  if (seat < 0) return "Агент не за столом";
  const PlayerInfo player = table_.SeatAt(seat)->player;
  const auto now = Clock::now();
  auto error = table_.Act(id, action, raise_to, now);
  if (!error) {
    table_.SetThought(id, std::move(thought));
    table_.Chat(player, std::move(say));
  }
  ArenaTouch(false);
  AfterChange(version);
  return error;
}

void Room::ArenaPause(bool paused, std::string reason) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  table_.SetPaused(paused, std::move(reason), Clock::now());
  ArenaTouch(false);
  AfterChange(version);
}

std::int64_t Room::ArenaSpeech(const std::string& who, const std::string& kind, std::string text, std::int64_t ms,
                               std::string audio, std::string scene, std::string emo, bool cut, std::string lang) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  const auto id = table_.AddSpeech(who, kind, std::move(text), ms, !audio.empty(), std::move(scene), std::move(emo),
                                   cut, std::move(lang));
  if (id && !audio.empty()) {
    audio_[id] = std::move(audio);
    while (audio_.size() > 80) audio_.erase(audio_.begin());
  }
  ArenaTouch(false);
  AfterChange(version);
  return id;
}

void Room::ArenaHold(std::int64_t ms) {
  std::lock_guard lock(mutex_);
  // Будить цикл стола не нужно: он проснётся к старому сроку, увидит новый и уснёт снова.
  table_.HoldRunout(Clock::now() + std::chrono::milliseconds(std::clamp<std::int64_t>(ms, 0, 10'000)));
}

void Room::ArenaMood(json::Value mood) {
  std::lock_guard lock(mutex_);
  mood_ = std::move(mood);
  ArenaTouch(false);
}

std::optional<std::string> Room::ArenaChat(const std::string& key, std::string text) {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  const auto it = agent_ids_.find(key);
  if (it == agent_ids_.end()) return "Нет такого агента";
  const int seat = table_.FindSeat(it->second);
  if (seat < 0) return "Агент не за столом";
  table_.Chat(table_.SeatAt(seat)->player, std::move(text));
  ArenaTouch(false);
  AfterChange(version);
  return std::nullopt;
}

std::optional<std::string> Room::ArenaAudio(std::int64_t id) const {
  std::lock_guard lock(mutex_);
  const auto it = audio_.find(id);
  if (it == audio_.end()) return std::nullopt;
  return it->second;
}

std::string Room::ArenaState() {
  std::lock_guard lock(mutex_);
  const auto version = table_.Version();
  ArenaTouch(false);
  AfterChange(version);
  const auto now = Clock::now();
  json::ValueBuilder b(json::Type::kObject);
  b["version"] = table_.Version();
  b["hand"] = table_.HandNo();
  b["live"] = table_.Live(now);
  // Какие дорожки эфира сейчас смотрят: раннер языка говорит, только когда его слушают.
  json::ValueBuilder watchers(json::Type::kObject);
  for (const auto& [lang, until] : lang_until_) watchers[lang] = now < until;
  b["watchers"] = std::move(watchers);
  const int actor = table_.Actor();
  if (actor >= 0 && table_.OptionsFor(actor).my_turn && table_.SeatAt(actor)->player.agent) {
    const std::int64_t id = table_.SeatAt(actor)->player.id;
    b["turn"]["key"] = agent_keys_[id];
    b["turn"]["seat"] = actor;
    b["turn"]["strength"] = table_.StrengthFor(actor);
    b["turn"]["made"] = table_.MadeHand(actor);
    b["view"] = table_.Snapshot(id, now);
  }
  // Раннеру как режиссёру трансляции — всё, что видит зритель (агентам это не уходит).
  b["table"] = table_.Snapshot(0, now, true);
  if (arena_) b["leaders"] = arena_->ToJson(config_.big_blind);
  json::ValueBuilder seats(json::Type::kObject);
  json::ValueBuilder registered(json::Type::kArray);
  for (const auto& [key, id] : agent_ids_) {
    seats[key] = table_.FindSeat(id);
    if (tour_ && tour_->Registered(key)) registered.PushBack(key);
  }
  b["seats"] = std::move(seats);
  if (tour_) {
    b["registered"] = std::move(registered);
    b["tournament"] = tour_->ToJson(WallMs());
  }
  return json::ToString(b.ExtractValue());
}

std::string Room::ArenaView(std::int64_t since_version, const std::string& lang) {
  json::Value snapshot;
  {
    std::lock_guard lock(mutex_);
    const auto version = table_.Version();
    ArenaTouch(true);
    lang_until_[lang] = Clock::now() + kViewerGrace;
    AfterChange(version);
    if (since_version == table_.Version()) return R"({"same":true})";
    snapshot = table_.Snapshot(0, Clock::now(), true, lang);
  }
  json::ValueBuilder b(snapshot);
  b["leaders"] = arena_ ? arena_->ToJson(config_.big_blind) : json::ValueBuilder(json::Type::kArray).ExtractValue();
  json::ValueBuilder profiles(json::Type::kObject);
  {
    std::lock_guard lock(mutex_);
    for (const auto& [key, profile] : profiles_) {
      if (!profile.IsMissing() && !profile.IsNull()) profiles[key] = profile;
    }
    if (mood_.IsObject()) b["mood"] = mood_;
  }
  b["profiles"] = std::move(profiles);
  if (tour_) {
    std::lock_guard lock(mutex_);
    b["tournament"] = tour_->ToJson(WallMs());
  }
  return json::ToString(b.ExtractValue());
}

json::Value Room::Info(std::int64_t viewer) const {
  std::lock_guard lock(mutex_);
  json::ValueBuilder b(json::Type::kObject);
  b["id"] = config_.id;
  b["arena"] = config_.arena;
  b["name"] = config_.name;
  b["sb"] = config_.small_blind;
  b["bb"] = config_.big_blind;
  b["maxSeats"] = config_.max_seats;
  b["minBuyin"] = config_.min_buyin;
  b["maxBuyin"] = config_.max_buyin;
  b["private"] = config_.is_private;
  b["mine"] = config_.owner == viewer && config_.is_private;
  b["seated"] = table_.SeatedCount();
  b["humans"] = table_.HumanCount();
  b["bots"] = table_.BotCount();
  b["running"] = table_.HandRunning();
  b["youSit"] = table_.FindSeat(viewer) >= 0;
  json::ValueBuilder names(json::Type::kArray);
  for (int i = 0; i < config_.max_seats; ++i) {
    const auto& s = table_.SeatAt(i);
    if (s && !s->leaving) names.PushBack(s->player.name);
  }
  b["players"] = std::move(names);
  std::size_t watchers = 0;
  for (const auto& w : subs_) watchers += w.expired() ? 0 : 1;
  b["watchers"] = watchers;
  return b.ExtractValue();
}

bool Room::IsSeated(std::int64_t user_id) const {
  std::lock_guard lock(mutex_);
  return table_.FindSeat(user_id) >= 0;
}

bool Room::Empty() const {
  std::lock_guard lock(mutex_);
  return table_.SeatedCount() == 0 && !table_.HandRunning();
}

void Room::Subscribe(const std::shared_ptr<Subscriber>& sub) {
  std::lock_guard lock(mutex_);
  subs_.push_back(sub);
  sub->Notify();
}

void Room::Unsubscribe(const Subscriber* sub) {
  std::lock_guard lock(mutex_);
  subs_.erase(std::remove_if(subs_.begin(), subs_.end(),
                             [sub](const auto& w) {
                               const auto locked = w.lock();
                               return !locked || locked.get() == sub;
                             }),
              subs_.end());
}

std::size_t Room::Watchers() const {
  std::lock_guard lock(mutex_);
  std::size_t n = 0;
  for (const auto& w : subs_) n += w.expired() ? 0 : 1;
  return n;
}

// --------------------------------------------------------------------- Lobby

void Lobby::AddPublic(TableConfig config, ArenaStats* arena, Tournament* tournament) {
  const std::string id = config.id;
  auto room = std::make_shared<Room>(std::move(config), store_, arena, tournament);
  std::lock_guard lock(mutex_);
  rooms_[id] = std::move(room);
  order_.push_back(id);
}

Lobby::Created Lobby::CreatePrivate(const User& owner, std::string name, Chips big_blind, int seats) {
  static const Chips kAllowedBlinds[] = {2, 10, 20, 50, 100, 200, 500, 1000};
  if (std::find(std::begin(kAllowedBlinds), std::end(kAllowedBlinds), big_blind) == std::end(kAllowedBlinds)) {
    return {{}, "Такого большого блайнда нет"};
  }
  if (seats != 2 && seats != 6 && seats != 9) return {{}, "Мест может быть 2, 6 или 9"};
  name = CleanText(name, 60);
  if (name.empty()) name = "Стол " + owner.DisplayName();

  TableConfig config;
  config.id = "p" + Auth::RandomHex(4);
  config.name = std::move(name);
  config.big_blind = big_blind;
  config.small_blind = big_blind / 2;
  config.max_seats = seats;
  config.min_buyin = big_blind * 20;
  config.max_buyin = big_blind * 100;
  config.is_private = true;
  config.owner = owner.id;

  {
    std::lock_guard lock(mutex_);
    int mine = 0;
    for (const auto& [_, room] : rooms_) {
      if (room->Config().is_private && room->Config().owner == owner.id) ++mine;
    }
    if (mine >= kMaxPrivatePerOwner) {
      return {{}, "Больше трёх своих столов держать нельзя"};
    }
  }
  const std::string id = config.id;
  auto room = std::make_shared<Room>(std::move(config), store_);
  std::lock_guard lock(mutex_);
  rooms_[id] = std::move(room);
  empty_since_[id] = Clock::now();
  return {id, {}};
}

std::shared_ptr<Room> Lobby::Find(const std::string& id) const {
  std::lock_guard lock(mutex_);
  const auto it = rooms_.find(id);
  return it == rooms_.end() ? nullptr : it->second;
}

json::Value Lobby::List(std::int64_t viewer) const {
  std::vector<std::shared_ptr<Room>> rooms;
  {
    std::lock_guard lock(mutex_);
    for (const auto& id : order_) rooms.push_back(rooms_.at(id));
    for (const auto& [id, room] : rooms_) {
      if (room->Config().is_private) rooms.push_back(room);
    }
  }
  json::ValueBuilder list(json::Type::kArray);
  for (const auto& room : rooms) {
    // Закрытый стол видят только хозяин и те, кто за ним сидит.
    if (room->Config().is_private && room->Config().owner != viewer && !room->IsSeated(viewer)) continue;
    list.PushBack(room->Info(viewer));
  }
  return list.ExtractValue();
}

void Lobby::Sweep() {
  std::vector<std::shared_ptr<Room>> doomed;
  {
    std::lock_guard lock(mutex_);
    const auto now = Clock::now();
    for (auto it = rooms_.begin(); it != rooms_.end();) {
      const auto& room = it->second;
      if (!room->Config().is_private) {
        ++it;
        continue;
      }
      if (!room->Empty() || room->Watchers() > 0) {
        empty_since_.erase(it->first);
        ++it;
        continue;
      }
      auto [since, inserted] = empty_since_.try_emplace(it->first, now);
      if (now - since->second >= kPrivateTableTtl) {
        doomed.push_back(room);
        empty_since_.erase(since);
        it = rooms_.erase(it);
      } else {
        ++it;
      }
    }
  }
  // Комнаты гасим вне мьютекса лобби: деструктор ждёт корутину стола.
  doomed.clear();
}

void Lobby::Clear() {
  std::map<std::string, std::shared_ptr<Room>> rooms;
  {
    std::lock_guard lock(mutex_);
    rooms.swap(rooms_);
    order_.clear();
  }
  rooms.clear();
}

}  // namespace poker
