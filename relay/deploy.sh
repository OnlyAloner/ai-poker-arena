#!/bin/bash
# Выкатка эфира на VPS: закоммиченное (git archive HEAD — чужие полуготовые
# правки в ~/poker не уедут) → /opt/poker-relay → docker compose up. Ключи
# площадок из ~/poker/.env кладём в /opt/poker-keys.env (600, вне каталога
# выкатки): на странице токенов они по-прежнему вносятся дома.
#
#   --keys   только ключи и пересоздать эфир — так зовёт poker-keys.path, когда
#            страница токенов переписала ~/poker/.env
set -euo pipefail
cd "$(dirname "$0")/.."
VPS=${VPS:-root@10.10.0.1}
vps() { ssh -i ~/.ssh/home_to_vps -o ConnectTimeout=10 -o BatchMode=yes "$VPS" "$@"; }

{ grep -E '^(YOUTUBE|TWITCH|KICK)_STREAM_KEY=' .env || true; } |
  vps 'umask 077; cat >/opt/poker-keys.env.new && mv /opt/poker-keys.env.new /opt/poker-keys.env'

if [ "${1:-}" = --keys ]; then
  vps 'cd /opt/poker-relay/relay && docker compose up -d air'
  exit 0
fi

git archive HEAD relay tv |
  vps '
    set -e
    rm -rf /opt/poker-relay.new && mkdir -p /opt/poker-relay.new
    tar -x -C /opt/poker-relay.new
    rm -rf /opt/poker-relay && mv /opt/poker-relay.new /opt/poker-relay
    cd /opt/poker-relay/relay && docker compose up -d --build'
