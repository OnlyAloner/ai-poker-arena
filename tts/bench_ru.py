"""Замер русского голоса (многоязычный Chatterbox): скорость и образцы по эмоциям в out/ru_*.ogg.

docker run --rm --device nvidia.com/gpu=all -v $PWD:/app -v $PWD/models:/models:ro -w /app \
  --entrypoint python poker-tts:local bench_ru.py
"""
import time
from pathlib import Path

import soundfile as sf
import torch
from chatterbox.mtl_tts import ChatterboxMultilingualTTS

EMO_RU = {"joy": (0.8, 0.35), "shock": (0.85, 0.35), "angry": (0.75, 0.4), "nervous": (0.7, 0.4),
          "happy": (0.65, 0.45), "smug": (0.55, 0.5), "think": (0.45, 0.5), "bored": (0.35, 0.55),
          "sad": (0.4, 0.5), "": (0.5, 0.5)}
LINES = [
    ("norman", "joy", "Олл-ин! Манитейкер ставит всё, и весь стол замирает, друзья!"),
    ("kara", "smug", "Четыре. Сегодня это было уже четыре раза, Норман."),
    ("norman", "shock", "Один к восьми? Не может быть! По ощущениям — через раз!"),
    ("kara", "sad", "И на этом забег Хармлесс окончен. Жестокий ривер."),
    ("norman", "nervous", "Ривер... Сейчас решается весь турнир. Хеллмут — шестьдесят два процента, Дварн — тридцать восемь."),
    ("kara", "think", "У Айвори пара королей с тузом, и Дварну нужна одна из двух оставшихся семёрок."),
]
model = ChatterboxMultilingualTTS.from_local("/models/mtl", device="cuda")
conds = {}
for who in ("norman", "kara"):
    model.prepare_conditionals(f"ref/ru/{who}.wav", exaggeration=0.5)
    conds[who] = model.conds
Path("out").mkdir(exist_ok=True)
for i, (who, emo, text) in enumerate(LINES):
    ex, cfg = EMO_RU[emo]
    model.conds = conds[who]
    torch.cuda.synchronize(); t = time.time()
    wav = model.generate(text, language_id="ru", exaggeration=ex, cfg_weight=cfg)
    torch.cuda.synchronize(); dt = time.time() - t
    a = wav.squeeze().cpu().numpy(); sec = len(a) / model.sr
    sf.write(f"out/ru_{i}_{who}_{emo}.ogg", a, model.sr, format="OGG", subtype="VORBIS")
    print(f"{who:6} {emo:7} audio {sec:4.1f}s synth {dt:4.1f}s rtf {dt / sec:.2f}", flush=True)
print("vram peak GB", round(torch.cuda.max_memory_allocated() / 2**30, 2))
