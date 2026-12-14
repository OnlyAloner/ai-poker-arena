#include "arena.hpp"

#include <algorithm>
#include <mutex>
#include <vector>

#include <userver/formats/json/serialize.hpp>
#include <userver/formats/json/value_builder.hpp>

namespace poker {

namespace json = USERVER_NAMESPACE::formats::json;

void ArenaStats::LoadFrom(const std::string& contents) {
  std::lock_guard lock(mutex_);
  agents_.clear();
  if (contents.empty()) return;
  const auto doc = json::FromString(contents);
  for (const auto& v : doc["agents"]) {
    Agent a;
    a.key = v["key"].As<std::string>("");
    if (a.key.empty()) continue;
    a.name = v["name"].As<std::string>(a.key);
    a.model = v["model"].As<std::string>("");
    a.hands = v["hands"].As<std::int64_t>(0);
    a.won = v["won"].As<std::int64_t>(0);
    a.net = v["net"].As<Chips>(0);
    a.best_pot = v["bestPot"].As<Chips>(0);
    a.rebuys = v["rebuys"].As<std::int64_t>(0);
    agents_[a.key] = std::move(a);
  }
}

std::string ArenaStats::Serialize() const {
  std::lock_guard lock(mutex_);
  json::ValueBuilder list(json::Type::kArray);
  for (const auto& [_, a] : agents_) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = a.key;
    v["name"] = a.name;
    v["model"] = a.model;
    v["hands"] = a.hands;
    v["won"] = a.won;
    v["net"] = a.net;
    v["bestPot"] = a.best_pot;
    v["rebuys"] = a.rebuys;
    list.PushBack(std::move(v));
  }
  json::ValueBuilder doc(json::Type::kObject);
  doc["agents"] = std::move(list);
  return json::ToString(doc.ExtractValue());
}

bool ArenaStats::TakeDirty() {
  std::lock_guard lock(mutex_);
  return std::exchange(dirty_, false);
}

void ArenaStats::Describe(const std::string& key, const std::string& name, const std::string& model) {
  std::lock_guard lock(mutex_);
  auto& a = agents_[key];
  if (a.key == key && a.name == name && a.model == model) return;
  a.key = key;
  a.name = name;
  a.model = model;
  dirty_ = true;
  ++version_;
}

void ArenaStats::Hand(const std::string& key, Chips result) {
  std::lock_guard lock(mutex_);
  auto& a = agents_[key];
  a.key = key;
  ++a.hands;
  a.net += result;
  if (result > 0) {
    ++a.won;
    a.best_pot = std::max(a.best_pot, result);
  }
  dirty_ = true;
  ++version_;
}

void ArenaStats::Rebuy(const std::string& key) {
  std::lock_guard lock(mutex_);
  auto& a = agents_[key];
  a.key = key;
  ++a.rebuys;
  dirty_ = true;
  ++version_;
}

json::Value ArenaStats::ToJson(Chips big_blind) const {
  std::vector<Agent> sorted;
  {
    std::lock_guard lock(mutex_);
    for (const auto& [_, a] : agents_) sorted.push_back(a);
  }
  std::sort(sorted.begin(), sorted.end(), [](const Agent& a, const Agent& b) { return a.net > b.net; });
  json::ValueBuilder list(json::Type::kArray);
  for (const auto& a : sorted) {
    json::ValueBuilder v(json::Type::kObject);
    v["key"] = a.key;
    v["name"] = a.name;
    v["model"] = a.model;
    v["hands"] = a.hands;
    v["won"] = a.won;
    v["net"] = a.net;
    v["bestPot"] = a.best_pot;
    v["rebuys"] = a.rebuys;
    v["bb100"] = a.hands && big_blind ? static_cast<double>(a.net) / static_cast<double>(big_blind) /
                                            static_cast<double>(a.hands) * 100.0
                                      : 0.0;
    list.PushBack(std::move(v));
  }
  return list.ExtractValue();
}

std::int64_t ArenaStats::Version() const {
  std::lock_guard lock(mutex_);
  return version_;
}

}  // namespace poker
