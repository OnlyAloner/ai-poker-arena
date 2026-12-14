#include "auth.hpp"

#include <algorithm>
#include <charconv>
#include <mutex>
#include <random>
#include <vector>

#include <userver/crypto/algorithm.hpp>
#include <userver/crypto/hash.hpp>
#include <userver/formats/json/serialize.hpp>

namespace poker {

namespace json = USERVER_NAMESPACE::formats::json;
namespace hash = USERVER_NAMESPACE::crypto::hash;
using USERVER_NAMESPACE::crypto::algorithm::AreStringsEqualConstTime;

namespace {

int HexValue(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

std::string UrlDecode(std::string_view in) {
  std::string out;
  out.reserve(in.size());
  for (std::size_t i = 0; i < in.size(); ++i) {
    if (in[i] == '+') {
      out += ' ';
    } else if (in[i] == '%' && i + 2 < in.size() && HexValue(in[i + 1]) >= 0 && HexValue(in[i + 2]) >= 0) {
      out += static_cast<char>(HexValue(in[i + 1]) * 16 + HexValue(in[i + 2]));
      i += 2;
    } else {
      out += in[i];
    }
  }
  return out;
}

// key=value по алфавиту через \n — так Telegram считает, что подписывал.
std::string DataCheckString(std::vector<std::pair<std::string, std::string>> fields) {
  std::sort(fields.begin(), fields.end());
  std::string out;
  for (const auto& [k, v] : fields) {
    if (!out.empty()) out += '\n';
    out += k;
    out += '=';
    out += v;
  }
  return out;
}

std::optional<std::int64_t> ToInt(std::string_view s) {
  std::int64_t v = 0;
  const auto [ptr, ec] = std::from_chars(s.data(), s.data() + s.size(), v);
  if (ec != std::errc{} || ptr != s.data() + s.size()) return std::nullopt;
  return v;
}

bool Fresh(std::int64_t auth_date, std::int64_t now) {
  return auth_date > 0 && now - auth_date <= kAuthMaxAgeSec && auth_date - now <= 300;
}

}  // namespace

std::unordered_map<std::string, std::string> ParseQuery(std::string_view query) {
  std::unordered_map<std::string, std::string> out;
  while (!query.empty()) {
    const auto amp = query.find('&');
    const auto pair = query.substr(0, amp);
    const auto eq = pair.find('=');
    if (eq != std::string_view::npos) {
      out[UrlDecode(pair.substr(0, eq))] = UrlDecode(pair.substr(eq + 1));
    }
    if (amp == std::string_view::npos) break;
    query.remove_prefix(amp + 1);
  }
  return out;
}

Auth::Auth(std::string bot_token, std::string session_secret)
    : bot_token_(std::move(bot_token)), session_secret_(std::move(session_secret)) {}

std::string Auth::RandomHex(std::size_t bytes) {
  static constexpr char kHex[] = "0123456789abcdef";
  std::random_device rd;
  std::string out;
  out.reserve(bytes * 2);
  for (std::size_t i = 0; i < bytes; ++i) {
    const auto b = static_cast<unsigned>(rd() & 0xFF);
    out += kHex[b >> 4];
    out += kHex[b & 0xF];
  }
  return out;
}

std::optional<TgProfile> Auth::CheckWidget(const json::Value& params, std::int64_t now) const {
  if (bot_token_.empty() || !params.IsObject() || !params.HasMember("hash")) return std::nullopt;
  std::vector<std::pair<std::string, std::string>> fields;
  std::string received;
  for (const auto& [key, value] : json::Items(params)) {
    std::string v;
    if (value.IsString()) {
      v = value.As<std::string>();
    } else if (value.IsInt64() || value.IsUInt64()) {
      v = std::to_string(value.As<std::int64_t>());
    } else {
      continue;
    }
    if (key == "hash") {
      received = v;
    } else {
      fields.emplace_back(std::string(key), std::move(v));
    }
  }
  const std::string secret = hash::Sha256(bot_token_, hash::OutputEncoding::kBinary);
  const std::string expected = hash::HmacSha256(secret, DataCheckString(fields), hash::OutputEncoding::kHex);
  if (!AreStringsEqualConstTime(expected, received)) return std::nullopt;

  TgProfile p;
  for (const auto& [k, v] : fields) {
    if (k == "id") p.id = ToInt(v).value_or(0);
    if (k == "first_name") p.first_name = v;
    if (k == "last_name") p.last_name = v;
    if (k == "username") p.username = v;
    if (k == "photo_url") p.photo_url = v;
    if (k == "auth_date" && !Fresh(ToInt(v).value_or(0), now)) return std::nullopt;
  }
  if (p.id <= 0) return std::nullopt;
  return p;
}

std::optional<TgProfile> Auth::CheckWebApp(std::string_view init_data, std::int64_t now) const {
  if (bot_token_.empty() || init_data.empty()) return std::nullopt;
  const auto parsed = ParseQuery(init_data);
  const auto hash_it = parsed.find("hash");
  if (hash_it == parsed.end()) return std::nullopt;

  std::vector<std::pair<std::string, std::string>> with_signature;
  std::vector<std::pair<std::string, std::string>> without_signature;
  for (const auto& [k, v] : parsed) {
    if (k == "hash") continue;
    with_signature.emplace_back(k, v);
    if (k != "signature") without_signature.emplace_back(k, v);
  }
  const std::string secret = hash::HmacSha256("WebAppData", bot_token_, hash::OutputEncoding::kBinary);
  // Поле signature (Bot API 8.0) одни клиенты кладут в проверочную строку,
  // другие нет — подпись ключом бота годится любая из двух.
  const bool ok =
      AreStringsEqualConstTime(hash::HmacSha256(secret, DataCheckString(with_signature)), hash_it->second) ||
      AreStringsEqualConstTime(hash::HmacSha256(secret, DataCheckString(without_signature)), hash_it->second);
  if (!ok) return std::nullopt;

  const auto date_it = parsed.find("auth_date");
  if (date_it == parsed.end() || !Fresh(ToInt(date_it->second).value_or(0), now)) return std::nullopt;
  const auto user_it = parsed.find("user");
  if (user_it == parsed.end()) return std::nullopt;

  const auto user = json::FromString(user_it->second);
  TgProfile p;
  p.id = user["id"].As<std::int64_t>(0);
  p.first_name = user["first_name"].As<std::string>("");
  p.last_name = user["last_name"].As<std::string>("");
  p.username = user["username"].As<std::string>("");
  p.photo_url = user["photo_url"].As<std::string>("");
  if (p.id <= 0) return std::nullopt;
  return p;
}

std::string Auth::IssueSession(std::int64_t user_id, std::int64_t now) const {
  const std::string body = "v1." + std::to_string(user_id) + "." + std::to_string(now + kSessionTtlSec);
  return body + "." + hash::HmacSha256(session_secret_, body);
}

std::optional<std::int64_t> Auth::CheckSession(std::string_view token, std::int64_t now) const {
  const auto last_dot = token.rfind('.');
  if (last_dot == std::string_view::npos || token.substr(0, 3) != "v1.") return std::nullopt;
  const auto body = token.substr(0, last_dot);
  if (!AreStringsEqualConstTime(hash::HmacSha256(session_secret_, body), token.substr(last_dot + 1))) {
    return std::nullopt;
  }
  const auto rest = body.substr(3);
  const auto dot = rest.find('.');
  if (dot == std::string_view::npos) return std::nullopt;
  const auto uid = ToInt(rest.substr(0, dot));
  const auto expires = ToInt(rest.substr(dot + 1));
  if (!uid || !expires || *expires < now) return std::nullopt;
  return uid;
}

std::string Auth::IssueLink(const TgProfile& profile, std::int64_t now) {
  std::string token = RandomHex(24);
  std::lock_guard lock(links_mutex_);
  for (auto it = links_.begin(); it != links_.end();) {
    it = it->second.expires < now ? links_.erase(it) : std::next(it);
  }
  links_[token] = Link{profile, now + kLinkTtlSec};
  return token;
}

std::optional<TgProfile> Auth::RedeemLink(const std::string& token, std::int64_t now) {
  std::lock_guard lock(links_mutex_);
  const auto it = links_.find(token);
  if (it == links_.end()) return std::nullopt;
  const Link link = it->second;
  links_.erase(it);
  if (link.expires < now) return std::nullopt;
  return link.profile;
}

}  // namespace poker
