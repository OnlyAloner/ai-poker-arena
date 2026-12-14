#pragma once

// Комнаты и лобби: живая обвязка вокруг Table.
//
// Комната держит стол под мьютексом, крутит таймер стола отдельной корутиной
// и будит подписчиков (открытые вебсокеты), когда на столе что-то поменялось.
// Подписчик сам забирает свежий снимок, поэтому медленный клиент не копит
// очередь: он просто получит последнее состояние.

#include <atomic>
#include <deque>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include <userver/engine/condition_variable.hpp>
#include <userver/engine/mutex.hpp>
#include <userver/engine/single_consumer_event.hpp>
#include <userver/engine/task/task_with_result.hpp>
#include <userver/formats/json/value.hpp>

#include "arena.hpp"
#include "table.hpp"
#include "tournament.hpp"
#include "users.hpp"

namespace poker {

class Subscriber {
 public:
  explicit Subscriber(std::int64_t user_id) : user_id_(user_id) {}

  std::int64_t UserId() const { return user_id_; }

  void Notify();
  void Push(std::string message);

  // Сторона вебсокета.
  bool WaitUntil(USERVER_NAMESPACE::engine::Deadline deadline);
  bool TakeDirty() { return dirty_.exchange(false); }
  std::deque<std::string> TakeMessages();

 private:
  const std::int64_t user_id_;
  USERVER_NAMESPACE::engine::SingleConsumerEvent event_;
  std::atomic<bool> dirty_{false};
  USERVER_NAMESPACE::engine::Mutex mutex_;
  std::deque<std::string> messages_;
};

class Room {
 public:
  // arena — итоги агентов, tournament — турниры; то и другое только у стола-арены.
  Room(TableConfig config, UserStore& store, ArenaStats* arena = nullptr, Tournament* tournament = nullptr);
  ~Room();

  Room(const Room&) = delete;
  Room& operator=(const Room&) = delete;

  const TableConfig& Config() const { return config_; }

  std::optional<std::string> Sit(const User& user, int seat, Chips buyin);
  std::optional<std::string> Leave(std::int64_t user_id);
  std::optional<std::string> Act(std::int64_t user_id, Action action, Chips raise_to);
  std::optional<std::string> SitOut(std::int64_t user_id, bool sitting_out);
  std::optional<std::string> TopUp(std::int64_t user_id, Chips amount);
  std::optional<std::string> AddBot(std::int64_t user_id);
  std::optional<std::string> Chat(const User& user, std::string text);

  std::string SnapshotFor(std::int64_t user_id) const;

  // Арена ИИ. Агентов сажает и водит раннер (arena/agents.py) по ключу.
  struct AgentSpec {
    std::string key;    // стабильное имя агента: по нему копятся итоги
    std::string name;   // как подписан за столом
    std::string model;  // кто за него думает
    USERVER_NAMESPACE::formats::json::Value profile;  // для трансляции: цвет, значок, характер
  };
  std::optional<std::string> ArenaLineup(const std::vector<AgentSpec>& agents);
  std::optional<std::string> ArenaAct(const std::string& key, Action action, Chips raise_to, std::string thought,
                                      std::string say);
  void ArenaPause(bool paused, std::string reason);
  // Реплика агента за столом вне хода (после раздачи): её видят и соперники.
  std::optional<std::string> ArenaChat(const std::string& key, std::string text);
  // Реплика трансляции со звуком (ogg) или без; звук отдаёт ArenaAudio по номеру.
  // scene — сцена экрана перерыва, пока реплика звучит; emo — лицо говорящего.
  // lang — дорожка эфира: у /tv?lang=ru свои комментаторы.
  std::int64_t ArenaSpeech(const std::string& who, const std::string& kind, std::string text, std::int64_t ms,
                           std::string audio, std::string scene = {}, std::string emo = {}, bool cut = false,
                           std::string lang = "en");
  // Раскрут олл-ина ждёт комментатора ещё ms (с потолком runout_hold_max).
  void ArenaHold(std::int64_t ms);
  // Настроение персонажей для трансляции (тильт): раннер присылает целиком,
  // зритель видит полем mood. Сервер в него не заглядывает.
  void ArenaMood(USERVER_NAMESPACE::formats::json::Value mood);
  // Следующий турнир — сейчас, не дожидаясь расписания.
  void ArenaStartSoon();
  // Состояние турнира для файла, если поменялось с прошлого раза.
  std::optional<std::string> TakeTournamentSave();
  std::optional<std::string> ArenaAudio(std::int64_t id) const;
  // Для раннера: чей ход и что видит этот агент (только свои карты).
  std::string ArenaState();
  // Для зрителей: все карты открыты, шансы, таблица. Раздачи идут, пока смотрят.
  // lang — чья дорожка комментаторов нужна; раннер видит в состоянии, какие смотрят.
  std::string ArenaView(std::int64_t since_version, const std::string& lang = "en");
  USERVER_NAMESPACE::formats::json::Value Info(std::int64_t viewer) const;
  bool IsSeated(std::int64_t user_id) const;
  bool Empty() const;

  void Subscribe(const std::shared_ptr<Subscriber>& sub);
  void Unsubscribe(const Subscriber* sub);
  std::size_t Watchers() const;

 private:
  void Loop();
  void AfterChange(std::int64_t old_version);

  const TableConfig config_;
  UserStore& store_;
  mutable USERVER_NAMESPACE::engine::Mutex mutex_;
  USERVER_NAMESPACE::engine::ConditionVariable cv_;
  Table table_;
  std::vector<std::weak_ptr<Subscriber>> subs_;
  std::int64_t bot_seq_ = 0;

  ArenaStats* arena_ = nullptr;
  std::map<std::string, std::int64_t> agent_ids_;
  std::map<std::int64_t, std::string> agent_keys_;
  std::map<std::string, USERVER_NAMESPACE::formats::json::Value> profiles_;
  USERVER_NAMESPACE::formats::json::Value mood_;
  std::map<std::int64_t, std::string> audio_;  // последние реплики со звуком
  TimePoint viewers_until_{};
  TimePoint runner_until_{};
  std::map<std::string, TimePoint> lang_until_;  // до когда смотрят дорожку этого языка
  void ArenaTouch(bool viewer);

  Tournament* tour_ = nullptr;
  void TournamentTick(TimePoint now);
  void TournamentSeat(const Tournament::Start& start, TimePoint now);
  void TournamentHand(HandRecord record);
  std::int64_t AgentId(const std::string& key);

  USERVER_NAMESPACE::engine::TaskWithResult<void> task_;
};

class Lobby {
 public:
  explicit Lobby(UserStore& store) : store_(store) {}

  void AddPublic(TableConfig config, ArenaStats* arena = nullptr, Tournament* tournament = nullptr);
  struct Created {
    std::string id;     // id нового стола
    std::string error;  // или почему не вышло
  };
  Created CreatePrivate(const User& owner, std::string name, Chips big_blind, int seats);
  std::shared_ptr<Room> Find(const std::string& id) const;
  USERVER_NAMESPACE::formats::json::Value List(std::int64_t viewer) const;
  // Убрать закрытые столы, за которыми давно никого.
  void Sweep();
  void Clear();

 private:
  UserStore& store_;
  mutable USERVER_NAMESPACE::engine::Mutex mutex_;
  std::map<std::string, std::shared_ptr<Room>> rooms_;
  std::map<std::string, TimePoint> empty_since_;
  std::vector<std::string> order_;  // публичные столы — в порядке добавления
};

}  // namespace poker
