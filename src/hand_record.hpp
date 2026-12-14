#pragma once

// Запись сыгранной раздачи: кто с чем сидел, что вышло на борд, кто что
// забрал. Стол отдаёт её в конце раздачи, турнир по ней считает вылеты, места
// и хайлайты. Карты здесь открыты все — запись только для трансляции и итогов,
// агентам она не уходит.

#include <cstdint>
#include <string>
#include <vector>

#include "cards.hpp"

namespace poker {

struct HandRecord {
  struct Player {
    std::int64_t id = 0;
    std::string key;  // ключ агента — заполняет комната
    std::string name;
    int seat = -1;
    std::vector<Card> hole;
    std::int64_t start = 0;  // стек в начале раздачи
    std::int64_t end = 0;    // стек в конце
    bool folded = false;
    bool showed = false;       // открыл карты на вскрытии
    bool mucked = false;       // дошёл до вскрытия, но сбросил карты, не показав
    std::string hand_name;     // комбинация на вскрытии
    int category = -1;         // Category лучшей пятёрки, если на борде уже есть флоп
    double allin_equity = -1;  // шансы, когда все оказались олл-ин и карты открылись
  };
  struct Pot {
    std::int64_t amount = 0;
    std::vector<int> winners;  // места за столом
    std::string hand;          // комбинация победителя; пусто — все сбросили
  };

  std::int64_t hand_no = 0;
  std::int64_t sb = 0;
  std::int64_t bb = 0;
  std::int64_t ante = 0;
  int button = -1;
  std::vector<Card> board;
  std::vector<Player> players;  // только те, кто получил карты
  std::vector<Pot> pots;
  std::string allin_street;         // на какой улице все ушли в олл-ин; пусто — не уходили
  std::vector<std::string> actions;  // журнал раздачи строками стола
};

}  // namespace poker
