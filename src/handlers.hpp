#pragma once

#include <map>
#include <string>

#include <userver/server/handlers/http_handler_base.hpp>
#include <userver/server/handlers/websocket_handler.hpp>

#include "service.hpp"

namespace poker {

// Страница и её скрипты из каталога static/, прочитанные в память на старте.
class StaticHandler final : public USERVER_NAMESPACE::server::handlers::HttpHandlerBase {
 public:
  static constexpr std::string_view kName = "handler-static";

  StaticHandler(const USERVER_NAMESPACE::components::ComponentConfig& config,
                const USERVER_NAMESPACE::components::ComponentContext& context);

  std::string HandleRequestThrow(const USERVER_NAMESPACE::server::http::HttpRequest& request,
                                 USERVER_NAMESPACE::server::request::RequestContext& context) const override;

  static USERVER_NAMESPACE::yaml_config::Schema GetStaticConfigSchema();

 private:
  struct File {
    std::string body;
    std::string content_type;
    std::string etag;
  };
  std::map<std::string, File> files_;
};

// JSON-ручки: /api/{action}, /api/auth/{method}, /api/arena/{method}, /auth/link.
class ApiHandler final : public USERVER_NAMESPACE::server::handlers::HttpHandlerBase {
 public:
  static constexpr std::string_view kName = "handler-api";

  ApiHandler(const USERVER_NAMESPACE::components::ComponentConfig& config,
             const USERVER_NAMESPACE::components::ComponentContext& context);

  std::string HandleRequestThrow(const USERVER_NAMESPACE::server::http::HttpRequest& request,
                                 USERVER_NAMESPACE::server::request::RequestContext& context) const override;

 private:
  std::string HandleArena(const USERVER_NAMESPACE::server::http::HttpRequest& request, const std::string& method) const;

  PokerComponent& poker_;
};

// Живой стол: команды игрока внутрь, снимки стола наружу.
class WsHandler final : public USERVER_NAMESPACE::server::handlers::WebsocketHandlerBase {
 public:
  static constexpr std::string_view kName = "handler-ws";

  WsHandler(const USERVER_NAMESPACE::components::ComponentConfig& config,
            const USERVER_NAMESPACE::components::ComponentContext& context);

  bool HandleHandshake(USERVER_NAMESPACE::server::http::HttpRequest& request,
                       USERVER_NAMESPACE::server::request::RequestContext& context) const override;
  void Handle(USERVER_NAMESPACE::websocket::WebSocketConnection& ws,
              USERVER_NAMESPACE::server::request::RequestContext& context) const override;

 private:
  PokerComponent& poker_;
};

}  // namespace poker

template <>
inline constexpr bool USERVER_NAMESPACE::components::kHasValidate<poker::StaticHandler> = true;
