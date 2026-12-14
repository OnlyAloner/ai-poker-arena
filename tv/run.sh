#!/bin/bash
# Эфир арены ИИ: один захват /tv (capture.sh) → MediaMTX → ссылка и площадки.
#
#   ссылка     страница с плеером и HLS (web.py на :8080) — всегда
#   площадки   YOUTUBE_STREAM_KEY, TWITCH_STREAM_KEY, KICK_STREAM_KEY (restream.sh)
#
# Без ключей захват спит и просыпается по первому зрителю ссылки (через ~2 мин
# после последнего гаснет) — стол играет, только пока его смотрят. Есть хоть
# один ключ или TV_ALWAYS=1 — эфир идёт постоянно.
set -u
export TV_PLATFORMS=0
[ -n "${YOUTUBE_STREAM_KEY:-}${TWITCH_STREAM_KEY:-}${KICK_STREAM_KEY:-}" ] && TV_PLATFORMS=1
if [ "${TV_ALWAYS:-}" = 1 ] || [ "$TV_PLATFORMS" = 1 ]; then
  export TV_ALWAYS=1
  start="    runOnInit: /capture.sh
    runOnInitRestart: yes"
  remux=yes
  echo "tv: эфир постоянный, площадки:$([ -n "${YOUTUBE_STREAM_KEY:-}" ] && echo -n ' YouTube')$([ -n "${TWITCH_STREAM_KEY:-}" ] && echo -n ' Twitch')$([ -n "${KICK_STREAM_KEY:-}" ] && echo -n ' Kick')"
else
  export TV_ALWAYS=0
  start="    runOnDemand: /capture.sh
    runOnDemandRestart: yes
    runOnDemandStartTimeout: 40s
    runOnDemandCloseAfter: 60s"
  remux=no
  echo "tv: эфир по требованию — захват проснётся с первым зрителем ссылки"
fi

# web.py ходит в MediaMTX как CDN: одна общая сессия по этому секрету, в адресах
# сегментов нет личной сессии зрителя — и Cloudflare раздаёт один сегмент всем.
export TV_CDN_SECRET=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')

cat >/tmp/mediamtx.yml <<EOF
logLevel: warn
api: yes
apiAddress: 127.0.0.1:9997
rtsp: yes
rtspTransports: [tcp]
rtspAddress: 127.0.0.1:8554
rtmp: no
webrtc: no
srt: no
moq: no
hls: yes
hlsAddress: 127.0.0.1:8888
hlsAlwaysRemux: $remux
hlsVariant: fmp4
hlsSegmentCount: 7
hlsSegmentDuration: 2s
hlsMuxerCloseAfter: 60s
hlsCDNSecret: $TV_CDN_SECRET
paths:
  tv:
$start
    runOnAvailable: /restream.sh
    runOnAvailableRestart: yes
EOF

python3 /web.py &
exec mediamtx /tmp/mediamtx.yml
