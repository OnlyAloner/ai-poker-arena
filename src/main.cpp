#include <userver/clients/dns/component.hpp>
#include <userver/clients/http/component_list.hpp>
#include <userver/components/minimal_server_component_list.hpp>
#include <userver/server/handlers/ping.hpp>
#include <userver/testsuite/testsuite_support.hpp>
#include <userver/utils/daemon_run.hpp>

#include "handlers.hpp"
#include "service.hpp"

int main(int argc, char* argv[]) {
  namespace us = USERVER_NAMESPACE;
  const auto component_list = us::components::MinimalServerComponentList()
                                  .Append<us::server::handlers::Ping>()
                                  .Append<us::components::TestsuiteSupport>()
                                  .Append<us::clients::dns::Component>()
                                  .AppendComponentList(us::clients::http::ComponentList())
                                  .Append<poker::PokerComponent>()
                                  .Append<poker::StaticHandler>("handler-static-root")
                                  .Append<poker::StaticHandler>("handler-static")
                                  .Append<poker::StaticHandler>("handler-static-tv")
                                  .Append<poker::ApiHandler>("handler-api")
                                  .Append<poker::ApiHandler>("handler-api-auth")
                                  .Append<poker::ApiHandler>("handler-api-arena")
                                  .Append<poker::ApiHandler>("handler-auth-link")
                                  .Append<poker::WsHandler>();
  return us::utils::DaemonMain(argc, argv, component_list);
}
