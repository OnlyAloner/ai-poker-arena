#!/bin/bash
# Ретрансляция готового потока на площадки — без перекодирования, по ffmpeg на
# каждую, у каждой свой повтор: упал Kick — YouTube и Twitch идут дальше.
# Запускает MediaMTX, когда поток пошёл (runOnAvailable), гасит, когда встал.
# Тот же скрипт раздаёт площадки и на VPS (relay/): дома тогда уходит один поток.
#
#   YOUTUBE_STREAM_KEY  YouTube Studio → Трансляция → ключ
#   TWITCH_STREAM_KEY   Twitch → Creator Dashboard → Settings → Stream → Primary Stream key
#   KICK_STREAM_KEY     Kick → Creator Dashboard → Settings → Stream URL & Key
#   *_STREAM_URL        свой адрес приёма вместо стандартного (с TV_RELAY не действует)
#   TV_RELAY            srt://… ретранслятора на VPS: площадки раздаёт он, ключи едут
#                       в streamid; TV_RELAY_PATH — путь там (по умолчанию как здесь)
#   PUSH_DIR, PUSH_RETRY  где прогресс ffmpeg (/tmp) и пауза перед повтором (10 с)
set -u
SRC=rtsp://127.0.0.1:8554/${MTX_PATH:-tv}
DIR=${PUSH_DIR:-/tmp}
RETRY=${PUSH_RETRY:-10}
# Ключи из сообщений ffmpeg вырезаем (журнал читает сторож) — через окружение,
# чтобы не светить их ещё и в аргументах awk.
export MASK="${YOUTUBE_STREAM_KEY:-} ${TWITCH_STREAM_KEY:-} ${KICK_STREAM_KEY:-}"

PIDS=()
stop() {
  trap - INT TERM
  local p
  for p in "${PIDS[@]}"; do pkill -P "$p"; kill "$p"; done 2>/dev/null
  wait
  exit 0
}
trap stop INT TERM

push() {                                  # push <имя> <адрес> [формат]
  local name=$1 url=$2 fmt=${3:-flv} ff age
  local progress=$DIR/push-$name
  while true; do
    echo "tv: → $name"
    ffmpeg -hide_banner -loglevel warning -nostdin -rtsp_transport tcp -i "$SRC" \
      -c copy -progress "$progress" -f "$fmt" "$url" \
      2> >(awk '{ n = split(ENVIRON["MASK"], k, " "); for (i = 1; i <= n; i++) gsub(k[i], "***"); print; fflush() }' >&2) &
    ff=$!
    touch "$progress"
    # Встал канал до площадки — ffmpeg висит на мёртвом сокете и сам не выходит
    # (Kick 24.09 так простоял полчаса). Нет прогресса 20 с (и на подключении тоже —
    # файл заводим сами до первой записи ffmpeg) — рубим и переподключаемся.
    while kill -0 "$ff" 2>/dev/null; do
      sleep 5
      age=$(( $(date +%s) - $(stat -c %Y "$progress") ))
      if [ "$age" -gt 20 ]; then
        echo "tv: $name стоит ${age} с — переподключаюсь"
        kill -9 "$ff" 2>/dev/null
      fi
    done
    wait "$ff" 2>/dev/null
    echo "tv: $name отвалился, повтор через $RETRY с"
    sleep "$RETRY"
  done
}

# Сторож моста судит площадки по $DIR/push-<площадка> в этом контейнере — кладём
# сюда прогресс ретранслятора вместе с его временем. Встал VPS или путь до него —
# файлы стареют, и сторож видит то же, что при зависшем ffmpeg.
mirror() {                                # mirror <адрес статуса>
  local name stamp tail
  while sleep 5; do
    curl -fsS --max-time 4 "$1" 2>/dev/null |
      while IFS=$'\t' read -r name stamp tail; do
        [[ $name =~ ^[A-Za-z]+$ && $stamp =~ ^[0-9]+$ ]] || continue
        printf '%s\n' "$tail" >"$DIR/push-$name"
        touch -d "@$stamp" "$DIR/push-$name"
      done
  done
}

# Площадки раздаёт VPS (с 25.09): домашний Wi-Fi два потока CBR не тянул —
# MediaMTX выкидывал кадры отстающему ffmpeg («reader is too slow»), и Twitch с
# Kick рвались раз по 15 в сутки. Туда уходит один поток SRT: всплески Wi-Fi он
# переживает повтором пакетов в пределах latency (2 с), а не рвёт соединение.
if [ -n "${TV_RELAY:-}" ]; then
  keys=""
  for p in YOUTUBE TWITCH KICK; do
    k=${p}_STREAM_KEY
    [ -n "${!k:-}" ] && keys+="${keys:+;}${p,,}=${!k}"
  done
  [ -z "$keys" ] && exec sleep infinity
  path=${TV_RELAY_PATH:-${MTX_PATH:-tv}}
  host=${TV_RELAY#*://}
  host=${host%%[:/?]*}
  RETRY=${PUSH_RETRY:-3}
  push VPS "$TV_RELAY?streamid=publish:$path:$keys&latency=2000000&pkt_size=1316" mpegts &
  PIDS+=($!)
  mirror "${TV_RELAY_STATUS:-http://$host:8891}/$path.txt" &
  PIDS+=($!)
  wait
  exit 0
fi

started=0
start() {
  [ -z "$3" ] && return
  push "$1" "$2/$3" &
  PIDS+=($!)
  started=1
}
start YouTube "${YOUTUBE_STREAM_URL:-rtmp://a.rtmp.youtube.com/live2}" "${YOUTUBE_STREAM_KEY:-}"
start Twitch "${TWITCH_STREAM_URL:-rtmp://live.twitch.tv/app}" "${TWITCH_STREAM_KEY:-}"
start Kick "${KICK_STREAM_URL:-rtmps://fa723fc1b171.global-contribute.live-video.net:443/app}" "${KICK_STREAM_KEY:-}"
[ "$started" = 0 ] && exec sleep infinity
wait
