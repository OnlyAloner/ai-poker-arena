#!/bin/sh
# Сторож файла входа CLI в контейнерах арены (poker-arena и русской дорожки poker-arena-ru).
#
# Будке комментаторов (arena/booth.py) примонтирован один файл —
# ~/.claude/.credentials.json, общий с хозяйским CLI. Монтирование файла
# держится за иноду: когда CLI на хосте обновляет токен, он пишет новый файл и
# переименовывает его на место старого, а контейнер остаётся со старым и
# получает «OAuth session expired». Эфир от этого не молчит — будка уходит на
# шаблоны, — но и Claude больше не говорит. Лечится пересозданием контейнера;
# сторож сравнивает иноды и пересоздаёт только при расхождении. Тот же приём,
# что у игры VERBOSE (~/verbose/tools/creds-guard.sh).
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CREDS="${POKER_CREDS:-$HOME/.claude/.credentials.json}"
INSIDE=/home/app/.claude/.credentials.json

mine=$(stat -c %i "$CREDS" 2>/dev/null || echo "")
[ -n "$mine" ] || exit 0                    # файла нет — не наше дело

# Будка у обеих дорожек эфира: английской (arena) и русской (arena-ru).
for pair in poker-arena:arena poker-arena-ru:arena-ru; do
  box=${pair%%:*}
  service=${pair#*:}
  theirs=$(docker exec "$box" stat -c %i "$INSIDE" 2>/dev/null | tr -d '\r' || echo "")
  [ -n "$theirs" ] || continue              # контейнер не поднят или будка без входа
  [ "$mine" = "$theirs" ] && continue       # один и тот же файл, всё хорошо
  echo "$box: файл входа на хосте подменён (инода $theirs -> $mine), пересоздаю"
  docker compose --project-directory "$HERE" up -d --no-deps --force-recreate "$service"
  echo "$box: контейнер пересоздан, вход снова общий с хостом"
done
