#include "handlers.hpp"

#include <atomic>
#include <functional>
#include <mutex>

#include <boost/filesystem/operations.hpp>

#include <userver/components/component_config.hpp>
#include <userver/components/component_context.hpp>
#include <userver/crypto/base64.hpp>
#include <userver/crypto/hash.hpp>
#include <userver/engine/deadline.hpp>
#include <userver/engine/mutex.hpp>
#include <userver/engine/task/cancel.hpp>
#include <userver/formats/json/serialize.hpp>
#include <userver/formats/json/value_builder.hpp>
#include <userver/fs/blocking/read.hpp>
#include <userver/http/content_type.hpp>
#include <userver/logging/log.hpp>
#include <userver/server/http/http_status.hpp>
#include <userver/utils/async.hpp>
#include <userver/websocket/connection.hpp>
#include <userver/yaml_config/merge_schemas.hpp>

namespace poker {

namespace components = USERVER_NAMESPACE::components;
namespace engine = USERVER_NAMESPACE::engine;
namespace json = USERVER_NAMESPACE::formats::json;
namespace server = USERVER_NAMESPACE::server;
namespace utils = USERVER_NAMESPACE::utils;
namespace websocket = USERVER_NAMESPACE::websocket;
using server::http::HttpStatus;

namespace {

std::string ContentTypeFor(const std::string& name) {
  const auto ends = [&](std::string_view ext) {
    return name.size() >= ext.size() && name.compare(name.size() - ext.size(), ext.size(), ext) == 0;
  };
  if (ends(".html")) return "text/html; charset=utf-8";
  if (ends(".js")) return "text/javascript; charset=utf-8";
  if (ends(".css")) return "text/css; charset=utf-8";
  if (ends(".svg")) return "image/svg+xml";
  if (ends(".png")) return "image/png";
  if (ends(".woff2")) return "font/woff2";
  if (ends(".webmanifest")) return "application/manifest+json";
  return "application/octet-stream";
}

std::string ErrorJson(const server::http::HttpRequest& request, HttpStatus status, const std::string& text) {
  request.SetResponseStatus(status);
  json::ValueBuilder b(json::Type::kObject);
  b["error"] = text;
  return json::ToString(b.ExtractValue());
}

json::Value SessionJson(const std::string& token, const User& user) {
  json::ValueBuilder b(json::Type::kObject);
  b["token"] = token;
  b["me"] = UserStore::ToJson(user, false);
  return b.ExtractValue();
}

std::optional<Action> ParseAction(const std::string& name) {
  if (name == "fold") return Action::kFold;
  if (name == "check") return Action::kCheck;
  if (name == "call") return Action::kCall;
  if (name == "raise") return Action::kRaise;
  if (name == "allin") return Action::kAllIn;
  return std::nullopt;
}

}  // namespace

// ------------------------------------------------------------------- статика

StaticHandler::StaticHandler(const components::ComponentConfig& config, const components::ComponentContext& context)
    : HttpHandlerBase(config, context) {
  const auto dir = config["dir"].As<std::string>("/app/static");
  std::string all;
  for (const auto& entry : boost::filesystem::directory_iterator(dir)) {
    if (!boost::filesystem::is_regular_file(entry.path())) continue;
    const std::string name = entry.path().filename().string();
    File file;
    file.body = USERVER_NAMESPACE::fs::blocking::ReadFileContents(entry.path().string());
    file.content_type = ContentTypeFor(name);
    all += file.body;
    files_[name] = std::move(file);
  }
  // Версия ассетов в страницах: после выкатки браузер не возьмёт старый скрипт из кэша.
  const std::string version = USERVER_NAMESPACE::crypto::hash::Sha256(all).substr(0, 10);
  for (auto& [name, file] : files_) {
    if (name.size() < 5 || name.compare(name.size() - 5, 5, ".html") != 0) continue;
    auto& body = file.body;
    for (std::size_t pos; (pos = body.find("__V__")) != std::string::npos;) body.replace(pos, 5, version);
  }
  for (auto& [_, file] : files_) {
    file.etag = "\"" + USERVER_NAMESPACE::crypto::hash::Sha256(file.body).substr(0, 20) + "\"";
  }
}

USERVER_NAMESPACE::yaml_config::Schema StaticHandler::GetStaticConfigSchema() {
  return USERVER_NAMESPACE::yaml_config::MergeSchemas<server::handlers::HttpHandlerBase>(R"(
type: object
description: in-memory static files
additionalProperties: false
properties:
    dir:
        type: string
        description: directory with the files
)");
}

std::string StaticHandler::HandleRequestThrow(const server::http::HttpRequest& request,
                                              server::request::RequestContext&) const {
  const std::string& path = request.GetRequestPath();
  const std::string name = path == "/" ? "index.html" : path == "/tv" ? "tv.html" : request.GetPathArg("file");
  const auto it = files_.find(name);
  auto& response = request.GetHttpResponse();
  if (it == files_.end()) {
    request.SetResponseStatus(HttpStatus::kNotFound);
    return "not found";
  }
  const auto& file = it->second;
  response.SetHeader(std::string_view("Content-Type"), file.content_type);
  response.SetHeader(std::string_view("ETag"), file.etag);
  response.SetHeader(std::string_view("Cache-Control"),
                     name.ends_with(".html") ? "no-cache" : "public, max-age=604800");
  if (request.GetHeader("If-None-Match") == file.etag) {
    request.SetResponseStatus(HttpStatus::kNotModified);
    return {};
  }
  return file.body;
}

// ------------------------------------------------------------------------ API

ApiHandler::ApiHandler(const components::ComponentConfig& config, const components::ComponentContext& context)
    : HttpHandlerBase(config, context), poker_(context.FindComponent<PokerComponent>()) {}

std::string ApiHandler::HandleRequestThrow(const server::http::HttpRequest& request,
                                           server::request::RequestContext&) const {
  const std::string& path = request.GetRequestPath();
  auto& response = request.GetHttpResponse();
  response.SetHeader(std::string_view("Cache-Control"), "no-store");
  const std::int64_t now = PokerComponent::Now();

  // Разовая ссылка из бота: логиним браузер и уводим на страницу.
  if (path == "/auth/link") {
    response.SetHeader(std::string_view("Content-Type"), "text/html; charset=utf-8");
    request.SetResponseStatus(HttpStatus::kFound);
    const auto profile = poker_.GetAuth().RedeemLink(request.GetArg("t"), now);
    if (!profile) {
      response.SetHeader(std::string_view("Location"), "/#err=link");
      return {};
    }
    const User user = poker_.Users().Upsert(*profile, now);
    const std::string token = poker_.StartSession(request, user.id);
    std::string location = "/#s=" + token;
    const std::string& table = request.GetArg("table");
    if (!table.empty() && std::all_of(table.begin(), table.end(), [](char c) { return std::isalnum(c); })) {
      location += "&t=" + table;
    }
    response.SetHeader(std::string_view("Location"), location);
    return {};
  }

  response.SetContentType(USERVER_NAMESPACE::http::content_type::kApplicationJson);

  if (path == "/api/config") {
    json::ValueBuilder b(json::Type::kObject);
    b["bot"] = poker_.BotUsername();
    b["botReady"] = poker_.GetAuth().HasBot();
    b["dev"] = poker_.DevLogin();
    return json::ToString(b.ExtractValue());
  }

  if (path == "/api/auth/telegram" || path == "/api/auth/webapp" || path == "/api/auth/dev") {
    if (request.GetMethod() != server::http::HttpMethod::kPost) {
      return ErrorJson(request, HttpStatus::kMethodNotAllowed, "POST");
    }
    json::Value body;
    try {
      body = json::FromString(request.RequestBody());
    } catch (const std::exception&) {
      return ErrorJson(request, HttpStatus::kBadRequest, "Плохой JSON");
    }
    std::optional<TgProfile> profile;
    if (path == "/api/auth/telegram") {
      profile = poker_.GetAuth().CheckWidget(body, now);
    } else if (path == "/api/auth/webapp") {
      profile = poker_.GetAuth().CheckWebApp(body["initData"].As<std::string>(""), now);
    } else {
      if (!poker_.DevLogin()) return ErrorJson(request, HttpStatus::kNotFound, "Нет такой ручки");
      std::string name = body["name"].As<std::string>("");
      if (name.empty() || name.size() > 32) return ErrorJson(request, HttpStatus::kBadRequest, "Имя?");
      profile = TgProfile{static_cast<std::int64_t>(1'000'000'000'000LL + std::hash<std::string>{}(name) % 1'000'000'000),
                          name, "", "", ""};
    }
    if (!profile) return ErrorJson(request, HttpStatus::kUnauthorized, "Telegram не подтвердил вход");
    const User user = poker_.Users().Upsert(*profile, now);
    const std::string token = poker_.StartSession(request, user.id);
    return json::ToString(SessionJson(token, user));
  }

  if (path == "/api/logout") {
    poker_.EndSession(request);
    return "{}";
  }

  if (path.rfind("/api/arena/", 0) == 0) return HandleArena(request, path.substr(11));

  const auto user = poker_.CurrentUser(request);
  if (!user) return ErrorJson(request, HttpStatus::kUnauthorized, "Нужно войти");

  if (path == "/api/me") {
    return json::ToString(UserStore::ToJson(*user, false));
  }

  if (path == "/api/lobby") {
    json::ValueBuilder b(json::Type::kObject);
    b["tables"] = poker_.GetLobby().List(user->id);
    b["me"] = UserStore::ToJson(*user, false);
    return json::ToString(b.ExtractValue());
  }

  if (path == "/api/tables") {
    if (request.GetMethod() != server::http::HttpMethod::kPost) {
      return ErrorJson(request, HttpStatus::kMethodNotAllowed, "POST");
    }
    json::Value body;
    try {
      body = json::FromString(request.RequestBody());
    } catch (const std::exception&) {
      return ErrorJson(request, HttpStatus::kBadRequest, "Плохой JSON");
    }
    const auto created = poker_.GetLobby().CreatePrivate(*user, body["name"].As<std::string>(""),
                                                         body["bb"].As<Chips>(20), body["seats"].As<int>(6));
    if (!created.error.empty()) return ErrorJson(request, HttpStatus::kBadRequest, created.error);
    json::ValueBuilder b(json::Type::kObject);
    b["id"] = created.id;
    return json::ToString(b.ExtractValue());
  }

  if (path == "/api/bonus") {
    if (request.GetMethod() != server::http::HttpMethod::kPost) {
      return ErrorJson(request, HttpStatus::kMethodNotAllowed, "POST");
    }
    const auto result = poker_.Users().ClaimBonus(user->id, now);
    if (const auto* error = std::get_if<std::string>(&result)) {
      return ErrorJson(request, HttpStatus::kBadRequest, *error);
    }
    json::ValueBuilder b(json::Type::kObject);
    b["added"] = std::get<Chips>(result);
    b["me"] = UserStore::ToJson(*poker_.Users().Get(user->id), false);
    return json::ToString(b.ExtractValue());
  }

  if (path == "/api/leaderboard") {
    json::ValueBuilder list(json::Type::kArray);
    for (const auto& u : poker_.Users().Top(20)) {
      json::ValueBuilder v(json::Type::kObject);
      v["name"] = u.DisplayName();
      v["photo"] = u.photo_url;
      v["chips"] = u.balance + u.InPlay();
      v["hands"] = u.hands;
      v["handsWon"] = u.hands_won;
      v["me"] = u.id == user->id;
      list.PushBack(std::move(v));
    }
    json::ValueBuilder b(json::Type::kObject);
    b["top"] = std::move(list);
    return json::ToString(b.ExtractValue());
  }

  return ErrorJson(request, HttpStatus::kNotFound, "Нет такой ручки");
}

// Арена ИИ. view — открытая ручка для зрителей (трансляция, страница /tv),
// остальное — для раннера агентов по ключу в X-Arena-Key.
std::string ApiHandler::HandleArena(const server::http::HttpRequest& request, const std::string& method) const {
  const auto room = poker_.Arena();
  if (!room) return ErrorJson(request, HttpStatus::kNotFound, "Арены нет");

  if (method == "view") {
    std::int64_t since = -1;
    try {
      if (!request.GetArg("since").empty()) since = std::stoll(request.GetArg("since"));
    } catch (const std::exception&) {
    }
    // Дорожка комментаторов: только известные языки, чтобы адресом не наплодить лишних.
    return room->ArenaView(since, request.GetArg("lang") == "ru" ? "ru" : "en");
  }
  if (method == "audio") {
    std::optional<std::string> audio;
    try {
      audio = room->ArenaAudio(std::stoll(request.GetArg("id")));
    } catch (const std::exception&) {
    }
    if (!audio) return ErrorJson(request, HttpStatus::kNotFound, "Нет такой реплики");
    auto& response = request.GetHttpResponse();
    response.SetContentType("audio/ogg");
    response.SetHeader(std::string_view("Cache-Control"), "public, max-age=3600");
    return *audio;
  }

  if (!poker_.CheckArenaKey(request.GetHeader("X-Arena-Key"))) {
    return ErrorJson(request, HttpStatus::kForbidden, "Нужен ключ арены");
  }
  if (method == "state") return room->ArenaState();

  if (request.GetMethod() != server::http::HttpMethod::kPost) {
    return ErrorJson(request, HttpStatus::kMethodNotAllowed, "POST");
  }
  json::Value body;
  try {
    body = json::FromString(request.RequestBody());
  } catch (const std::exception&) {
    return ErrorJson(request, HttpStatus::kBadRequest, "Плохой JSON");
  }
  std::optional<std::string> error;
  if (method == "lineup") {
    std::vector<Room::AgentSpec> agents;
    for (const auto& a : body["agents"]) {
      agents.push_back({a["key"].As<std::string>(""), a["name"].As<std::string>(""), a["model"].As<std::string>(""),
                        a["profile"]});
      if (agents.back().key.empty() || agents.back().name.empty()) {
        return ErrorJson(request, HttpStatus::kBadRequest, "У агента нужны key и name");
      }
    }
    error = room->ArenaLineup(agents);
  } else if (method == "act") {
    const auto action = ParseAction(body["action"].As<std::string>(""));
    if (!action) return ErrorJson(request, HttpStatus::kBadRequest, "Не понял ход");
    error = room->ArenaAct(body["key"].As<std::string>(""), *action, body["amount"].As<Chips>(0),
                           body["thought"].As<std::string>(""), body["say"].As<std::string>(""));
  } else if (method == "table-talk") {
    error = room->ArenaChat(body["key"].As<std::string>(""), body["text"].As<std::string>(""));
  } else if (method == "speech") {
    std::string audio;
    try {
      audio = USERVER_NAMESPACE::crypto::base64::Base64Decode(body["audio"].As<std::string>(""));
    } catch (const std::exception&) {
      return ErrorJson(request, HttpStatus::kBadRequest, "Звук не в base64");
    }
    json::ValueBuilder b(json::Type::kObject);
    b["id"] = room->ArenaSpeech(body["who"].As<std::string>(""), body["kind"].As<std::string>("cast"),
                                body["text"].As<std::string>(""), body["ms"].As<std::int64_t>(0), std::move(audio),
                                body["scene"].As<std::string>(""), body["emo"].As<std::string>(""),
                                body["cut"].As<bool>(false),
                                body["lang"].As<std::string>("en") == "ru" ? "ru" : "en");
    return json::ToString(b.ExtractValue());
  } else if (method == "hold") {
    room->ArenaHold(body["ms"].As<std::int64_t>(0));
  } else if (method == "mood") {
    if (!body["mood"].IsObject()) return ErrorJson(request, HttpStatus::kBadRequest, "Нужен объект mood");
    room->ArenaMood(body["mood"]);
  } else if (method == "pause") {
    room->ArenaPause(body["paused"].As<bool>(false), body["reason"].As<std::string>(""));
  } else if (method == "start-soon") {
    room->ArenaStartSoon();
  } else {
    return ErrorJson(request, HttpStatus::kNotFound, "Нет такой ручки");
  }
  if (error) return ErrorJson(request, HttpStatus::kConflict, *error);
  return "{}";
}

// ------------------------------------------------------------------ вебсокет

WsHandler::WsHandler(const components::ComponentConfig& config, const components::ComponentContext& context)
    : WebsocketHandlerBase(config, context), poker_(context.FindComponent<PokerComponent>()) {}

bool WsHandler::HandleHandshake(server::http::HttpRequest& request, server::request::RequestContext& context) const {
  // Кука есть не всегда (Mini App в iframe у web.telegram.org) — тогда
  // токен придёт первым сообщением, а не в адресе, чтобы не светиться в логах.
  const auto user = poker_.CurrentUser(request);
  context.SetData<std::int64_t>("uid", user ? user->id : 0);
  return true;
}

void WsHandler::Handle(websocket::WebSocketConnection& ws, server::request::RequestContext& context) const {
  auto uid = context.GetData<std::int64_t>("uid");
  if (uid == 0) {
    websocket::Message first;
    ws.Recv(first);
    if (first.close_status) return;
    try {
      const auto msg = json::FromString(first.data);
      if (msg["op"].As<std::string>("") == "auth") {
        const auto id = poker_.GetAuth().CheckSession(msg["token"].As<std::string>(""), PokerComponent::Now());
        if (id && poker_.Users().Get(*id)) uid = *id;
      }
    } catch (const std::exception&) {
    }
    if (uid == 0) {
      ws.SendText(R"({"type":"error","text":"Нужно войти заново"})");
      ws.Close(websocket::CloseStatus::kPolicyViolation);
      return;
    }
  }
  auto sub = std::make_shared<Subscriber>(uid);
  engine::Mutex room_mutex;
  std::shared_ptr<Room> room;
  std::atomic<bool> closed{false};
  std::optional<websocket::CloseStatus> close_status;

  const auto current_room = [&] {
    std::lock_guard lock(room_mutex);
    return room;
  };
  const auto error = [&](const std::string& text) {
    json::ValueBuilder b(json::Type::kObject);
    b["type"] = "error";
    b["text"] = text;
    sub->Push(json::ToString(b.ExtractValue()));
  };

  const auto handle = [&](const std::string& raw, TimePoint& last_chat) {
    json::Value msg;
    try {
      msg = json::FromString(raw);
    } catch (const std::exception&) {
      return error("Не понял команду");
    }
    const std::string op = msg["op"].As<std::string>("");
    if (op == "ping") return sub->Push(R"({"type":"pong"})");
    if (op == "auth") return;  // уже вошёл по куке

    if (op == "watch") {
      auto next = poker_.GetLobby().Find(msg["table"].As<std::string>(""));
      if (!next) return error("Стол не найден — может, его уже закрыли");
      std::shared_ptr<Room> previous;
      {
        std::lock_guard lock(room_mutex);
        previous = std::exchange(room, next);
      }
      if (previous && previous != next) previous->Unsubscribe(sub.get());
      next->Subscribe(sub);
      return;
    }
    if (op == "unwatch") {
      std::shared_ptr<Room> previous;
      {
        std::lock_guard lock(room_mutex);
        previous = std::exchange(room, nullptr);
      }
      if (previous) previous->Unsubscribe(sub.get());
      return;
    }

    const auto r = current_room();
    if (!r) return error("Сначала откройте стол");
    const auto user = poker_.Users().Get(uid);
    if (!user) return error("Нужно войти заново");

    std::optional<std::string> result;
    if (op == "sit") {
      result = r->Sit(*user, msg["seat"].As<int>(-1), msg["buyin"].As<Chips>(0));
    } else if (op == "leave") {
      result = r->Leave(uid);
    } else if (op == "act") {
      const auto action = ParseAction(msg["action"].As<std::string>(""));
      if (!action) return error("Не понял ход");
      result = r->Act(uid, *action, msg["amount"].As<Chips>(0));
    } else if (op == "sitout") {
      result = r->SitOut(uid, msg["value"].As<bool>(true));
    } else if (op == "topup") {
      result = r->TopUp(uid, msg["amount"].As<Chips>(0));
    } else if (op == "bot") {
      result = r->AddBot(uid);
    } else if (op == "chat") {
      const auto now = Clock::now();
      if (now - last_chat < std::chrono::milliseconds(800)) return error("Не так быстро");
      last_chat = now;
      result = r->Chat(*user, msg["text"].As<std::string>(""));
    } else {
      result = "Не понял команду";
    }
    if (result) error(*result);
  };

  auto reader = utils::Async("ws-reader", [&] {
    websocket::Message message;
    TimePoint last_chat{};
    try {
      while (!engine::current_task::ShouldCancel()) {
        ws.Recv(message);
        if (message.close_status) {
          close_status = message.close_status;
          break;
        }
        handle(message.data, last_chat);
      }
    } catch (const std::exception& e) {
      LOG_INFO() << "ws reader stopped: " << e.what();
    }
    closed = true;
    sub->Notify();
  });

  try {
    while (!closed && !engine::current_task::ShouldCancel()) {
      // Тишина дольше ~100 с рвёт сокет у Cloudflare — шлём пульс.
      const bool woke = sub->WaitUntil(engine::Deadline::FromDuration(std::chrono::seconds(25)));
      if (closed) break;
      for (const auto& m : sub->TakeMessages()) ws.SendText(m);
      if (sub->TakeDirty()) {
        if (const auto r = current_room()) ws.SendText(r->SnapshotFor(uid));
      }
      if (!woke) ws.SendText(R"({"type":"hb"})");
    }
  } catch (const std::exception& e) {
    LOG_INFO() << "ws writer stopped: " << e.what();
  }

  if (const auto r = current_room()) r->Unsubscribe(sub.get());
  reader.SyncCancel();
  if (close_status) {
    try {
      ws.Close(*close_status);
    } catch (const std::exception&) {
    }
  }
}

}  // namespace poker
