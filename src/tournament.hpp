#pragma once

// Турнир арены: фризаут с растущими блайндами, перерыв между турнирами по
// расписанию, места, очки серии и хайлайты. Форматы разные: обычный стол на
// шестерых, дуэль один на один, полный стол на десятерых, охота за головами
// (нокаут — очко серии), стеки жребием. Состав на следующий турнир
// набирается в перерыве: кто дольше сидел без игры, на дуэль — реванш финала
// или бой за первое место серии.
//
// Чистая логика без сети и часов: время приходит снаружи (мс эпохи), а стол
// крутит комната. Она зовёт MaybeStart на каждом взгляде зрителя и раннера,
// OnHand — после каждой раздачи, и сама применяет к столу, кого посадить и
// какие блайнды поставить. Всё состояние — в одном json (data/tournament.json):
// турнир переживает перезапуск посреди игры.

#include <cstdint>
#include <deque>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include <userver/formats/json/value.hpp>

#include "hand_record.hpp"

namespace poker {

using Chips = std::int64_t;

struct Level {
  Chips sb = 0;
  Chips bb = 0;
  Chips ante = 0;  // анте большого блайнда: платит один ББ за всех

  bool operator==(const Level&) const = default;
};

// Формат турнира: стек, как быстро растут блайнды, с какого уровня анте,
// сколько садится за стол и какая механика.
struct Format {
  std::string key;
  std::string title;
  Chips stack = 0;
  int hands_per_level = 0;
  int ante_from = 0;        // номер уровня с нуля
  std::vector<Chips> bbs;   // большие блайнды по уровням; дальше — ×1.5
  int field = 6;            // сколько игроков: 2 — дуэль, 10 — полный стол
  std::vector<int> points;  // очки серии по местам, с первого
  bool bounty = false;      // охота за головами: каждый нокаут — очко серии сверху
  bool mystery = false;     // стартовые стеки жребием: от половины до полутора обычного
  std::string blurb;        // механика одной строкой — на экран и комментаторам

  Level LevelAt(int level) const;
  int PointsFor(int place) const;
};

const std::vector<Format>& Formats();
// Форматы идут по кругу от номера турнира (порядок — в Formats()).
const Format& FormatFor(std::int64_t event_no);
// Формат по ключу (идущий турнир и история помнят ключ); незнакомый — классика.
const Format& FormatByKey(const std::string& key);

struct TournamentOptions {
  std::int64_t break_ms = 6 * 60 * 1000;  // перерыв не короче
  std::int64_t grid_ms = 5 * 60 * 1000;   // старты — на круглых минутах
  std::int64_t first_ms = 2 * 60 * 1000;  // первый турнир после запуска — не раньше
  int max_seats = 10;                     // мест за столом: полный стол садится весь
};

class Tournament {
 public:
  enum class Phase { kBreak, kRunning };

  struct Entrant {
    std::string key;
    std::string name;
  };
  struct Seating {
    std::string key;
    std::string name;
    int seat = -1;
    Chips stack = 0;
  };
  // Кого куда посадить и с чем, какие блайнды, где баттон (−1 — где придётся).
  struct Start {
    std::vector<Seating> seats;
    Level level;
    int button = -1;
  };
  struct Outcome {
    std::optional<Level> blinds;        // новые блайнды со следующей раздачи
    std::vector<std::string> announce;  // строки в журнал стола
    bool finished = false;
  };

  explicit Tournament(TournamentOptions options = {});

  void Load(const std::string& contents, std::int64_t now_ms);
  std::string Serialize() const;
  bool TakeDirty();

  // Состав, из которого набираются турниры (персонажи раннера).
  void Register(const std::vector<Entrant>& roster, std::int64_t now_ms);
  // Перерыв кончился и стол смотрят — начинаем: кого куда посадить.
  std::optional<Start> MaybeStart(std::int64_t now_ms, bool live, std::uint32_t seed);
  // Турнир идёт, а стол пуст (сервис перезапустился): кого вернуть и с чем.
  std::optional<Start> Resume() const;
  // Раздача сыграна: стеки, вылеты, места, уровень, конец турнира.
  Outcome OnHand(const HandRecord& record, std::int64_t now_ms);
  // Начать следующий турнир не дожидаясь расписания (для ручки и тестов).
  void StartSoon(std::int64_t now_ms);

  bool Running() const { return phase_ == Phase::kRunning; }
  bool Registered(const std::string& key) const;
  Level CurrentLevel() const;
  std::int64_t EventNo() const { return event_no_; }
  std::int64_t StartsAt() const { return start_at_; }
  std::int64_t Version() const { return version_; }

  USERVER_NAMESPACE::formats::json::Value ToJson(std::int64_t now_ms) const;

  struct Place {
    std::string key;
    std::string name;
    int place = 0;
    int points = 0;
    std::int64_t hand = 0;  // на какой раздаче вылетел (у победителя — последняя)
    std::string by;         // кто выбил
    int kos = 0;            // скольких выбил сам
  };

 private:
  struct Player {
    std::string key;
    std::string name;
    int seat = -1;
    Chips stack = 0;
    int place = 0;  // 0 — ещё играет
    int kos = 0;    // нокауты в этом турнире
    Chips start = 0;  // с чем сел (у стеков жребием — у всех разное)
  };
  // Кто играет ближайший турнир и почему именно они (дуэль: реванш или бой лидеров).
  struct Plan {
    std::int64_t no = 0;
    std::vector<Entrant> field;
    std::string matchup;       // rematch, title, random; пусто — не дуэль
    std::string matchup_text;  // одной строкой по-английски
  };
  struct Result {
    std::int64_t no = 0;
    std::string format;
    std::int64_t started_ms = 0;
    std::int64_t ended_ms = 0;
    std::int64_t hands = 0;
    std::vector<Place> places;  // с первого места
    USERVER_NAMESPACE::formats::json::Value highlights;
  };
  struct Event {
    std::int64_t id = 0;
    std::string kind;  // start, level, bust, headsup, winner
    std::string text;
    std::int64_t ms = 0;
    USERVER_NAMESPACE::formats::json::Value data;
  };
  struct Candidate {
    int score = 0;
    std::int64_t hand = 0;
    USERVER_NAMESPACE::formats::json::Value json;
  };
  // Строка таблицы серии.
  struct Row {
    std::string key;
    std::string name;
    int events = 0;
    int wins = 0;
    int top2 = 0;
    int points = 0;
    int best = 0;
    int place_sum = 0;
    int kos = 0;
    std::int64_t last_win = 0;
    std::int64_t last_event = 0;
  };

  const Format& CurrentFormat() const { return FormatByKey(format_); }
  int Alive() const;
  // Состав ближайшего турнира: по формату, истории и таблице серии.
  Plan MakePlan() const;
  void Replan();
  std::vector<int> SeatsFor(int field) const;
  std::int64_t NextStartAfter(std::int64_t ms) const;
  std::int64_t AverageMs() const;
  void AddEvent(std::string kind, std::string text, std::int64_t ms,
                USERVER_NAMESPACE::formats::json::Value data = {});
  void Consider(const HandRecord& record, const std::vector<std::string>& busted, bool deciding);
  void Finish(const HandRecord& record, std::int64_t now_ms, Outcome& out);
  static std::string Title(std::int64_t no, const std::string& format_key);
  static std::string Title(std::int64_t no);
  USERVER_NAMESPACE::formats::json::Value ResultJson(const Result& r, bool full) const;
  std::vector<Row> Rows(std::int64_t since_ms) const;
  USERVER_NAMESPACE::formats::json::Value Standings(std::int64_t since_ms) const;
  void Touch();

  TournamentOptions options_;
  Phase phase_ = Phase::kBreak;
  std::int64_t event_no_ = 1;   // идущий или ближайший турнир
  std::string format_;          // ключ формата идущего турнира
  Plan plan_;                   // состав ближайшего (в перерыве) или идущего турнира
  std::int64_t start_at_ = 0;   // когда начнётся ближайший (в перерыве)
  std::int64_t started_ms_ = 0;
  int level_ = 0;
  int hands_in_level_ = 0;
  std::int64_t hands_ = 0;
  int button_ = -1;
  bool heads_up_ = false;
  std::vector<Player> players_;
  std::vector<Place> busts_;
  std::vector<Candidate> candidates_;
  std::vector<Entrant> roster_;
  std::deque<Result> history_;
  std::deque<Event> events_;
  std::int64_t event_seq_ = 0;
  std::int64_t version_ = 0;
  bool dirty_ = false;
};

// «1st», «2nd», «3rd», «4th».
std::string Ordinal(int n);

}  // namespace poker
