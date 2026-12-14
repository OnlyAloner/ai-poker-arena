#pragma once

// Вход через Telegram. Три двери, все проверяют подпись ключом бота:
//
// * Mini App — страница открыта кнопкой в боте, Telegram кладёт в неё initData,
//   подписанный HMAC-ом от ключа бота. Работает без настроек в @BotFather.
// * Виджет входа на обычной странице — нужен домен у бота (/setdomain).
// * Разовая ссылка из бота — /start в боте присылает ссылку, которая
//   логинит тот браузер, где её открыли. Запасной путь, когда виджет не настроен.
//
// Сессия — подписанная кука: id игрока, срок и HMAC ключом сервера. Хранить
// сессии не нужно, отозвать все сразу — сменить ключ.

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>

#include <userver/engine/mutex.hpp>
#include <userver/formats/json/value.hpp>

#include "users.hpp"

namespace poker {

constexpr std::int64_t kSessionTtlSec = 60LL * 60 * 24 * 60;  // 60 дней
constexpr std::int64_t kAuthMaxAgeSec = 60LL * 60 * 24;       // свежесть подписи Telegram
constexpr std::int64_t kLinkTtlSec = 10 * 60;

class Auth {
 public:
  Auth(std::string bot_token, std::string session_secret);

  bool HasBot() const { return !bot_token_.empty(); }
  const std::string& BotToken() const { return bot_token_; }

  // Данные виджета входа: id, first_name, …, auth_date, hash.
  std::optional<TgProfile> CheckWidget(const USERVER_NAMESPACE::formats::json::Value& params,
                                       std::int64_t now) const;
  // Строка Telegram.WebApp.initData как есть.
  std::optional<TgProfile> CheckWebApp(std::string_view init_data, std::int64_t now) const;

  std::string IssueSession(std::int64_t user_id, std::int64_t now) const;
  std::optional<std::int64_t> CheckSession(std::string_view token, std::int64_t now) const;

  // Разовая ссылка для входа: бот выдаёт, браузер гасит.
  std::string IssueLink(const TgProfile& profile, std::int64_t now);
  std::optional<TgProfile> RedeemLink(const std::string& token, std::int64_t now);

  static std::string RandomHex(std::size_t bytes);

 private:
  std::string bot_token_;
  std::string session_secret_;

  struct Link {
    TgProfile profile;
    std::int64_t expires;
  };
  USERVER_NAMESPACE::engine::Mutex links_mutex_;
  std::unordered_map<std::string, Link> links_;
};

// Разбор query-строки с %-декодированием; для initData.
std::unordered_map<std::string, std::string> ParseQuery(std::string_view query);

}  // namespace poker
