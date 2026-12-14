# Ретранслятор эфира на VPS: MediaMTX принимает поток дома по SRT, площадки
# раздаёт тот же tv/restream.sh, что раньше работал дома.
FROM bluenviron/mediamtx:1.21.1 AS mediamtx

FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl procps busybox \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 relay
COPY --from=mediamtx /mediamtx /usr/local/bin/mediamtx
COPY relay/run.sh relay/onair.sh tv/restream.sh /
USER relay
CMD ["/run.sh"]
