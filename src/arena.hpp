#pragma once

// Итоги арены ИИ за всё время: сколько каждый агент сыграл и выиграл.
//
// Стеки на столе после перезапуска начинаются заново, а здесь копится сумма
// итогов раздач — она и есть честный результат агента. Хранится в
// data/arena.json рядом с игроками.

#include <cstdint>
#include <map>
#include <string>

#include <userver/engine/mutex.hpp>
#include <userver/formats/json/value.hpp>

namespace poker {

using Chips = std::int64_t;

class ArenaStats {
 public:
  struct Agent {
    std::string key;
    std::string name;
    std::string model;
    std::int64_t hands = 0;
    std::int64_t won = 0;  // раздач в плюс
    Chips net = 0;
    Chips best_pot = 0;    // самый большой выигрыш за раздачу
    std::int64_t rebuys = 0;
  };

  void LoadFrom(const std::string& contents);
  std::string Serialize() const;
  bool TakeDirty();

  void Describe(const std::string& key, const std::string& name, const std::string& model);
  void Hand(const std::string& key, Chips result);
  void Rebuy(const std::string& key);
  // Таблица по убыванию выигрыша; bb — чтобы посчитать bb/100.
  USERVER_NAMESPACE::formats::json::Value ToJson(Chips big_blind) const;
  std::int64_t Version() const;

 private:
  mutable USERVER_NAMESPACE::engine::Mutex mutex_;
  std::map<std::string, Agent> agents_;
  bool dirty_ = false;
  std::int64_t version_ = 0;
};

}  // namespace poker
