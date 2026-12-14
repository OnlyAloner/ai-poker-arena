cmake_minimum_required(VERSION 3.14)
project(poker CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(userver COMPONENTS core REQUIRED)

# Логика игры отдельно — её же гоняют тесты.
add_library(poker_objs OBJECT
    src/arena.cpp
    src/cards.cpp
    src/table.cpp
    src/tournament.cpp
    src/users.cpp
    src/auth.cpp
    src/lobby.cpp
    src/service.cpp
    src/handlers.cpp
)
target_include_directories(poker_objs PUBLIC src)
target_link_libraries(poker_objs PUBLIC userver::core)

add_executable(poker src/main.cpp)
target_link_libraries(poker PRIVATE poker_objs)

option(POKER_TESTS "Build unit tests" ON)
if(POKER_TESTS)
    add_executable(poker_unittest tests/cards_test.cpp tests/table_test.cpp tests/tournament_test.cpp
        tests/auth_test.cpp tests/utf8_test.cpp)
    target_link_libraries(poker_unittest PRIVATE poker_objs userver::utest)
    add_test(NAME poker_unittest COMMAND poker_unittest)
endif()
