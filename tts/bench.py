"""Замер Chatterbox: скорость на реплику и образцы по эмоциям для прослушки (в out/).

docker run --rm --device nvidia.com/gpu=all -v $PWD:/app -v $PWD/models:/models:ro -w /app poker-tts:local python bench.py
"""
import sys, time
import torch, soundfile as sf

LINES = [  # (кто, эмоция, текст, текст с метками для Turbo)
    ("norman", "joy", "He shoves! All in! The whole table goes quiet, folks!", "He shoves! All in! [gasp] The whole table goes quiet, folks!"),
    ("kara", "smug", "Four. It's been four times tonight, Norman.", "[chuckle] Four. It's been four times tonight, Norman."),
    ("norman", "shock", "One in eight? That can't be right. It feels like half!", "One in eight? [gasp] That can't be right. It feels like half!"),
    ("kara", "sad", "And that's the end of the run for the Fox. Brutal river.", "[sigh] And that's the end of the run for the Fox. Brutal river."),
    ("norman", "nervous", "Here comes the river... this is for the whole tournament.", "Here comes the river... [clear throat] this is for the whole tournament."),
    ("kara", "bored", "It's a coin flip with one slightly heavier side, Norman.", "It's a coin flip with one slightly heavier side, Norman. [sigh]"),
]
STYLE = {"joy": "[happy]", "happy": "[happy]", "shock": "[surprised]", "angry": "[angry]", "nervous": "[fear]",
         "smug": "[sarcastic]", "sad": "[sigh]", "bored": "", "think": ""}

def run(model, name, kw):
    for i, (who, emo, plain, tagged) in enumerate(LINES):
        text, extra = kw(emo, plain, tagged)
        torch.cuda.synchronize(); t = time.time()
        wav = model.generate(text, audio_prompt_path=f"ref/{who}.wav", **extra)
        torch.cuda.synchronize(); dt = time.time() - t
        a = wav.squeeze().cpu().numpy(); sec = len(a) / model.sr
        sf.write(f"out/{name}_{i}_{who}_{emo}.wav", a, model.sr)
        print(f"{name} {who:6} {emo:7} audio {sec:4.1f}s synth {dt:4.1f}s rtf {dt/sec:.2f}", flush=True)
    print(name, "vram peak GB", round(torch.cuda.max_memory_allocated() / 2**30, 2), flush=True)

if __name__ == "__main__":
    # python bench.py [slow] [fast] — родной цикл transformers и/или быстрый (fast_t3), вариант «стиль + звуки».
    from chatterbox.tts_turbo import ChatterboxTurboTTS
    import fast_t3
    which = sys.argv[1:] or ["slow", "fast"]
    m = ChatterboxTurboTTS.from_local("/models/turbo", device="cuda")
    style = lambda emo, p, t: ((STYLE.get(emo, "") + " " + t).strip(), {})  # noqa: E731
    if "slow" in which:
        run(m, "slow", style)
    if "fast" in which:
        fast_t3.install(m)
        m.prepare_conditionals("ref/norman.wav")
        m.generate("Warming up the booth.")  # захват графов
        run(m, "fast", style)
