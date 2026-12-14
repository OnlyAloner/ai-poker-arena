#include <userver/utest/utest.hpp>

#include "utf8.hpp"

using poker::CleanText;

TEST(Utf8, KeepsValidAndCutsOnBoundary) {
  EXPECT_EQ(CleanText("Тестовый", 60), "Тестовый");  // последняя «й» не теряется
  EXPECT_EQ(CleanText("Тестовый", 15), "Тестовы");    // 15 байт — посреди «й»
  EXPECT_EQ(CleanText("  привет 👋 ", 100), "привет 👋");
}

TEST(Utf8, DropsBrokenBytesAndControls) {
  EXPECT_EQ(CleanText("a\xD0z", 10), "az");
  EXPECT_EQ(CleanText("a\xC0\xAFz", 10), "az");      // «длинная» форма
  EXPECT_EQ(CleanText("a\xED\xA0\x80z", 10), "az");  // суррогат
  EXPECT_EQ(CleanText("a\nb\tc", 10), "abc");
}
