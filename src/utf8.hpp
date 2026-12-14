#pragma once

// Строки от людей (чат, названия столов) уходят всем за столом. Битый UTF-8
// в текстовом кадре вебсокета браузер считает ошибкой и рвёт соединение —
// поэтому всё пользовательское проходит через эту чистку.

#include <string>
#include <string_view>

namespace poker {

// Только корректный UTF-8 без управляющих символов, не длиннее max_bytes;
// обрезка — по границе символа.
inline std::string CleanText(std::string_view in, std::size_t max_bytes) {
  std::string out;
  out.reserve(in.size() < max_bytes ? in.size() : max_bytes);
  std::size_t i = 0;
  while (i < in.size()) {
    const auto c = static_cast<unsigned char>(in[i]);
    std::size_t len = 0;
    if (c < 0x80) len = 1;
    else if (c >= 0xC2 && c <= 0xDF) len = 2;
    else if (c >= 0xE0 && c <= 0xEF) len = 3;
    else if (c >= 0xF0 && c <= 0xF4) len = 4;
    bool ok = len > 0 && i + len <= in.size();
    for (std::size_t k = 1; ok && k < len; ++k) {
      ok = (static_cast<unsigned char>(in[i + k]) & 0xC0) == 0x80;
    }
    if (ok && len >= 3) {
      const auto c1 = static_cast<unsigned char>(in[i + 1]);
      // без «длинных» форм и суррогатов
      if ((c == 0xE0 && c1 < 0xA0) || (c == 0xED && c1 >= 0xA0) || (c == 0xF0 && c1 < 0x90) ||
          (c == 0xF4 && c1 >= 0x90)) {
        ok = false;
      }
    }
    if (!ok || (len == 1 && (c < 0x20 || c == 0x7F))) {
      ++i;
      continue;
    }
    if (out.size() + len > max_bytes) break;
    out.append(in.substr(i, len));
    i += len;
  }
  // пробелы по краям не нужны
  const auto first = out.find_first_not_of(' ');
  if (first == std::string::npos) return {};
  const auto last = out.find_last_not_of(' ');
  return out.substr(first, last - first + 1);
}

}  // namespace poker
