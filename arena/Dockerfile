# Раннер арены: персонажи ходят через Jev, голоса — Kokoro на процессоре (см. agents.py),
# слова комментаторов — Claude через CLI хозяина (booth.py; бинарь и вход монтирует compose).
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir httpx==0.28.1 kokoro-onnx==0.6.1 soundfile==0.14.0
# Модель и голоса — отдельным слоем, чтобы правка кода не качала 300 МБ заново.
RUN mkdir -p /models && python - <<'PY'
import urllib.request
base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
for src, dst in (("kokoro-v1.0.onnx", "kokoro.onnx"), ("voices-v1.0.bin", "voices.bin")):
    urllib.request.urlretrieve(base + src, "/models/" + dst)
PY
RUN chmod -R a+rX /models
# Дом CLI модели: uid хозяина (compose запускает под 1000:1000), ca-certificates — иначе CLI
# не установит TLS. Сам дом — том arena-home, файл входа монтируется внутрь него.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home --shell /usr/sbin/nologin app \
 && mkdir -p /home/app/.claude \
 && chown -R app:app /home/app
ENV HOME=/home/app
WORKDIR /app
# Все модули раннера разом — новый файл не надо дописывать сюда.
COPY *.py ./
CMD ["python", "agents.py"]
