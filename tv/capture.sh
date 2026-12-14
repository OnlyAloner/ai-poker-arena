#!/bin/bash
# Захват эфира: Chromium в виртуальном экране открывает /tv, ffmpeg снимает
# экран и звук и отдаёт один поток в MediaMTX (rtsp://127.0.0.1:8554/<путь>).
# Запускает и гасит его сам MediaMTX (см. run.sh): по первому зрителю ссылки
# или сразу, если есть ключ площадки.
#
#   TV_URL   что показываем (по умолчанию http://poker:8080/tv)
#   TV_SIZE  кадр, по умолчанию 1280x720; TV_FPS — 30; TV_KBPS — 2000
#            (с TV_RELAY — CRF с потолком TV_RELAY_KBPS, 900)
set -u
SIZE=${TV_SIZE:-1280x720}
FPS=${TV_FPS:-30}
KBPS=${TV_KBPS:-2000}
URL=${TV_URL:-http://poker:8080/tv}
DEST=rtsp://127.0.0.1:8554/${MTX_PATH:-tv}
W=${SIZE%x*}
H=${SIZE#*x}

PIDS=()
FF=
cleanup() {
  trap - INT TERM EXIT
  [ -f /tmp/chrome.pid ] && PIDS+=("$(cat /tmp/chrome.pid)")
  kill $FF "${PIDS[@]}" 2>/dev/null
  pulseaudio --kill 2>/dev/null
  wait 2>/dev/null
  exit 0
}
trap cleanup INT TERM EXIT

export DISPLAY=:99
rm -f /tmp/.X99-lock /tmp/.X11-unix/X99
Xvfb :99 -screen 0 "${W}x${H}x24" -nolisten tcp -ac &
PIDS+=($!)

# Звук: браузер играет голоса в виртуальный выход tv, ffmpeg пишет его монитор.
export XDG_RUNTIME_DIR=/tmp/xdg
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
pulseaudio --kill 2>/dev/null
pulseaudio -D --exit-idle-time=-1 --disallow-exit --log-target=stderr 2>/tmp/pulse.log
for _ in 1 2 3 4 5 6 7 8 9 10; do pactl info >/dev/null 2>&1 && break; sleep 0.5; done
pactl load-module module-null-sink sink_name=tv sink_properties=device.description=tv >/dev/null
pactl set-default-sink tv
sleep 1

browser() {
  rm -rf /tmp/chrome
  chromium --no-sandbox --remote-debugging-port=9222 --kiosk --no-first-run --no-default-browser-check --disable-infobars \
    --disable-dev-shm-usage --disable-gpu --hide-scrollbars --noerrdialogs --disable-translate \
    --disable-features=Translate,MediaRouter --lang=en-US --accept-lang=en-US \
    --autoplay-policy=no-user-gesture-required --password-store=basic --user-data-dir=/tmp/chrome \
    --window-position=0,0 --window-size="${W},${H}" --force-device-scale-factor=1 "$URL" \
    >>/tmp/chrome.log 2>&1 &
  echo $! >/tmp/chrome.pid
}
browser
sleep 6

# Сторож: страница /tv раз в 5 с меняет заголовок (tv-fx.js). Встал заголовок
# на минуту или браузер не отвечает — рендерер завис или упал, картинка в эфире
# замерла: перезапускаем браузер. DevTools слушает только внутри контейнера.
watchdog() {
  local last="" same=0 title
  while sleep 15; do
    title=$(curl -s --max-time 5 http://127.0.0.1:9222/json/list | grep -m1 '"title"' || true)
    if [ -n "$title" ] && [ "$title" != "$last" ]; then
      last=$title
      same=0
      continue
    fi
    same=$((same + 1))
    [ "$same" -lt 4 ] && continue
    echo "tv: страница не отвечает минуту (${title:-нет ответа}) — перезапуск браузера"
    kill "$(cat /tmp/chrome.pid)" 2>/dev/null
    sleep 3
    browser
    sleep 10
    last=""
    same=0
  done
}
watchdog &
PIDS+=($!)

# Кадр — 720p30, ключевой кадр раз в 2 с: на те же 2 с режутся сегменты HLS.
# Площадкам (YouTube, Twitch, Kick) — ровный CBR, как они просят. Только ссылка —
# качество CRF с потолком: стол почти статичен, и поток выходит в разы тоньше
# 2 Мбит/с, а домашний канал вверх узкий (CBR добивал бы его пустыми байтами).
# Площадки через VPS (TV_RELAY) — тоже CRF: CBR там гнал 2.1 Мбит/с по Wi-Fi,
# а столу хватает ~0.4 в среднем и ~0.9 на пиках (замер 25.09 на записи эфира,
# на глаз без разницы). Площадки такой поток принимают как есть.
AKBPS=128
if [ "${TV_PLATFORMS:-0}" = 1 ] && [ -n "${TV_RELAY:-}" ]; then
  KBPS=${TV_RELAY_KBPS:-900}
  AKBPS=96
  RATE=(-crf "${TV_CRF:-25}" -maxrate "${KBPS}k" -bufsize "$((KBPS * 2))k")
elif [ "${TV_PLATFORMS:-0}" = 1 ]; then
  RATE=(-b:v "${KBPS}k" -minrate "${KBPS}k" -maxrate "${KBPS}k" -bufsize "$((KBPS * 2))k" -x264-params nal-hrd=cbr)
else
  RATE=(-crf "${TV_CRF:-23}" -maxrate "${KBPS}k" -bufsize "$((KBPS * 2))k")
fi
while true; do
  if ! kill -0 "$(cat /tmp/chrome.pid)" 2>/dev/null; then
    echo "tv: браузер упал, перезапуск"
    browser
    sleep 6
  fi
  echo "tv: снимаю ${URL} ${W}x${H}@${FPS} ${KBPS}k"
  ffmpeg -hide_banner -loglevel warning -nostdin \
    -thread_queue_size 512 -f x11grab -draw_mouse 0 -video_size "${W}x${H}" -framerate "$FPS" -i :99 \
    -thread_queue_size 1024 -f pulse -i tv.monitor \
    -c:v libx264 -preset veryfast -tune animation -pix_fmt yuv420p -profile:v high \
    "${RATE[@]}" \
    -g "$((FPS * 2))" -keyint_min "$((FPS * 2))" -sc_threshold 0 \
    -af volume=0.8 -c:a aac -b:a "${AKBPS}k" -ar 44100 -ac 2 \
    -progress /tmp/progress -f rtsp -rtsp_transport tcp "$DEST" &
  FF=$!
  wait "$FF"
  echo "tv: ffmpeg вышел с кодом $?, повтор через 3 с"
  sleep 3
done
