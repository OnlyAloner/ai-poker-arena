#include <userver/formats/json/serialize.hpp>
#include <userver/utest/utest.hpp>

#include "auth.hpp"

using namespace poker;

namespace {
constexpr auto kToken = "123456:TEST-token-for-unit-tests-only_xx";
constexpr std::int64_t kNow = 1790000100;
}  // namespace

TEST(Auth, Widget) {
  Auth auth(kToken, "secret-secret-secret-secret-secret");
  const auto params = USERVER_NAMESPACE::formats::json::FromString(
      R"({"id":42,"first_name":"Иван","username":"ivan","auth_date":1790000000,)"
      R"("hash":"9d5f3fbb3adc47e28a1960db826e086d79e437878430918e24233dc3df863bdc"})");
  const auto profile = auth.CheckWidget(params, kNow);
  ASSERT_TRUE(profile);
  EXPECT_EQ(profile->id, 42);
  EXPECT_EQ(profile->first_name, "Иван");
  // Просроченная подпись и чужой ключ не проходят.
  EXPECT_FALSE(auth.CheckWidget(params, kNow + 2 * kAuthMaxAgeSec));
  Auth other("999:other", "secret-secret-secret-secret-secret");
  EXPECT_FALSE(other.CheckWidget(params, kNow));
}

TEST(Auth, WebApp) {
  Auth auth(kToken, "secret-secret-secret-secret-secret");
  const std::string init =
      "query_id=AAE1&user=%7B%22id%22%3A77%2C%22first_name%22%3A%22%D0%9C%D0%B0%D1%80%D0%B8%D1%8F%22%2C%22last_"
      "name%22%3A%22%D0%9A%22%2C%22username%22%3A%22masha%22%7D&auth_date=1790000000&signature=abc&hash="
      "891b6c357a48e37e633e7997e057f341f693acc8c75d895a885e6c90f27f3f16";
  const auto profile = auth.CheckWebApp(init, kNow);
  ASSERT_TRUE(profile);
  EXPECT_EQ(profile->id, 77);
  EXPECT_EQ(profile->first_name, "Мария");
  EXPECT_EQ(profile->username, "masha");
  std::string forged = init;
  forged.replace(forged.find("77"), 2, "78");
  EXPECT_FALSE(auth.CheckWebApp(forged, kNow));
}

TEST(Auth, Session) {
  Auth auth("", "secret-secret-secret-secret-secret");
  const auto token = auth.IssueSession(5, kNow);
  EXPECT_EQ(auth.CheckSession(token, kNow), 5);
  EXPECT_FALSE(auth.CheckSession(token, kNow + kSessionTtlSec + 1));
  std::string forged = token;
  forged[3] = '6';
  EXPECT_FALSE(auth.CheckSession(forged, kNow));
  Auth other("", "another-secret-another-secret-xx");
  EXPECT_FALSE(other.CheckSession(token, kNow));
}

UTEST(Auth, OneTimeLink) {
  Auth auth("", "secret-secret-secret-secret-secret");
  TgProfile p{9, "Оля", "", "", ""};
  const auto link = auth.IssueLink(p, kNow);
  const auto got = auth.RedeemLink(link, kNow + 10);
  ASSERT_TRUE(got);
  EXPECT_EQ(got->id, 9);
  EXPECT_FALSE(auth.RedeemLink(link, kNow + 11));  // второй раз нельзя
  const auto late = auth.IssueLink(p, kNow);
  EXPECT_FALSE(auth.RedeemLink(late, kNow + kLinkTtlSec + 1));
}
