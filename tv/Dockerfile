# Эфир арены ИИ: Chromium в виртуальном экране открывает /tv, ffmpeg снимает
# экран и звук в MediaMTX, оттуда — ссылка с плеером (HLS) и площадки (см. run.sh).
FROM bluenviron/mediamtx:1.21.1 AS mediamtx

FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      chromium xvfb ffmpeg pulseaudio pulseaudio-utils ca-certificates curl procps \
      fonts-inter fonts-noto-core fonts-noto-color-emoji fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 tv
# Страница просмотра (web.py) — отдельным слоем, чтобы не качать заново Chromium.
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
COPY --from=mediamtx /mediamtx /usr/local/bin/mediamtx
RUN mkdir -p -m 1777 /tmp/.X11-unix
COPY run.sh capture.sh restream.sh web.py live.html /
USER tv
EXPOSE 8080
CMD ["/run.sh"]
