# Голос комментаторов с интонацией: Chatterbox-Turbo на видеокарте (server.py).
# Карта — через CDI (compose: devices nvidia.com/gpu=all), веса — томом из
# tts/models (качает fetch-models.sh, в git их нет: 2.8 ГБ).
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates libsndfile1 \
 && rm -rf /var/lib/apt/lists/*
RUN pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124
RUN pip install "chatterbox-tts @ git+https://github.com/resemble-ai/chatterbox.git@master" soundfile
# Под uid хозяина кэшам numba/torch нужен дом на запись; сеть моделям не нужна.
ENV HF_HUB_OFFLINE=1 HOME=/tmp NUMBA_CACHE_DIR=/tmp TQDM_DISABLE=1
WORKDIR /app
COPY server.py fast_t3.py bench.py ./
COPY ref ./ref
CMD ["python", "server.py"]
