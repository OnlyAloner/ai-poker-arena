'use strict';

// Звук стола без файлов: всё синтезирует Web Audio — сдача карт, фишки, стук
// «чек» по столу, сброс, олл-ин, сердцебиение на раскруте, ривер, победа, пар
// тильта и тихий лаунж-джаз фоном (генерируется на ходу, не повторяется и не
// ловит Content ID). Голос комментатора идёт через тот же микшер: пока он
// говорит, музыка приседает, а по громкости голоса двигается рот.
//
// В эфире (poker-tv, Chromium с autoplay) всё звучит сразу. В обычном браузере
// звук включается кнопкой «Turn on commentary» (Sound.unlock).
// ?music=0 — без музыки, ?sfx=0 — без эффектов.

const Sound = (() => {
  const qs = new URLSearchParams(location.search);
  const MUSIC = qs.get('music') !== '0';
  const SFX = qs.get('sfx') !== '0';
  const MUSIC_LEVEL = 0.4;   // фон под голосом комментатора — слышно, но не спорит
  const DUCK = 0.5;          // во сколько раз приседает музыка, пока говорят

  let ctx = null;
  let master, sfxBus, musicBus, musicTone, voiceBus, verbSend, noiseBuf;
  let musicWanted = MUSIC;
  let tension = false;
  let voices = 0;

  function init() {
    if (ctx) return ctx;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC({ latencyHint: 'playback' });
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -16;
    comp.knee.value = 8;
    comp.ratio.value = 3;
    comp.attack.value = 0.004;
    comp.release.value = 0.25;
    master = gain(0.9);
    master.connect(comp).connect(ctx.destination);

    const verb = ctx.createConvolver();
    verb.buffer = impulse(1.6, 2.6);
    verbSend = gain(1);
    verbSend.connect(verb).connect(gain(0.22, master));

    sfxBus = gain(SFX ? 0.55 : 0, master);
    sfxBus.connect(gainNode(0.25, verbSend));
    musicTone = ctx.createBiquadFilter();
    musicTone.type = 'lowpass';
    musicTone.frequency.value = 4200;
    musicBus = gain(0);
    musicBus.connect(musicTone).connect(master);
    musicTone.connect(gainNode(0.35, verbSend));
    voiceBus = gain(1, master);

    noiseBuf = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
    const d = noiseBuf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;

    ctx.onstatechange = () => { if (ready()) startMusic(); };
    if (ready()) startMusic();
    return ctx;
  }

  const ready = () => !!ctx && ctx.state === 'running';

  function unlock() {
    init();
    if (ctx && ctx.state !== 'running') ctx.resume().catch(() => {});
  }

  // ------------------------------------------------------------ кирпичи
  function gain(v, dest) {
    const g = ctx.createGain();
    g.gain.value = v;
    if (dest) g.connect(dest);
    return g;
  }
  function gainNode(v, dest) { return gain(v, dest); }

  function impulse(seconds, decay) {
    const len = Math.floor(ctx.sampleRate * seconds);
    const buf = ctx.createBuffer(2, len, ctx.sampleRate);
    for (let c = 0; c < 2; c++) {
      const d = buf.getChannelData(c);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, decay);
    }
    return buf;
  }

  // Огибающая: быстрый вход, экспоненциальный спад.
  function env(param, t, peak, attack, decay) {
    param.setValueAtTime(0.0001, t);
    param.linearRampToValueAtTime(peak, t + attack);
    param.exponentialRampToValueAtTime(0.0001, t + attack + decay);
  }

  function noise(t, { dur = 0.1, type = 'bandpass', f = 3000, q = 1, to = null, peak = 0.3, attack = 0.002, dest = sfxBus } = {}) {
    const src = ctx.createBufferSource();
    src.buffer = noiseBuf;
    src.loop = true;
    const flt = ctx.createBiquadFilter();
    flt.type = type;
    flt.frequency.setValueAtTime(f, t);
    if (to) flt.frequency.exponentialRampToValueAtTime(to, t + dur);
    flt.Q.value = q;
    const g = gain(0);
    env(g.gain, t, peak, attack, Math.max(0.01, dur - attack));
    src.connect(flt).connect(g).connect(dest);
    src.start(t, Math.random() * 1.5);
    src.stop(t + dur + 0.05);
  }

  function tone(t, freq, { dur = 0.2, type = 'sine', to = null, peak = 0.3, attack = 0.003, dest = sfxBus, lp = 0 } = {}) {
    const o = ctx.createOscillator();
    o.type = type;
    o.frequency.setValueAtTime(freq, t);
    if (to) o.frequency.exponentialRampToValueAtTime(to, t + dur);
    const g = gain(0);
    env(g.gain, t, peak, attack, Math.max(0.01, dur - attack));
    let out = o.connect(g);
    if (lp) {
      const flt = ctx.createBiquadFilter();
      flt.type = 'lowpass';
      flt.frequency.value = lp;
      out = out.connect(flt);
    }
    out.connect(dest);
    o.start(t);
    o.stop(t + dur + 0.05);
  }

  const rnd = (a, b) => a + Math.random() * (b - a);
  const midi = (n) => 440 * Math.pow(2, (n - 69) / 12);
  const now = () => ctx.currentTime + 0.01;
  const guard = (fn) => (...a) => { if (ready() && SFX) fn(...a); };

  // ------------------------------------------------------------ эффекты
  const deal = guard((delay = 0) => {
    const t = now() + delay;
    noise(t, { dur: 0.075, f: 2400, to: 5200, q: 0.8, peak: 0.42 });
    noise(t + 0.05, { dur: 0.03, type: 'lowpass', f: 900, peak: 0.25 });
  });

  const flip = guard((delay = 0) => {
    const t = now() + delay;
    noise(t, { dur: 0.02, f: 4800, q: 2.5, peak: 0.3 });
    noise(t + 0.04, { dur: 0.03, f: 3600, q: 2, peak: 0.35 });
  });

  // Фишки: несколько сухих щелчков керамики вразнобой.
  function clacks(t, n, spread, peak = 0.16) {
    let at = t;
    for (let i = 0; i < n; i++) {
      const k = rnd(0.9, 1.12);
      const p = peak * (1 - i / (n + 2));
      for (const f of [2950, 4380, 5750]) tone(at, f * k, { dur: 0.035, peak: p * 0.6, attack: 0.001 });
      noise(at, { dur: 0.025, f: 6200 * k, q: 3, peak: p });
      at += rnd(0.02, spread);
    }
  }
  const chips = guard((amount = 1, delay = 0) => clacks(now() + delay, Math.min(9, 2 + Math.round(amount)), 0.06));

  const slide = guard((delay = 0) => {
    const t = now() + delay;
    noise(t, { dur: 0.38, type: 'lowpass', f: 1600, peak: 0.12, attack: 0.08 });
    clacks(t + 0.12, 5, 0.05, 0.12);
  });

  // «Чек» — два стука костяшками по столу.
  const knock = guard(() => {
    const t = now();
    for (const at of [t, t + 0.13]) {
      tone(at, 150, { dur: 0.09, to: 70, peak: 0.8, lp: 600 });
      noise(at, { dur: 0.05, type: 'lowpass', f: 1100, peak: 0.35 });
    }
  });

  const fold = guard(() => noise(now(), { dur: 0.24, f: 2600, to: 800, q: 0.7, peak: 0.16, attack: 0.05 }));

  const shuffle = guard(() => {
    const t = now();
    for (let i = 0; i < 26; i++) {
      const at = t + 0.5 * Math.pow(i / 26, 0.8);
      noise(at, { dur: 0.012, f: rnd(2800, 4200), q: 1.6, peak: 0.09 });
    }
    noise(t + 0.52, { dur: 0.08, type: 'lowpass', f: 1400, peak: 0.18 });
  });

  // Олл-ин: удар в низ и горсть фишек.
  const allin = guard(() => {
    const t = now();
    tone(t, 74, { dur: 1.3, to: 36, peak: 0.95, lp: 400 });
    noise(t, { dur: 0.5, type: 'lowpass', f: 380, peak: 0.45 });
    noise(t, { dur: 0.35, type: 'highpass', f: 3500, peak: 0.08, attack: 0.001 });
    clacks(t + 0.08, 8, 0.045, 0.14);
  });

  // Нарастание перед ривером.
  const riser = guard((dur = 2) => {
    const t = now();
    noise(t, { dur, f: 300, to: 3800, q: 1.4, peak: 0.16, attack: dur * 0.9 });
    tone(t, 55, { dur, to: 110, peak: 0.12, attack: dur * 0.8, type: 'triangle', lp: 500 });
  });

  // Ривер открылся: удар и хвост.
  const hit = guard(() => {
    const t = now();
    tone(t, 96, { dur: 0.9, to: 42, peak: 0.9, lp: 500 });
    noise(t, { dur: 0.6, type: 'highpass', f: 2500, peak: 0.12, attack: 0.001 });
    noise(t, { dur: 0.25, type: 'lowpass', f: 500, peak: 0.4 });
  });

  // Победа: фишки к победителю и колокольчики.
  const win = guard((big = false) => {
    const t = now();
    clacks(t, big ? 9 : 5, 0.05, 0.13);
    noise(t, { dur: 0.5, type: 'lowpass', f: 1500, peak: 0.1, attack: 0.1 });
    const notes = big ? [72, 76, 79, 84, 88] : [76, 79, 84];
    notes.forEach((n, i) => {
      tone(t + 0.12 + i * 0.075, midi(n), { dur: 0.9, type: 'triangle', peak: 0.06 });
      tone(t + 0.12 + i * 0.075, midi(n + 12), { dur: 0.5, peak: 0.02 });
    });
  });

  // Пар из ушей: персонаж заводится.
  const hiss = guard(() => noise(now(), { dur: 0.7, type: 'highpass', f: 3200, peak: 0.13, attack: 0.18 }));

  // Штамп поверх места (олл-ин, вылет).
  const stamp = guard(() => {
    const t = now();
    tone(t, 180, { dur: 0.16, to: 60, peak: 0.6, lp: 800 });
    noise(t, { dur: 0.08, type: 'lowpass', f: 1800, peak: 0.3 });
  });

  // ------------------------------------------------------------ сердцебиение
  let heartTimer = 0;
  let heartBpm = 72;
  let heartNext = 0;
  function heart(bpm) {
    if (!ready() || !SFX) return;
    heartBpm = bpm;
    if (heartTimer) return;
    heartNext = ctx.currentTime + 0.05;
    heartTimer = setInterval(() => {
      while (heartNext < ctx.currentTime + 0.25) {
        const t = heartNext;
        tone(t, 62, { dur: 0.14, to: 44, peak: 0.95, lp: 160 });
        tone(t + 0.2, 54, { dur: 0.12, to: 40, peak: 0.6, lp: 150 });
        heartNext += 60 / heartBpm;
      }
    }, 50);
  }
  function heartStop() {
    clearInterval(heartTimer);
    heartTimer = 0;
  }

  // ------------------------------------------------------------ музыка
  // Лаунж-джаз: рояль Rhodes (FM), контрабас, щётки и райд. Две гармонии по
  // восемь тактов по очереди, аккорды в тесном расположении без баса.
  const PROGS = [
    [[38, [53, 57, 60, 64]], [31, [53, 59, 64, 69]], [36, [52, 55, 59, 62]], [33, [55, 61, 65, 70]],
     [38, [53, 57, 60, 64]], [31, [53, 59, 64, 69]], [40, [55, 59, 62, 66]], [33, [55, 58, 61, 64]]],
    [[41, [52, 57, 60, 64]], [40, [55, 59, 62, 64]], [38, [53, 57, 60, 64]], [31, [53, 59, 64, 69]],
     [36, [52, 55, 59, 62]], [45, [55, 60, 64, 67]], [38, [53, 57, 60, 65]], [31, [53, 59, 62, 65]]],
  ];
  const BPM = 74;
  const BEAT = 60 / BPM;
  const SWING = 0.64;          // доля первой восьмой в паре
  let musicTimer = 0;
  let bar = 0;
  let barAt = 0;
  let prog = 0;
  let epBus = null;

  function beatTime(b) {
    const whole = Math.floor(b);
    const frac = b - whole;
    const f = frac === 0.5 ? SWING : frac;
    return barAt + (whole + f) * BEAT;
  }

  function ep(t, n, vel, dur = 2.4) {
    const f = midi(n);
    const car = ctx.createOscillator();
    const mod = ctx.createOscillator();
    const modGain = ctx.createGain();
    car.frequency.value = f;
    mod.frequency.value = f;
    modGain.gain.setValueAtTime(f * 1.6 * vel, t);
    modGain.gain.exponentialRampToValueAtTime(f * 0.12, t + 0.5);
    mod.connect(modGain).connect(car.frequency);
    const g = gain(0);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.09 * vel, t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.03 * vel, t + 0.35);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    car.connect(g).connect(epBus);
    car.start(t);
    mod.start(t);
    car.stop(t + dur + 0.05);
    mod.stop(t + dur + 0.05);
  }

  function bass(t, n, dur) {
    const f = midi(n);
    const o = ctx.createOscillator();
    const o2 = ctx.createOscillator();
    o.type = 'sine';
    o2.type = 'triangle';
    o.frequency.value = f;
    o2.frequency.value = f;
    const flt = ctx.createBiquadFilter();
    flt.type = 'lowpass';
    flt.frequency.value = 520;
    const g = gain(0);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.5, t + 0.012);
    g.gain.exponentialRampToValueAtTime(0.18, t + 0.25);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    const g2 = gain(0.25);
    o.connect(g);
    o2.connect(g2).connect(g);
    g.connect(flt).connect(musicBus);
    o.start(t);
    o2.start(t);
    o.stop(t + dur + 0.05);
    o2.stop(t + dur + 0.05);
  }

  function drums(t0) {
    for (const b of [0, 1, 1.5, 2, 3, 3.5]) {
      const accent = b === 1 || b === 3;
      noise(beatTime(b), { dur: 0.07, type: 'highpass', f: 7000, peak: accent ? 0.035 : 0.022, dest: musicBus });
    }
    for (const b of [1, 3]) noise(beatTime(b), { dur: 0.22, f: 3800, q: 0.6, peak: 0.045, attack: 0.03, dest: musicBus });
    tone(t0, 62, { dur: 0.28, to: 42, peak: 0.28, lp: 180, dest: musicBus });
    if (Math.random() < 0.45) tone(beatTime(2.5), 60, { dur: 0.25, to: 42, peak: 0.18, lp: 180, dest: musicBus });
  }

  const COMP = [[[0, 0.85], [1.5, 0.6]], [[0, 0.8], [2.5, 0.55]], [[0.5, 0.75], [2, 0.6]], [[0, 0.9], [1.5, 0.5], [3, 0.45]]];

  function scheduleBar() {
    const chords = PROGS[prog];
    const [root, voicing] = chords[bar % chords.length];
    const [nextRoot] = chords[(bar + 1) % chords.length];
    const t0 = barAt;
    drums(t0);
    // Бас: корень, квинта или октава, изредка — подход к следующему корню.
    bass(t0, root, BEAT * 1.8);
    bass(beatTime(2), Math.random() < 0.5 ? root + 7 : root + 12, BEAT * 1.4);
    if (Math.random() < 0.5) bass(beatTime(3.5), nextRoot + (Math.random() < 0.5 ? 1 : -1), BEAT * 0.5);
    // Rhodes: аккорд с лёгким «перебором» и разной силой нажатия.
    for (const [b, vel] of COMP[Math.floor(Math.random() * COMP.length)]) {
      voicing.forEach((n, i) => ep(beatTime(b) + i * rnd(0.004, 0.014), n, vel * rnd(0.85, 1.05), BEAT * 2.2));
    }
    // Иногда — короткая фраза сверху по звукам аккорда.
    if (Math.random() < 0.4) {
      const pool = voicing.map((n) => n + 12).concat(voicing.map((n) => n + 24)).filter((n) => n >= 70 && n <= 86);
      let b = [0.5, 1.5, 2.5][Math.floor(Math.random() * 3)];
      const count = 2 + Math.floor(Math.random() * 3);
      for (let i = 0; i < count && b < 4; i++) {
        ep(beatTime(b), pool[Math.floor(Math.random() * pool.length)], rnd(0.4, 0.6), BEAT * 1.2);
        b += Math.random() < 0.6 ? 0.5 : 1;
      }
    }
    // Шорох пластинки.
    for (let i = 0; i < 6; i++) noise(t0 + rnd(0, BEAT * 4), { dur: 0.006, type: 'highpass', f: 2500, peak: rnd(0.01, 0.03), dest: musicBus });
    bar++;
    if (bar % 8 === 0) prog = (prog + 1) % PROGS.length;
    barAt += BEAT * 4;
  }

  function startMusic() {
    if (!ready() || !musicWanted || musicTimer) return;
    epBus = gain(1);
    const pan = ctx.createStereoPanner();
    const lfo = ctx.createOscillator();
    const lfoGain = gain(0.35);
    lfo.frequency.value = 0.18;
    lfo.connect(lfoGain).connect(pan.pan);
    lfo.start();
    const trem = ctx.createOscillator();
    const tremGain = gain(0.12);
    trem.frequency.value = 4.6;
    trem.connect(tremGain).connect(epBus.gain);
    trem.start();
    epBus.connect(pan).connect(musicBus);
    barAt = ctx.currentTime + 0.3;
    bar = 0;
    musicTimer = setInterval(() => {
      while (barAt < ctx.currentTime + 0.6) scheduleBar();
    }, 120);
    level(1.5);
  }

  // Уровень музыки: тишина на раскруте олл-ина, присед под голос.
  function level(ramp = 0.4) {
    if (!ready()) return;
    const v = !musicWanted || tension ? 0 : MUSIC_LEVEL * (voices > 0 ? DUCK : 1);
    musicBus.gain.cancelScheduledValues(ctx.currentTime);
    musicBus.gain.setTargetAtTime(v, ctx.currentTime, ramp / 3);
  }

  function setTension(on) {
    if (tension === on) return;
    tension = on;
    level(on ? 1.2 : 2.5);
    if (!on) heartStop();
  }

  // ------------------------------------------------------------ голос
  // Реплика комментатора — через микшер: присед музыки и громкость для губ.
  // Если звук ещё не разрешён, элемент играет сам по себе, как раньше.
  // Элементы tv.js переиспользует по кругу: цепочку в микшер строим элементу один
  // раз (второй createMediaElementSource на нём бросает), реплики сменяют друг друга.
  const chains = new WeakMap();
  // Перебили: голос реплики гаснет за ms, саму её tv.js ставит на паузу следом.
  function fade(audio, ms) {
    const ch = chains.get(audio);
    if (ch && ctx) ch.gain.gain.setTargetAtTime(0, ctx.currentTime, ms / 3000);
  }

  function chain(audio) {
    let ch = chains.get(audio);
    if (ch) return ch;
    const src = ctx.createMediaElementSource(audio);
    const an = ctx.createAnalyser();
    an.fftSize = 512;
    const gain = ctx.createGain();  // своя ручка у элемента: перебитую реплику гасим (fade)
    src.connect(an);
    src.connect(gain);
    gain.connect(voiceBus);
    ch = { an, gain, buf: new Uint8Array(an.fftSize), end: null };
    const end = () => ch.end && ch.end();
    audio.addEventListener('ended', end);
    audio.addEventListener('error', end);
    audio.addEventListener('pause', end);
    chains.set(audio, ch);
    return ch;
  }

  function voice(audio) {
    if (!ready() || !audio) return null;
    try {
      const ch = chain(audio);
      if (ch.end) ch.end();  // прошлая реплика этого элемента уже не звучит
      ch.gain.gain.cancelScheduledValues(ctx.currentTime);
      ch.gain.gain.setValueAtTime(1, ctx.currentTime);
      voices++;
      level(0.3);
      let done = false;
      ch.end = () => {
        if (done) return;
        done = true;
        ch.end = null;
        voices = Math.max(0, voices - 1);
        level(1.2);
      };
      const { an, buf } = ch;
      return () => {
        if (done) return 0;
        an.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        return Math.min(1, Math.sqrt(sum / buf.length) * 5.5);
      };
    } catch (e) {
      return null;
    }
  }

  // Сам себя будим: в эфире autoplay разрешён — звук идёт сразу.
  init();
  addEventListener('pointerdown', unlock, { once: true });
  addEventListener('keydown', unlock, { once: true });

  return {
    unlock, ready, voice, fade, setTension,
    deal, flip, chips, slide, knock, fold, shuffle, allin, riser, hit, win, hiss, stamp, heart, heartStop,
    music: (on) => { musicWanted = on; if (on) startMusic(); level(1); },
  };
})();
