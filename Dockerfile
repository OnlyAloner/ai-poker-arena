# Сборка на официальном образе userver, запуск — на голой Ubuntu с нужными .so.
FROM ghcr.io/userver-framework/ubuntu-24.04-userver:latest AS build
WORKDIR /src
COPY CMakeLists.txt ./
COPY src ./src
COPY tests ./tests
RUN cmake -B build -GNinja -DCMAKE_BUILD_TYPE=Release \
 && ninja -C build -j"$(nproc)" \
 && ./build/poker_unittest --gtest_brief=1 \
 && strip build/poker
# Все разделяемые библиотеки бинарника, кроме glibc — она в рантайме своя.
# /lib в Ubuntu 24.04 — ссылка на /usr/lib, поэтому всё складываем в один каталог.
RUN mkdir -p /deps/usr/lib/x86_64-linux-gnu \
 && ldd build/poker | awk '/=> \// {print $3}' \
    | grep -vE '/(libc|libm|libdl|libpthread|librt|ld-linux[^/]*)\.so' \
    | xargs -I{} cp -L {} /deps/usr/lib/x86_64-linux-gnu/

FROM ubuntu:24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl tzdata \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /deps/ /
RUN ldconfig
COPY --from=build /src/build/poker /app/poker
COPY configs /app/configs
COPY static /app/static
RUN mkdir -p /data && chmod 777 /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/ping || exit 1
CMD ["/app/poker", "--config", "/app/configs/static_config.yaml"]
