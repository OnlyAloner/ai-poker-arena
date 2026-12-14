"""Быстрый цикл T3 для Chatterbox-Turbo: шаг декодера одним CUDA-графом.

Родной inference_turbo гоняет GPT-2 (24 слоя) через transformers по токену за
шаг: ~19 мс на токен, из них почти всё — Python и запуск ядер, а не счёт (25
токенов = секунда речи). Здесь тот же шаг записан руками поверх статического
KV-кэша, вместе с выборкой токена (температура → top-k → top-p → штраф за
повтор, как у LogitsProcessorList в оригинале), и захвачен в CUDA-графы (по
графу на корзину длины кэша, BUCKETS): шаг — один replay. Веса в fp16 (bf16
грубее: расходится с оригиналом в 8 раз сильнее) — шаг упирается в чтение весов
из памяти карты: ~4 мс на токен против ~19.5 у оригинала. Префикс (голос + текст) считает сам
transformers, его кэш переносится в статический.

Проверка: python fast_t3.py — сверяет логиты шага с transformers и меряет скорость.
"""
from __future__ import annotations

import logging
import math

import torch
import torch.nn.functional as F

log = logging.getLogger("tts")

MAX_LEN = 2048   # префикс (~300–400) + до 1000 речевых токенов
CHUNK = 16       # столько шагов между проверками «сказал ли стоп»
# Внимание читает весь кэш графа, поэтому графов несколько — по длине кэша:
# шаг на позиции 500 не должен таскать через память все 2048 позиций.
BUCKETS = (384, 512, 640, 768, 1024, 1280, 1536, 2048)


class FastT3:
    def __init__(self, t3, dtype: torch.dtype = torch.float16, max_len: int = MAX_LEN) -> None:
        self.t3, self.dtype, self.max_len = t3, dtype, max_len
        tf = t3.tfmr
        cfg = tf.config
        self.H, self.D = cfg.n_head, cfg.n_embd // cfg.n_head
        self.eps = cfg.layer_norm_epsilon
        self.stop = t3.hp.stop_speech_token
        dev = next(t3.parameters()).device
        w = lambda p: p.detach().to(dtype).contiguous()  # noqa: E731
        self.layers = [dict(
            ln1=(w(b.ln_1.weight), w(b.ln_1.bias)), ln2=(w(b.ln_2.weight), w(b.ln_2.bias)),
            attn=(w(b.attn.c_attn.weight), w(b.attn.c_attn.bias)), proj=(w(b.attn.c_proj.weight), w(b.attn.c_proj.bias)),
            fc=(w(b.mlp.c_fc.weight), w(b.mlp.c_fc.bias)), out=(w(b.mlp.c_proj.weight), w(b.mlp.c_proj.bias)),
        ) for b in tf.h]
        self.ln_f = (w(tf.ln_f.weight), w(tf.ln_f.bias))
        self.wpe, self.emb = w(tf.wpe.weight), w(t3.speech_emb.weight)
        self.head_w, self.head_b = w(t3.speech_head.weight), w(t3.speech_head.bias)
        V = self.head_w.shape[0]
        L = len(self.layers)
        # Состояние графа: всё статическое, меняется только на месте.
        self.K = torch.zeros(L, 1, self.H, max_len, self.D, dtype=dtype, device=dev)
        self.Vc = torch.zeros_like(self.K)
        self.ar = torch.arange(max_len, device=dev)
        self.pos = torch.zeros(1, dtype=torch.long, device=dev)      # куда пишется текущий токен
        self.gen = torch.zeros(1, dtype=torch.long, device=dev)      # сколько уже сгенерировано
        self.token = torch.zeros(1, dtype=torch.long, device=dev)
        self.seen = torch.zeros(V, dtype=torch.bool, device=dev)     # для штрафа за повтор
        self.out = torch.zeros(max_len, dtype=torch.long, device=dev)
        self.logits = torch.zeros(1, V, dtype=torch.float32, device=dev)
        self.params = (0.8, 1000, 0.95, 1.2)
        self.buckets = tuple(b for b in BUCKETS if b <= max_len)
        self.graphs: dict[int, torch.cuda.CUDAGraph] = {}
        self.graph_params = None

    # ---------------------------------------------------------------- шаг
    def _core(self, span: int | None = None) -> None:
        """Токен self.token на позиции self.pos → логиты следующего (self.logits).

        span — сколько позиций кэша видит внимание (корзина графа); pos < span.
        """
        span = span or self.max_len
        x = (self.emb[self.token] + self.wpe[self.pos]).view(1, 1, -1)
        mask = (self.ar[:span] <= self.pos).view(1, 1, 1, -1)
        for i, p in enumerate(self.layers):
            h = F.layer_norm(x, x.shape[-1:], *p["ln1"], self.eps)
            qkv = torch.addmm(p["attn"][1], h.view(1, -1), p["attn"][0]).view(1, 3, self.H, self.D)
            q, k, v = (qkv[:, j].unsqueeze(2) for j in range(3))  # [1, H, 1, D]
            self.K[i].index_copy_(2, self.pos, k)
            self.Vc[i].index_copy_(2, self.pos, v)
            a = F.scaled_dot_product_attention(q, self.K[i, :, :, :span], self.Vc[i, :, :, :span], attn_mask=mask)
            x = x + torch.addmm(p["proj"][1], a.reshape(1, -1), p["proj"][0]).view(1, 1, -1)
            h = F.layer_norm(x, x.shape[-1:], *p["ln2"], self.eps)
            m = F.gelu(torch.addmm(p["fc"][1], h.view(1, -1), p["fc"][0]), approximate="tanh")
            x = x + torch.addmm(p["out"][1], m, p["out"][0]).view(1, 1, -1)
        x = F.layer_norm(x, x.shape[-1:], *self.ln_f, self.eps)
        self.logits.copy_(torch.addmm(self.head_b, x.view(1, -1), self.head_w.t()).float())

    def _pick(self, logits: torch.Tensor) -> torch.Tensor:
        """Выборка как у LogitsProcessorList оригинала: температура, top-k, top-p, штраф за повтор."""
        temp, top_k, top_p, rep = self.params
        vals, idx = torch.topk(logits / temp, top_k, dim=-1)       # по убыванию
        probs = vals.softmax(-1)
        above = probs.cumsum(-1) - probs                            # масса строго выше токена
        vals = vals.masked_fill(above >= top_p, -math.inf)
        seen = self.seen[idx]
        vals = torch.where(seen, torch.where(vals > 0, vals / rep, vals * rep), vals)
        noise = torch.empty_like(vals).exponential_()
        choice = (vals.softmax(-1) / noise).argmax(-1)              # выборка по распределению
        return idx.gather(-1, choice.view(1, 1)).view(1)

    def _step(self, span: int | None = None) -> None:
        self._core(span)
        nxt = self._pick(self.logits)
        self.token.copy_(nxt)
        self.out.index_copy_(0, self.gen, nxt)
        self.seen.index_fill_(0, nxt, True)
        self.pos.add_(1)
        self.gen.add_(1)

    def _capture(self) -> None:
        self.graphs.clear()
        pool = None
        for span in self.buckets:
            self.pos.fill_(0)
            s = torch.cuda.Stream()
            s.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(s):
                for _ in range(3):  # прогрев перед захватом (cuBLAS, SDPA)
                    self._step(span)
            torch.cuda.current_stream().wait_stream(s)
            g = torch.cuda.CUDAGraph()
            with torch.cuda.graph(g, pool=pool):
                self._step(span)
            pool = pool or g.pool()
            self.graphs[span] = g
        self.graph_params = self.params

    # ---------------------------------------------------------------- вызов
    @torch.inference_mode()
    def inference_turbo(self, t3_cond, text_tokens, temperature=0.8, top_k=1000, top_p=0.95,
                        repetition_penalty=1.2, max_gen_len=1000):
        t3 = self.t3
        self.params = (temperature, top_k, top_p, repetition_penalty)
        if not self.graphs or self.graph_params != self.params:
            self._capture()
        start = t3.hp.start_speech_token * torch.ones_like(text_tokens[:, :1])
        embeds, _ = t3.prepare_input_embeds(t3_cond=t3_cond, text_tokens=text_tokens, speech_tokens=start,
                                            cfg_weight=0.0)
        out = t3.tfmr(inputs_embeds=embeds, use_cache=True)
        P = embeds.shape[1]
        max_gen = min(max_gen_len, self.max_len - P - CHUNK)
        cache = out.past_key_values
        for i in range(len(self.layers)):
            k, v = _layer_kv(cache, i)
            self.K[i, :, :, :P].copy_(k)
            self.Vc[i, :, :, :P].copy_(v)
        logits = t3.speech_head(out[0][:, -1]).float()
        self.seen.zero_()
        first = self._pick(logits)
        self.token.copy_(first)
        self.out[0] = first[0]
        self.seen.index_fill_(0, first, True)
        self.pos.fill_(P)
        self.gen.fill_(1)
        n = 1
        if int(first) != self.stop:
            while n < max_gen:
                g = self.graphs[next(b for b in self.buckets if P + n + CHUNK <= b)]
                for _ in range(CHUNK):
                    g.replay()
                n += CHUNK
                if bool((self.out[:n] == self.stop).any()):
                    break
        toks = self.out[:min(n, max_gen)].clone()
        stops = (toks == self.stop).nonzero()
        if len(stops):
            toks = toks[:int(stops[0])]
        return toks.view(1, -1)


def _layer_kv(cache, i: int) -> tuple[torch.Tensor, torch.Tensor]:
    """K и V слоя i из кэша transformers (у 4.x и 5.x он устроен по-разному)."""
    if hasattr(cache, "layers"):
        return cache.layers[i].keys, cache.layers[i].values
    if hasattr(cache, "key_cache"):
        return cache.key_cache[i], cache.value_cache[i]
    return cache[i][0], cache[i][1]


def install(model, dtype: torch.dtype = torch.float16) -> FastT3:
    """Подменить model.t3.inference_turbo быстрым циклом; сбой или переполнение
    fp16 — эта реплика идёт родным циклом transformers."""
    fast = FastT3(model.t3, dtype=dtype)
    orig = model.t3.inference_turbo

    def run(*args, **kwargs):
        try:
            toks = fast.inference_turbo(*args, **kwargs)
            if bool(torch.isfinite(fast.logits).all()):
                return toks
            log.warning("fast t3: non-finite logits, falling back")
        except Exception:  # noqa: BLE001 — реплика важнее скорости
            log.exception("fast t3 failed, falling back")
        return orig(*args, **kwargs)

    model.t3.inference_turbo = run
    return fast


if __name__ == "__main__":
    import sys
    import time

    from chatterbox.tts_turbo import ChatterboxTurboTTS, punc_norm

    m = ChatterboxTurboTTS.from_local("/models/turbo", device="cuda")
    m.prepare_conditionals("/app/ref/norman.wav")
    text = "[surprised] Hellmouth jams all in for 5,360! Ace-jack with the open-ended straight draw."
    toks = m.tokenizer(punc_norm(text), return_tensors="pt").input_ids.to("cuda")
    t3 = m.t3
    print("t3 training:", t3.training)
    # Сверка логитов: одна и та же последовательность через transformers и через наш шаг.
    for dtype in (torch.float32, torch.bfloat16, torch.float16):
        fast = FastT3(t3, dtype=dtype)
        with torch.inference_mode():
            start = t3.hp.start_speech_token * torch.ones_like(toks[:, :1])
            embeds, _ = t3.prepare_input_embeds(t3_cond=m.conds.t3, text_tokens=toks, speech_tokens=start, cfg_weight=0.0)
            out = t3.tfmr(inputs_embeds=embeds, use_cache=True)
            P, cache = embeds.shape[1], out.past_key_values
            for i in range(len(fast.layers)):
                k, v = _layer_kv(cache, i)
                fast.K[i, :, :, :P].copy_(k)
                fast.Vc[i, :, :, :P].copy_(v)
            forced = [100, 2000, 37, 4096, 512]
            worst, agree = 0.0, 0
            for j, tok in enumerate(forced):
                ref = t3.speech_head(t3.tfmr(inputs_embeds=t3.speech_emb(torch.tensor([[tok]], device="cuda")),
                                             past_key_values=cache, use_cache=True)[0][:, -1]).float()
                fast.token.fill_(tok)
                fast.pos.fill_(P + j)
                fast._core()
                worst = max(worst, float((ref - fast.logits).abs().max()))
                agree += int(ref.argmax() == fast.logits.argmax())
        print(f"{dtype}: max |Δlogit| {worst:.4f}, argmax agree {agree}/{len(forced)}")
    # Скорость: родной цикл против графа.
    for name in ("orig", "fast"):
        if name == "fast":
            install(m, dtype=torch.float16 if "--bf16" not in sys.argv else torch.bfloat16)
        for _ in range(2):
            torch.cuda.synchronize(); t = time.time()
            with torch.inference_mode():
                st = m.t3.inference_turbo(t3_cond=m.conds.t3, text_tokens=toks)
            torch.cuda.synchronize(); dt = time.time() - t
            print(f"{name}: {st.shape[1]} tokens ({st.shape[1] / 25:.1f}s audio) in {dt:.2f}s, "
                  f"{dt / st.shape[1] * 1000:.1f} ms/token")
    sys.exit(0)
