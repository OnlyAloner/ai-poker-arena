#include "service.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstdlib>
#include <mutex>

#include <boost/filesystem/operations.hpp>

#include <userver/clients/http/component.hpp>
#include <userver/components/component_config.hpp>
#include <userver/components/component_context.hpp>
#include <userver/engine/async.hpp>
#include <userver/engine/sleep.hpp>
#include <userver/engine/task/cancel.hpp>
#include <userver/formats/json/serialize.hpp>
#include <userver/formats/json/value_builder.hpp>
#include <userver/fs/blocking/read.hpp>
#include <userver/fs/blocking/write.hpp>
#include <userver/fs/read.hpp>
#include <userver/fs/write.hpp>
#include <userver/logging/log.hpp>
#include <userver/server/http/http_response_cookie.hpp>
#include <userver/yaml_config/merge_schemas.hpp>

namespace poker {

namespace components = USERVER_NAMESPACE::components;
namespace engine = USERVER_NAMESPACE::engine;
namespace json = USERVER_NAMESPACE::formats::json;
namespace http = USERVER_NAMESPACE::server::http;
namespace utils = USERVER_NAMESPACE::utils;
namespace fs = USERVER_NAMESPACE::fs;

namespace {

std::string Env(const char* name, std::string fallback = {}) {
  const char* value = std::getenv(name);
  return value && *value ? std::string(value) : std::move(fallback);
}

// Ключ подписи сессий: из окружения или сгенерированный и сохранённый рядом с данными.
std::string LoadSessionSecret(const std::string& dir) {
  if (auto secret = Env("POKER_SESSION_SECRET"); !secret.empty()) return secret;
  const std::string path = dir + "/session.key";
  if (fs::blocking::FileExists(path)) {
    auto secret = fs::blocking::ReadFileContents(path);
    if (secret.size() >= 32) return secret;
  }
  auto secret = Auth::RandomHex(32);
  fs::blocking::RewriteFileContentsAtomically(path, secret, boost::filesystem::perms::owner_read |
                                                               boost::filesystem::perms::owner_write);
  return secret;
}

TableConfig PublicTable(std::string id, std::string name, Chips bb, int seats) {
  TableConfig c;
  c.id = std::move(id);
  c.name = std::move(name);
  c.big_blind = bb;
  c.small_blind = bb / 2;
  c.max_seats = seats;
  c.min_buyin = bb * 20;
  c.max_buyin = bb * 100;
  return c;
}

// Стол, где играют только ИИ-агенты, — турнирный: стеки и блайнды ставит
// турнир (src/tournament.*). Паузы длиннее обычных — зрителю надо успеть
// прочитать мысли и разглядеть вскрытие.
TableConfig ArenaTable() {
  // Десять мест: полный стол садится весь, остальные форматы — на места 0–5 (tournament.cpp, SeatsFor).
  TableConfig c = PublicTable("ai", "ИИ-арена", 100, 10);
  c.min_buyin = 1;
  c.max_buyin = 1'000'000'000;
  c.arena = true;
  c.tournament = true;
  c.english = true;
  c.turn_time = std::chrono::seconds(45);
  // ARENA_PACE — множитель пауз: 0.05 гоняет турнир за минуты (только для проверки).
  const double pace = std::stod(Env("ARENA_PACE", "1"));
  const auto ms = [pace](int v) { return std::chrono::milliseconds(static_cast<std::int64_t>(v * pace)); };
  c.street_pause = ms(1500);
  c.runout_pause = ms(2500);
  c.runout_river_pause = ms(5000);   // олл-ин: сердцебиение перед ривером
  c.runout_reveal_pause = ms(3500);  // и медленный ривер до вскрытия
  c.runout_hold_max = ms(6000);      // договорить до следующей карты — не дольше этого сверху
  c.showdown_pause = ms(8000);
  c.fold_win_pause = ms(3500);
  c.start_pause = ms(3000);
  return c;
}

json::Value EmptyObject() { return json::ValueBuilder(json::Type::kObject).ExtractValue(); }

json::Value InlineKeyboard(std::initializer_list<json::Value> rows) {
  json::ValueBuilder keyboard(json::Type::kArray);
  for (const auto& row : rows) keyboard.PushBack(row);
  json::ValueBuilder markup(json::Type::kObject);
  markup["inline_keyboard"] = std::move(keyboard);
  return markup.ExtractValue();
}

json::Value Row(std::initializer_list<json::Value> buttons) {
  json::ValueBuilder row(json::Type::kArray);
  for (const auto& b : buttons) row.PushBack(b);
  return row.ExtractValue();
}

json::Value WebAppButton(const std::string& text, const std::string& url) {
  json::ValueBuilder b(json::Type::kObject);
  b["text"] = text;
  b["web_app"]["url"] = url;
  return b.ExtractValue();
}

json::Value UrlButton(const std::string& text, const std::string& url) {
  json::ValueBuilder b(json::Type::kObject);
  b["text"] = text;
  b["url"] = url;
  return b.ExtractValue();
}

}  // namespace

PokerComponent::PokerComponent(const components::ComponentConfig& config,
                               const components::ComponentContext& context)
    : ComponentBase(config, context),
      fs_task_processor_(context.GetTaskProcessor(config["fs-task-processor"].As<std::string>())),
      http_(context.FindComponent<components::HttpClient>().GetHttpClient()),
      data_dir_(Env("POKER_DATA_DIR", "/data")),
      public_url_(Env("POKER_PUBLIC_URL", "https://poker.onlyalonery.uz")),
      dev_login_(Env("POKER_DEV_LOGIN") == "1"),
      arena_key_(Env("POKER_ARENA_KEY")) {
  while (!public_url_.empty() && public_url_.back() == '/') public_url_.pop_back();
  secure_cookie_ = public_url_.rfind("https://", 0) == 0;

  boost::filesystem::create_directories(data_dir_);
  const std::string users_path = data_dir_ + "/users.json";
  if (fs::blocking::FileExists(users_path)) {
    users_.LoadFrom(fs::blocking::ReadFileContents(users_path));
  }
  const std::string arena_path = data_dir_ + "/arena.json";
  if (fs::blocking::FileExists(arena_path)) {
    arena_stats_.LoadFrom(fs::blocking::ReadFileContents(arena_path));
  }
  // Перерыв между турнирами и шаг сетки стартов, в минутах (для локальной проверки — единицы).
  TournamentOptions tour_options;
  tour_options.break_ms = std::stoll(Env("ARENA_BREAK_MIN", "6")) * 60 * 1000;
  tour_options.grid_ms = std::stoll(Env("ARENA_GRID_MIN", "5")) * 60 * 1000;
  tour_options.first_ms = std::stoll(Env("ARENA_FIRST_MIN", "2")) * 60 * 1000;
  tournament_ = std::make_unique<Tournament>(tour_options);
  const std::string tour_path = data_dir_ + "/tournament.json";
  if (fs::blocking::FileExists(tour_path)) {
    try {
      tournament_->Load(fs::blocking::ReadFileContents(tour_path),
                        std::chrono::duration_cast<std::chrono::milliseconds>(
                            std::chrono::system_clock::now().time_since_epoch())
                            .count());
    } catch (const std::exception& e) {
      LOG_ERROR() << "tournament.json unreadable, starting fresh: " << e.what();
    }
  }
  LOG_WARNING() << "poker: " << users_.Size() << " players loaded, bot "
                << (Env("POKER_BOT_TOKEN").empty() ? "not configured" : "configured")
                << (dev_login_ ? ", DEV LOGIN ENABLED" : "");

  auth_ = std::make_unique<Auth>(Env("POKER_BOT_TOKEN"), LoadSessionSecret(data_dir_));
  lobby_ = std::make_unique<Lobby>(users_);
  lobby_->AddPublic(PublicTable("t1", "Новички", 10, 6));
  lobby_->AddPublic(PublicTable("t2", "Кухня", 50, 6));
  lobby_->AddPublic(PublicTable("t3", "Один на один", 100, 2));
  lobby_->AddPublic(PublicTable("t4", "Хайроллеры", 200, 9));
  if (!arena_key_.empty()) lobby_->AddPublic(ArenaTable(), &arena_stats_, tournament_.get());

  save_task_.Start("poker-save", std::chrono::seconds(3), [this] { Save(); });
  sweep_task_.Start("poker-sweep", std::chrono::seconds(60), [this] { lobby_->Sweep(); });
  if (auth_->HasBot()) {
    bot_task_ = engine::CriticalAsyncNoTracing([this] { BotLoop(); });
  }
}

PokerComponent::~PokerComponent() {
  if (bot_task_.IsValid()) bot_task_.SyncCancel();
  sweep_task_.Stop();
  save_task_.Stop();
  // Столы гасим до последнего сохранения; фишки на них вернутся при старте.
  lobby_->Clear();
  users_.TakeDirty();
  try {
    std::lock_guard lock(save_mutex_);
    fs::blocking::RewriteFileContentsAtomically(data_dir_ + "/users.json", users_.Serialize(),
                                                boost::filesystem::perms::owner_read |
                                                    boost::filesystem::perms::owner_write);
    fs::blocking::RewriteFileContentsAtomically(data_dir_ + "/arena.json", arena_stats_.Serialize(),
                                                boost::filesystem::perms::owner_read |
                                                    boost::filesystem::perms::owner_write);
    fs::blocking::RewriteFileContentsAtomically(data_dir_ + "/tournament.json", tournament_->Serialize(),
                                                boost::filesystem::perms::owner_read |
                                                    boost::filesystem::perms::owner_write);
  } catch (const std::exception& e) {
    LOG_ERROR() << "final save failed: " << e.what();
  }
}

USERVER_NAMESPACE::yaml_config::Schema PokerComponent::GetStaticConfigSchema() {
  return USERVER_NAMESPACE::yaml_config::MergeSchemas<components::ComponentBase>(R"(
type: object
description: poker game state, auth and telegram bot
additionalProperties: false
properties:
    fs-task-processor:
        type: string
        description: task processor for file IO
)");
}

std::int64_t PokerComponent::Now() {
  return std::chrono::duration_cast<std::chrono::seconds>(std::chrono::system_clock::now().time_since_epoch())
      .count();
}

std::string PokerComponent::BotUsername() const {
  std::lock_guard lock(bot_mutex_);
  return bot_username_;
}

void PokerComponent::Save() {
  const auto perms = boost::filesystem::perms::owner_read | boost::filesystem::perms::owner_write;
  std::lock_guard lock(save_mutex_);
  if (users_.TakeDirty()) {
    fs::RewriteFileContentsAtomically(fs_task_processor_, data_dir_ + "/users.json", users_.Serialize(), perms);
  }
  if (arena_stats_.TakeDirty()) {
    fs::RewriteFileContentsAtomically(fs_task_processor_, data_dir_ + "/arena.json", arena_stats_.Serialize(), perms);
  }
  if (const auto room = Arena()) {
    if (auto tour = room->TakeTournamentSave()) {
      fs::RewriteFileContentsAtomically(fs_task_processor_, data_dir_ + "/tournament.json", *tour, perms);
    }
  }
}

std::shared_ptr<Room> PokerComponent::Arena() const {
  return arena_key_.empty() ? nullptr : lobby_->Find("ai");
}

bool PokerComponent::CheckArenaKey(const std::string& key) const {
  if (arena_key_.empty() || key.size() != arena_key_.size()) return false;
  unsigned char diff = 0;
  for (std::size_t i = 0; i < key.size(); ++i) diff |= static_cast<unsigned char>(key[i] ^ arena_key_[i]);
  return diff == 0;
}

// ------------------------------------------------------------------- сессии

std::optional<User> PokerComponent::CurrentUser(const http::HttpRequest& request) const {
  std::string token = request.GetCookie(std::string(kCookie));
  if (token.empty()) token = request.GetHeader(kSessionHeader);
  if (token.empty()) token = request.GetArg("s");
  if (token.empty()) return std::nullopt;
  const auto uid = auth_->CheckSession(token, Now());
  if (!uid) return std::nullopt;
  return users_.Get(*uid);
}

std::string PokerComponent::StartSession(const http::HttpRequest& request, std::int64_t user_id) const {
  const std::string token = auth_->IssueSession(user_id, Now());
  http::Cookie cookie(std::string(kCookie), token);
  cookie.SetPath("/").SetHttpOnly().SetMaxAge(std::chrono::seconds(kSessionTtlSec)).SetSameSite("Lax");
  if (secure_cookie_) cookie.SetSecure();
  request.GetHttpResponse().SetCookie(std::move(cookie));
  return token;
}

void PokerComponent::EndSession(const http::HttpRequest& request) const {
  http::Cookie cookie(std::string(kCookie), "");
  cookie.SetPath("/").SetHttpOnly().SetMaxAge(std::chrono::seconds(0)).SetSameSite("Lax");
  if (secure_cookie_) cookie.SetSecure();
  request.GetHttpResponse().SetCookie(std::move(cookie));
}

// ---------------------------------------------------------------------- бот

json::Value PokerComponent::BotCall(const std::string& method, const json::Value& body,
                                    std::chrono::milliseconds timeout) {
  // Ключ бота живёт в адресе — в логи уходит адрес без него.
  auto response = http_.CreateRequest()
                      .post("https://api.telegram.org/bot" + auth_->BotToken() + "/" + method, json::ToString(body))
                      .headers({{"Content-Type", "application/json"}})
                      .timeout(timeout)
                      .SetLoggedUrl("https://api.telegram.org/bot***/" + method)
                      .perform();
  auto doc = json::FromString(response->body());
  if (!doc["ok"].As<bool>(false)) {
    throw std::runtime_error("telegram " + method + ": " + doc["description"].As<std::string>("no description"));
  }
  return doc;
}

void PokerComponent::BotLoop() {
  while (!engine::current_task::ShouldCancel()) {
    try {
      const auto me = BotCall("getMe", EmptyObject(), std::chrono::seconds(10));
      std::lock_guard lock(bot_mutex_);
      bot_username_ = me["result"]["username"].As<std::string>("");
      break;
    } catch (const std::exception& e) {
      LOG_WARNING() << "bot getMe failed: " << e.what();
      engine::InterruptibleSleepFor(std::chrono::seconds(30));
    }
  }
  LOG_WARNING() << "bot @" << BotUsername() << " is up";

  // Кнопка «Играть» рядом с полем ввода и список команд — один раз на старте.
  try {
    json::ValueBuilder menu(json::Type::kObject);
    menu["menu_button"]["type"] = "web_app";
    menu["menu_button"]["text"] = "Играть";
    menu["menu_button"]["web_app"]["url"] = public_url_ + "/";
    BotCall("setChatMenuButton", menu.ExtractValue(), std::chrono::seconds(10));

    json::ValueBuilder commands(json::Type::kObject);
    json::ValueBuilder list(json::Type::kArray);
    json::ValueBuilder start(json::Type::kObject);
    start["command"] = "start";
    start["description"] = "Сесть за покер";
    list.PushBack(start.ExtractValue());
    json::ValueBuilder login(json::Type::kObject);
    login["command"] = "login";
    login["description"] = "Ссылка для входа с компьютера";
    list.PushBack(login.ExtractValue());
    commands["commands"] = std::move(list);
    BotCall("setMyCommands", commands.ExtractValue(), std::chrono::seconds(10));
    BotCall("deleteWebhook", EmptyObject(), std::chrono::seconds(10));
  } catch (const std::exception& e) {
    LOG_WARNING() << "bot setup failed: " << e.what();
  }

  std::int64_t offset = 0;
  while (!engine::current_task::ShouldCancel()) {
    try {
      json::ValueBuilder body(json::Type::kObject);
      body["offset"] = offset;
      body["timeout"] = 25;
      json::ValueBuilder allowed(json::Type::kArray);
      allowed.PushBack("message");
      body["allowed_updates"] = std::move(allowed);
      const auto updates = BotCall("getUpdates", body.ExtractValue(), std::chrono::seconds(35));
      for (const auto& update : updates["result"]) {
        offset = std::max(offset, update["update_id"].As<std::int64_t>() + 1);
        if (update.HasMember("message")) {
          try {
            HandleMessage(update["message"]);
          } catch (const std::exception& e) {
            LOG_WARNING() << "bot message failed: " << e.what();
          }
        }
      }
    } catch (const std::exception& e) {
      if (engine::current_task::ShouldCancel()) break;
      LOG_WARNING() << "bot poll failed: " << e.what();
      engine::InterruptibleSleepFor(std::chrono::seconds(5));
    }
  }
}

void PokerComponent::SendLoginLink(std::int64_t chat_id, const TgProfile& profile, const std::string& table) {
  const std::string token = auth_->IssueLink(profile, Now());
  std::string link = public_url_ + "/auth/link?t=" + token;
  std::string app = public_url_ + "/";
  if (!table.empty()) {
    link += "&table=" + table;
    app += "#t=" + table;
  }
  json::ValueBuilder body(json::Type::kObject);
  body["chat_id"] = chat_id;
  body["text"] = table.empty()
                     ? "🃏 Покер на игровые фишки. Жми «Играть» — откроется прямо здесь.\n\n"
                       "С компьютера — кнопка «Войти в браузере»: ссылка одноразовая и живёт 10 минут."
                     : "🃏 Тебя зовут за покерный стол. Жми «Сесть за стол».";
  body["reply_markup"] = InlineKeyboard({
      Row({WebAppButton(table.empty() ? "Играть" : "Сесть за стол", app)}),
      Row({UrlButton("Войти в браузере", link)}),
  });
  BotCall("sendMessage", body.ExtractValue(), std::chrono::seconds(10));
}

void PokerComponent::HandleMessage(const json::Value& message) {
  if (message["chat"]["type"].As<std::string>("") != "private") return;
  const auto& from = message["from"];
  TgProfile profile;
  profile.id = from["id"].As<std::int64_t>(0);
  profile.first_name = from["first_name"].As<std::string>("");
  profile.last_name = from["last_name"].As<std::string>("");
  profile.username = from["username"].As<std::string>("");
  if (profile.id <= 0 || from["is_bot"].As<bool>(false)) return;
  const std::int64_t chat_id = message["chat"]["id"].As<std::int64_t>();
  const std::string text = message["text"].As<std::string>("");

  std::string table;
  const std::string start_prefix = "/start t_";
  if (text.rfind(start_prefix, 0) == 0) {
    table = text.substr(start_prefix.size());
    // id стола — только буквы и цифры
    table.erase(std::remove_if(table.begin(), table.end(), [](char c) { return !std::isalnum(static_cast<unsigned char>(c)); }),
                table.end());
    if (table.size() > 16) table.clear();
  }
  SendLoginLink(chat_id, profile, table);
}

}  // namespace poker
