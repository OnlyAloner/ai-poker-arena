#!/bin/bash
# Дом начал публиковать путь $MTX_PATH: ключи площадок — из его streamid
# (publish:<путь>:twitch=…;kick=…), MediaMTX отдаёт их в MTX_QUERY %-кодом.
set -u
q=$(printf '%b' "${MTX_QUERY//%/\\x}")
IFS=';' read -ra pairs <<<"$q"
for kv in "${pairs[@]}"; do
  case ${kv%%=*} in
    youtube) export YOUTUBE_STREAM_KEY=${kv#*=} ;;
    twitch)  export TWITCH_STREAM_KEY=${kv#*=} ;;
    kick)    export KICK_STREAM_KEY=${kv#*=} ;;
  esac
done
export PUSH_DIR=/tmp/push/$MTX_PATH PUSH_RETRY=3
mkdir -p "$PUSH_DIR"
rm -f "$PUSH_DIR"/push-*
exec /restream.sh
