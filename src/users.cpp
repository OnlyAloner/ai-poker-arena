#include "users.hpp"

#include <algorithm>
#include <mutex>

#include <userver/formats/json/serialize.hpp>
#include <userver/formats/json/value_builder.hpp>

#include "utf8.hpp"

namespace poker {

namespace json = USERVER_NAMESPACE::formats::json;

std::string User::DisplayName() const {
  std::string name = first_name;
  if (!last_name.empty()) name += (name.empty() ? "" : " ") + last_name;
  if (name.empty() && !username.empty()) name = username;
  if (name.empty()) name = "Игрок";
  // Длинные имена ломают стол.
  name = CleanText(name, 40);
  return name.empty() ? "Игрок" : name;
}

Chips User::InPlay() const {
  Chips sum = 0;
  for (const auto& [_, chips] : in_play) sum += chips;
  return sum;
}

json::Value UserStore::ToJson(const User& u, bool full) {
  json::ValueBuilder b(json::Type::kObject);
  b["id"] = u.id;
  b["name"] = u.DisplayName();
  b["firstName"] = u.first_name;
  b["lastName"] = u.last_name;
  b["username"] = u.username;
  b["photo"] = u.photo_url;
  b["balance"] = u.balance;
  b["inPlay"] = u.InPlay();
  b["hands"] = u.hands;
  b["handsWon"] = u.hands_won;
  b["profit"] = u.profit;
  if (full) {
    json::ValueBuilder tables(json::Type::kObject);
    for (const auto& [table, chips] : u.in_play) tables[table] = chips;
    b["tables"] = std::move(tables);
    b["bonusAt"] = u.bonus_at;
    b["createdAt"] = u.created_at;
    b["seenAt"] = u.seen_at;
  }
  return b.ExtractValue();
}

void UserStore::LoadFrom(const std::string& contents) {
  std::lock_guard lock(mutex_);
  users_.clear();
  if (contents.empty()) return;
  const auto doc = json::FromString(contents);
  for (const auto& v : doc["users"]) {
    User u;
    u.id = v["id"].As<std::int64_t>();
    u.first_name = v["firstName"].As<std::string>("");
    u.last_name = v["lastName"].As<std::string>("");
    u.username = v["username"].As<std::string>("");
    u.photo_url = v["photo"].As<std::string>("");
    u.balance = v["balance"].As<Chips>(0);
    u.hands = v["hands"].As<std::int64_t>(0);
    u.hands_won = v["handsWon"].As<std::int64_t>(0);
    u.profit = v["profit"].As<Chips>(0);
    u.bonus_at = v["bonusAt"].As<std::int64_t>(0);
    u.created_at = v["createdAt"].As<std::int64_t>(0);
    u.seen_at = v["seenAt"].As<std::int64_t>(0);
    // Столы после перезапуска пустые — всё, что на них лежало, домой.
    if (v.HasMember("tables")) {
      for (const auto& [table, chips] : json::Items(v["tables"])) {
        u.balance += chips.As<Chips>(0);
        dirty_ = true;
      }
    }
    users_[u.id] = std::move(u);
  }
}

std::string UserStore::Serialize() const {
  std::lock_guard lock(mutex_);
  std::vector<const User*> sorted;
  sorted.reserve(users_.size());
  for (const auto& [_, u] : users_) sorted.push_back(&u);
  std::sort(sorted.begin(), sorted.end(), [](const User* a, const User* b) { return a->id < b->id; });
  json::ValueBuilder list(json::Type::kArray);
  for (const User* u : sorted) list.PushBack(ToJson(*u, true));
  json::ValueBuilder doc(json::Type::kObject);
  doc["users"] = std::move(list);
  return json::ToString(doc.ExtractValue());
}

bool UserStore::TakeDirty() {
  std::lock_guard lock(mutex_);
  const bool was = dirty_;
  dirty_ = false;
  return was;
}

User UserStore::Upsert(const TgProfile& p, std::int64_t now) {
  std::lock_guard lock(mutex_);
  auto [it, created] = users_.try_emplace(p.id);
  User& u = it->second;
  if (created) {
    u.id = p.id;
    u.balance = kStartChips;
    u.created_at = now;
  }
  u.first_name = p.first_name;
  u.last_name = p.last_name;
  u.username = p.username;
  if (!p.photo_url.empty()) u.photo_url = p.photo_url;
  u.seen_at = now;
  dirty_ = true;
  return u;
}

std::optional<User> UserStore::Get(std::int64_t id) const {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end()) return std::nullopt;
  return it->second;
}

bool UserStore::Debit(std::int64_t id, Chips amount) {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end() || amount < 0 || it->second.balance < amount) return false;
  it->second.balance -= amount;
  dirty_ = true;
  return true;
}

void UserStore::Credit(std::int64_t id, Chips amount) {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end()) return;
  it->second.balance += amount;
  dirty_ = true;
}

void UserStore::SetInPlay(std::int64_t id, const std::string& table, Chips amount) {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end()) return;
  it->second.in_play[table] = amount;
  dirty_ = true;
}

void UserStore::ClearInPlay(std::int64_t id, const std::string& table) {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end()) return;
  it->second.in_play.erase(table);
  dirty_ = true;
}

void UserStore::HandResult(std::int64_t id, Chips net) {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end()) return;
  ++it->second.hands;
  if (net > 0) ++it->second.hands_won;
  it->second.profit += net;
  dirty_ = true;
}

std::variant<Chips, std::string> UserStore::ClaimBonus(std::int64_t id, std::int64_t now) {
  std::lock_guard lock(mutex_);
  const auto it = users_.find(id);
  if (it == users_.end()) return std::string("Нет такого игрока");
  User& u = it->second;
  const Chips total = u.balance + u.InPlay();
  if (total >= kBonusThreshold) {
    return "Бесплатные фишки дают, когда всего меньше " + std::to_string(kBonusThreshold);
  }
  if (now - u.bonus_at < kBonusCooldownSec) {
    const auto left = (kBonusCooldownSec - (now - u.bonus_at) + 59) / 60;
    return "Следующие бесплатные фишки через " + std::to_string(left) + " мин";
  }
  const Chips add = kBonusChips - total;
  u.balance += add;
  u.bonus_at = now;
  dirty_ = true;
  return add;
}

std::vector<User> UserStore::Top(std::size_t limit) const {
  std::lock_guard lock(mutex_);
  std::vector<User> all;
  all.reserve(users_.size());
  for (const auto& [_, u] : users_) {
    if (u.hands > 0) all.push_back(u);
  }
  std::sort(all.begin(), all.end(), [](const User& a, const User& b) {
    return a.balance + a.InPlay() > b.balance + b.InPlay();
  });
  if (all.size() > limit) all.resize(limit);
  return all;
}

std::size_t UserStore::Size() const {
  std::lock_guard lock(mutex_);
  return users_.size();
}

}  // namespace poker
