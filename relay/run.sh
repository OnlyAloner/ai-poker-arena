#!/bin/bash
# Ретранслятор эфира на VPS (с 25.09). Дом шлёт один поток SRT по туннелю
# (tv/restream.sh с TV_RELAY), здесь его раздают на площадки. Ключи едут с домом
# в streamid: на диске VPS их нет, а сменил ключ на странице токенов — поедет новый.
#
#   RELAY_ADDR   где слушать SRT (:8890) и статус (:8891) — адрес VPS в туннеле
#   RELAY_FROM   кому можно публиковать — адрес дома в туннеле
set -u
ADDR=${RELAY_ADDR:-10.10.0.1}
FROM=${RELAY_FROM:-10.10.0.2}
mkdir -p /tmp/push /tmp/www
echo ok >/tmp/www/ok

# Порты — только в туннеле, публиковать — только дому: кто пишет в путь, тот
# выбирает, с какими ключами его раздать.
cat >/tmp/mediamtx.yml <<YML
logLevel: warn
api: yes
apiAddress: 127.0.0.1:9997
rtsp: yes
rtspTransports: [tcp]
rtspAddress: 127.0.0.1:8554
rtmp: no
hls: no
webrtc: no
moq: no
srt: yes
srtAddress: $ADDR:8890
authInternalUsers:
  - user: any
    ips: ['$FROM/32']
    permissions:
      - action: publish
  - user: any
    ips: ['127.0.0.1/32']
    permissions:
      - action: read
      - action: api
paths:
  "~^tv(-[a-z]+)?$":
    runOnAvailable: /onair.sh
    runOnAvailableRestart: yes
YML

# Прогресс площадок — дому: сторож моста смотрит его в poker-tv (tv/restream.sh,
# mirror). /<путь>.txt, строка на площадку: имя, mtime файла прогресса, его хвост.
status() {
  local d f path
  while sleep 5; do
    for d in /tmp/push/*/; do
      [ -d "$d" ] || continue
      path=$(basename "$d")
      for f in "$d"push-*; do
        [ -e "$f" ] || continue
        printf '%s\t%s\t%s\n' "${f##*/push-}" "$(stat -c %Y "$f")" "$(tail -n 12 "$f" | tr '\n' ' ')"
      done >"/tmp/www/$path.txt.new"
      mv "/tmp/www/$path.txt.new" "/tmp/www/$path.txt"
    done
  done
}
status &
busybox httpd -f -p "$ADDR:8891" -h /tmp/www &
mediamtx /tmp/mediamtx.yml &
# Упал любой — выходим, docker поднимет заново (и дождётся туннеля: без wg0
# адрес не занять).
wait -n
exit 1
