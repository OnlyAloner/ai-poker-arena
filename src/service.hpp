#pragma once

// Главный компонент: игроки, лобби, вход и бот Telegram.
//
// Настройки — из окружения контейнера:
//   POKER_BOT_TOKEN    ключ бота (без него вход закрыт, игра не начнётся)
//   POKER_PUBLIC_URL   адрес сайта, его бот ставит на кнопку Mini App
//   POKER_DATA_DIR     где лежат users.json и ключ сессий
//   POKER_DEV_LOGIN=1  вход без Telegram — только для локальных прогонов
//   POKER_ARENA_KEY    ключ раннера агентов; без него стола-арены нет

#include <memory>
#include <optional>
#include <string>

#include <userver/clients/http/client.hpp>
#include <userver/components/component_base.hpp>
#include <userver/engine/mutex.hpp>
#include <userver/engine/task/task_with_result.hpp>
#include <userver/formats/json/value.hpp>
#include <userver/server/http/http_request.hpp>
#include <userver/utils/periodic_task.hpp>

#include "arena.hpp"
#include "auth.hpp"
#include "lobby.hpp"
#include "tournament.hpp"
#include "users.hpp"

namespace poker {

class PokerComponent final : public USERVER_NAMESPACE::components::ComponentBase {
 public:
  static constexpr std::string_view kName = "poker";
  static constexpr std::string_view kCookie = "poker_session";
  static constexpr std::string_view kSessionHeader = "X-Poker-Session";

  PokerComponent(const USERVER_NAMESPACE::components::ComponentConfig& config,
                 const USERVER_NAMESPACE::components::ComponentContext& context);
  ~PokerComponent() override;

  static USERVER_NAMESPACE::yaml_config::Schema GetStaticConfigSchema();

  UserStore& Users() { return users_; }
  Lobby& GetLobby() { return *lobby_; }
  Auth& GetAuth() { return *auth_; }
  const std::string& PublicUrl() const { return public_url_; }
  bool DevLogin() const { return dev_login_; }
  // Стол-арена ИИ; nullptr, если раннер не настроен.
  std::shared_ptr<Room> Arena() const;
  bool CheckArenaKey(const std::string& key) const;
  std::string BotUsername() const;

  static std::int64_t Now();

  // Кто пришёл: кука, заголовок или ?s= (вебсокет из Mini App в iframe).
  std::optional<User> CurrentUser(const USERVER_NAMESPACE::server::http::HttpRequest& request) const;
  // Выдать сессию: кука + токен в ответе для клиентов, где куки режут.
  std::string StartSession(const USERVER_NAMESPACE::server::http::HttpRequest& request, std::int64_t user_id) const;
  void EndSession(const USERVER_NAMESPACE::server::http::HttpRequest& request) const;

 private:
  void Save();
  void BotLoop();
  void HandleMessage(const USERVER_NAMESPACE::formats::json::Value& message);
  USERVER_NAMESPACE::formats::json::Value BotCall(const std::string& method,
                                                  const USERVER_NAMESPACE::formats::json::Value& body,
                                                  std::chrono::milliseconds timeout);
  void SendLoginLink(std::int64_t chat_id, const TgProfile& profile, const std::string& table);

  USERVER_NAMESPACE::engine::TaskProcessor& fs_task_processor_;
  USERVER_NAMESPACE::clients::http::Client& http_;
  std::string data_dir_;
  std::string public_url_;
  bool dev_login_ = false;
  bool secure_cookie_ = true;
  std::string arena_key_;

  UserStore users_;
  ArenaStats arena_stats_;
  std::unique_ptr<Tournament> tournament_;  // турниры арены (data/tournament.json)
  std::unique_ptr<Auth> auth_;
  std::unique_ptr<Lobby> lobby_;

  mutable USERVER_NAMESPACE::engine::Mutex bot_mutex_;
  std::string bot_username_;

  USERVER_NAMESPACE::engine::Mutex save_mutex_;
  USERVER_NAMESPACE::utils::PeriodicTask save_task_;
  USERVER_NAMESPACE::utils::PeriodicTask sweep_task_;
  USERVER_NAMESPACE::engine::TaskWithResult<void> bot_task_;
};

}  // namespace poker

template <>
inline constexpr bool USERVER_NAMESPACE::components::kHasValidate<poker::PokerComponent> = true;
