#!/bin/sh
# Веса Chatterbox в tts/models. Curl, а не huggingface_hub: его xet-загрузка на этой
# машине висла на нуле. -C - докачивает оборванное, цикл — переживает обрывы сети.
#   ./fetch-models.sh        Turbo, английский эфир (models/turbo, ~2.8 ГБ)
#   ./fetch-models.sh silero русский эфир, Silero v4 (models/silero, 40 МБ)
#   ./fetch-models.sh mtl    многоязычный Chatterbox, для русского выключен (models/mtl, ~3.3 ГБ)
set -e
cd "$(dirname "$0")"
get() {  # репозиторий, файл
  while ! curl -fsSL --http1.1 -C - --retry 20 --retry-all-errors --speed-time 60 --speed-limit 1000 -o "$2" \
      "https://huggingface.co/$1/resolve/main/$2"; do
    sleep 5
  done
}
if [ "${1:-}" = silero ]; then
  mkdir -p models/silero && cd models/silero
  while ! curl -fsSL --http1.1 -C - --retry 20 --retry-all-errors -o v4_ru.pt https://models.silero.ai/models/tts/ru/v4_ru.pt; do
    sleep 5
  done
elif [ "${1:-}" = mtl ]; then
  mkdir -p models/mtl && cd models/mtl
  for f in ve.pt s3gen.pt grapheme_mtl_merged_expanded_v1.json conds.pt Cangjie5_TC.json t3_mtl23ls_v2.safetensors; do
    get ResembleAI/chatterbox "$f"
  done
else
  mkdir -p models/turbo && cd models/turbo
  for f in added_tokens.json conds.pt merges.txt special_tokens_map.json t3_turbo_v1.yaml tokenizer_config.json \
           vocab.json ve.safetensors s3gen_meanflow.safetensors t3_turbo_v1.safetensors; do
    get ResembleAI/chatterbox-turbo "$f"
  done
fi
du -sh .
