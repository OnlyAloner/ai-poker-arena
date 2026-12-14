#pragma once

// Игроки и их фишки. Деньги игровые: новичку — стартовый банк, опустел —
// раз в час можно взять бесплатные фишки.
//
// Хранится всё в одном JSON-файле. Фишки, которые лежат на столах, записаны
// отдельно (in_play): если сервер упадёт посреди игры, при старте они
// вернутся на баланс — раздача, которая шла в момент падения, отменяется.

#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <unordered_map>
#include <variant>
#include <vector>

#include <userver/engine/mutex.hpp>
#include <userver/formats/json/value.hpp>

namespace poker {

using Chips = std::int64_t;

struct TgProfile {
  std::int64_t id = 0;
  std::string first_name;
  std::string last_name;
  std::string username;
  std::string photo_url;
};

struct User {
  std::int64_t id = 0;
  std::string first_name;
  std::string last_name;
  std::string username;
  std::string photo_url;
  Chips balance = 0;
  std::map<std::string, Chips> in_play;  // стол -> фишки на нём
  std::int64_t hands = 0;
  std::int64_t hands_won = 0;
  Chips profit = 0;
  std::int64_t bonus_at = 0;  // unix-время последних бесплатных фишек
  std::int64_t created_at = 0;
  std::int64_t seen_at = 0;

  std::string DisplayName() const;
  Chips InPlay() const;
};

constexpr Chips kStartChips = 10000;
constexpr Chips kBonusChips = 10000;          // до скольких доливаем
constexpr Chips kBonusThreshold = 2000;       // когда бонус вообще доступен
constexpr std::int64_t kBonusCooldownSec = 3600;

class UserStore {
 public:
  // Разбор файла; фишки со столов возвращаются на баланс.
  void LoadFrom(const std::string& contents);
  std::string Serialize() const;
  bool TakeDirty();

  User Upsert(const TgProfile& profile, std::int64_t now);
  std::optional<User> Get(std::int64_t id) const;
  bool Debit(std::int64_t id, Chips amount);
  void Credit(std::int64_t id, Chips amount);
  void SetInPlay(std::int64_t id, const std::string& table, Chips amount);
  void ClearInPlay(std::int64_t id, const std::string& table);
  void HandResult(std::int64_t id, Chips net);
  // Ошибка — текст; успех — сколько начислили.
  std::variant<Chips, std::string> ClaimBonus(std::int64_t id, std::int64_t now);
  std::vector<User> Top(std::size_t limit) const;
  std::size_t Size() const;

  static USERVER_NAMESPACE::formats::json::Value ToJson(const User& user, bool full);

 private:
  mutable USERVER_NAMESPACE::engine::Mutex mutex_;
  std::unordered_map<std::int64_t, User> users_;
  bool dirty_ = false;
};

}  // namespace poker
