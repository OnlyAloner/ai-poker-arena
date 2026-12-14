'use strict';

// Живой стол поверх tv.js. tv.js рисует кадр по снимку как есть, а здесь —
// всё, что между снимками: лица персонажей (tv-faces.js) и их реакции, сдача
// карт из колоды, фишки в банк и к победителю, штамп олл-ина, драма раскрута
// (затемнение, шансы по улицам, сердцебиение, медленный ривер) и тильт из
// поля mood снимка (его присылает раннер, arena/mood.py). Звук — tv-sound.js.
//
// Пользуется общими именами tv.js: stage, $, el, chips, who, state, seatNodes,
// stackNodes, drawStack, BETS, playing, boothNodes. Вызов — FX.render(t) в
// конце render() и FX.onSpeech(line, audio) в playNext(). ?fx=0 — выключить.

const FX = (() => {
  const OFF = new URLSearchParams(location.search).get('fx') === '0';
  if (OFF) return { render() {}, onSpeech() {} };
  const S = typeof Sound !== 'undefined' ? Sound : null;
  const sfx = (name, ...a) => { if (S && S[name]) S[name](...a); };

  document.body.classList.add('fx');
  const layer = el('div', { id: 'fx' });
  const dim = el('div', { id: 'fx-dim' });
  const eqBox = el('div', { id: 'fx-eq' });
  const pile = el('div', { id: 'fx-pile' });
  stage.append(dim, pile, eqBox, layer);

  const DECK = { x: 640, y: 176 };        // откуда летят карты: верхний край сукна
  const ACTS = ['preflop', 'flop', 'turn', 'river'];
  const nowMs = () => performance.now();
  const rnd = (a, b) => a + Math.random() * (b - a);

  // Центр узла в координатах кадра 1280×720 (кадр масштабирован под окно).
  function pos(node) {
    const s = stage.getBoundingClientRect();
    const r = node.getBoundingClientRect();
    const k = s.width / 1280 || 1;
    return { x: (r.left + r.width / 2 - s.left) / k, y: (r.top + r.height / 2 - s.top) / k, w: r.width / k, h: r.height / k };
  }
  const betPos = (i) => ({ x: BETS[i % BETS.length][0], y: BETS[i % BETS.length][1] });
  const potPos = () => pos($('pot'));
  const seatPos = (i) => (seatNodes[i] ? pos(seatNodes[i].root) : { x: 640, y: 320 });
  // Фишки игрока — его горка на сукне (tv.js), а пустая горка — число на плашке.
  const stackPos = (i) => (stackNodes[i] && +stackNodes[i].dataset.n ? pos(stackNodes[i])
    : seatNodes[i] ? pos(seatNodes[i].stack) : { x: 640, y: 320 });

  // ------------------------------------------------------------ лица за столом
  const faces = [];   // по месту: { key, node, wrap, tag }
  function seatFace(i, key) {
    const n = seatNodes[i];
    if (!n) return null;
    let f = faces[i];
    if (f && f.key === key) return f;
    if (f) f.wrap.remove();
    const node = Faces.create(key, 68);
    const tag = el('div', { class: 'fx-tilt' });
    const wrap = el('div', { class: 'fx-face' }, node, tag);
    n.faceSlot.append(wrap);
    f = faces[i] = { key, node, wrap, tag, tilt: 0 };
    return f;
  }

  // Будка комментаторов (tv.js): морж Norman и снежный барс Kara вместо эмодзи.
  const casterFaces = new Map();
  for (const [key, box] of Object.entries(boothNodes)) {
    const node = Faces.create(key, 96);
    box.insertBefore(node, box.querySelector('.ring'));
    casterFaces.set(key, node);
  }

  // ------------------------------------------------------------ эмоции
  // Реакция держится заданное время, потом лицо возвращается к базовому
  // выражению по положению за столом.
  const react = [];        // по месту: { emo, until }
  const foldedAt = [];
  function feel(i, emo, ms) { react[i] = { emo, until: nowMs() + ms }; }

  function tiltOf(t, s) {
    const m = t.mood && s ? t.mood[s.avatar] : null;
    const v = m && typeof m.tilt === 'number' ? m.tilt : 0;
    return v >= 0.8 ? 3 : v >= 0.6 ? 2 : v >= 0.35 ? 1 : 0;
  }

  function baseEmotion(t, i, s) {
    if (!s.inHand && s.stack === 0) return 'busted';
    if (drama.on && drama.seats.has(i) && typeof s.equity === 'number') {
      const e = s.equity;
      return e >= 0.8 ? 'smug' : e >= 0.5 ? 'think' : e >= 0.2 ? 'nervous' : 'sad';
    }
    if (t.actor === i) return 'think';
    if (s.folded || !s.inHand) {
      if (foldedAt[i] && nowMs() - foldedAt[i] > 40000 && tiltOf(t, s) === 0) return 'sleepy';
      return 'bored';
    }
    const tl = tiltOf(t, s);
    if (tl >= 3) return 'furious';
    if (tl >= 2) return 'angry';
    return 'neutral';
  }

  function updateFaces(t) {
    const actorPos = t.actor >= 0 && seatNodes[t.actor] ? seatPos(t.actor) : null;
    const boardPos = { x: 640, y: 300 };
    for (let i = 0; i < t.seats.length; i++) {
      const s = t.seats[i];
      if (!s) continue;
      const f = seatFace(i, s.avatar);
      if (!f) continue;
      const r = react[i];
      const emo = r && r.until > nowMs() ? r.emo : baseEmotion(t, i, s);
      Faces.emote(f.node, emo);
      const tl = tiltOf(t, s);
      Faces.tilt(f.node, tl);
      if (tl > f.tilt && tl >= 2) {
        sfx('hiss');
        f.tag.classList.remove('pop');
        void f.tag.offsetWidth;
        f.tag.classList.add('pop');
      }
      f.tilt = tl;
      f.tag.textContent = RU ? Ru.tilt(s.avatar, tl) : ['', 'annoyed', 'tilted', 'ON TILT'][tl];
      f.tag.className = `fx-tilt lvl${tl}${f.tag.classList.contains('pop') ? ' pop' : ''}`;
      // Все смотрят на того, кто думает; сам думающий — в потолок.
      const me = seatPos(i);
      const target = actorPos && t.actor !== i ? actorPos : drama.on ? boardPos : glance[i] || boardPos;
      const dx = target.x - me.x;
      const dy = target.y - me.y;
      const len = Math.hypot(dx, dy) || 1;
      Faces.look(f.node, (dx / len) * 0.9, (dy / len) * 0.7);
    }
  }

  // Когда никто не думает, взгляд иногда блуждает.
  const glance = [];
  setInterval(() => {
    const i = Math.floor(Math.random() * 6);
    glance[i] = Math.random() < 0.5 ? null : { x: rnd(150, 1130), y: rnd(90, 560) };
  }, 1700);

  // ------------------------------------------------------------ полёт карт
  const hidden = new Set();   // карты, которые ещё летят: s<место>:<n> или b<n>
  function cardAt(key) {
    if (key[0] === 'b') return $('board').children[+key.slice(1)] || null;
    const [i, n] = key.slice(1).split(':').map(Number);
    return seatNodes[i] ? seatNodes[i].cards.children[n] || null : null;
  }
  function applyHidden() {
    for (const key of hidden) {
      const c = cardAt(key);
      if (c) c.classList.add('fx-hide');
    }
  }
  function show(key, cls = 'fx-flip', ms = 320) {
    hidden.delete(key);
    const c = cardAt(key);
    if (!c) return;
    c.classList.remove('fx-hide');
    c.classList.add(cls);
    setTimeout(() => c.classList.remove(cls), ms);
  }

  // Рубашкой вверх из колоды в точку to (размер — как у карты на месте).
  function flyCard(to, { delay = 0, dur = 300, rot = 0 } = {}) {
    const c = el('div', { class: 'fx-card' });
    c.style.width = `${to.w}px`;
    c.style.height = `${to.h}px`;
    c.style.left = `${DECK.x}px`;
    c.style.top = `${DECK.y}px`;
    layer.append(c);
    const dx = to.x - DECK.x;
    const dy = to.y - DECK.y;
    const a = c.animate([
      { transform: `translate(-50%, -50%) rotate(${rot - 40}deg) scale(.6)`, opacity: 0 },
      { transform: `translate(calc(-50% + ${dx * 0.15}px), calc(-50% + ${dy * 0.15}px)) rotate(${rot - 30}deg) scale(.75)`, opacity: 1, offset: 0.15 },
      { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) rotate(${rot}deg) scale(1)`, opacity: 1 },
    ], { duration: dur, delay, easing: 'cubic-bezier(.25,.75,.35,1)', fill: 'both' });
    return { node: c, done: a.finished.catch(() => {}) };
  }
  // Рубашка складывается ребром — под ней открывается настоящая карта.
  function flipAway(c, ms = 110) {
    const t = getComputedStyle(c).transform;
    c.animate([{ transform: t }, { transform: `${t} scaleX(0)` }], { duration: ms, fill: 'forwards' }).finished
      .catch(() => {}).then(() => c.remove());
  }

  function dealHand(t) {
    const n = t.seats.length;
    const order = [];
    for (let r = 0; r < 2; r++) {
      for (let k = 1; k <= n; k++) {
        const i = (t.button + k) % n;
        const s = t.seats[i];
        if (s && s.inHand && s.cards.length > r) order.push([i, r]);
      }
    }
    if (!order.length) return;
    sfx('shuffle');
    for (const [i, r] of order) hidden.add(`s${i}:${r}`);
    applyHidden();
    order.forEach(([i, r], j) => {
      const key = `s${i}:${r}`;
      const target = cardAt(key);
      if (!target) { hidden.delete(key); return; }
      const delay = 550 + j * 105;
      sfx('deal', delay / 1000);
      const f = flyCard(pos(target), { delay, dur: 290, rot: rnd(-8, 8) });
      f.done.then(() => { flipAway(f.node, 90); setTimeout(() => show(key), 80); });
    });
  }

  function dealBoard(t, from) {
    const board = $('board');
    const idx = [];
    for (let k = from; k < t.board.length; k++) idx.push(k);
    if (!idx.length) return;
    for (const k of idx) hidden.add(`b${k}`);
    applyHidden();
    const slow = drama.on;
    idx.forEach((k, j) => {
      const key = `b${k}`;
      const target = board.children[k];
      if (!target) { hidden.delete(key); return; }
      const river = slow && k === 4;
      const delay = j * 150;
      sfx('deal', delay / 1000);
      const f = flyCard(pos(target), { delay, dur: river ? 420 : 320, rot: rnd(-3, 3) });
      f.done.then(() => {
        if (river) return squeeze(f.node, key);
        const wait = slow ? 650 : 160 + (idx.length - j) * 60;
        setTimeout(() => { sfx('flip'); flipAway(f.node); setTimeout(() => show(key), 100); }, wait);
      });
    });
  }

  // Ривер на олл-ине открывают медленно, «выжимая» карту из-под рубашки.
  function squeeze(back, key) {
    const c = cardAt(key);
    if (c) {
      c.classList.remove('fx-hide');
      c.classList.add('fx-peel');
    }
    hidden.delete(key);
    back.animate([{ transform: getComputedStyle(back).transform, opacity: 1 },
      { transform: `${getComputedStyle(back).transform} translateY(84px)`, opacity: 0 }],
    { duration: 1700, easing: 'cubic-bezier(.6,0,.3,1)', fill: 'forwards' }).finished.catch(() => {}).then(() => back.remove());
    setTimeout(() => {
      sfx('heartStop');
      sfx('hit');
      const cur = cardAt(key);
      if (cur) {
        cur.classList.remove('fx-peel');
        cur.classList.add('fx-flash');
        setTimeout(() => cur.classList.remove('fx-flash'), 700);
      }
    }, 1650);
  }

  // ------------------------------------------------------------ фишки
  const CHIP_COLORS = [['#7048e8', 50], ['#212529', 10], ['#2f9e44', 4], ['#e03131', 1], ['#1c7ed6', 0]];
  function chipColor(amount, bb) {
    const x = amount / (bb || 100);
    const tier = CHIP_COLORS.findIndex(([, v]) => x >= v);
    const pick = CHIP_COLORS[Math.min(CHIP_COLORS.length - 1, tier + (Math.random() < 0.35 ? 1 : 0))];
    return pick[0];
  }
  function chipCount(amount, bb) {
    return Math.max(2, Math.min(6, Math.round(2 + Math.log2(1 + amount / (bb || 100)))));
  }
  function chipNode(color) {
    const c = el('div', { class: 'fx-chip' });
    c.style.setProperty('--c', color);
    return c;
  }
  // Горсть фишек по дуге из from в to.
  function flyChips(from, to, amount, bb, { delay = 0, dur = 430, lift = 36, spread = 10, count } = {}) {
    const n = count || chipCount(amount, bb);
    for (let k = 0; k < n; k++) {
      const c = chipNode(chipColor(amount, bb));
      const sx = from.x + rnd(-spread, spread);
      const sy = from.y + rnd(-spread / 2, spread / 2);
      const ex = to.x + rnd(-8, 8);
      const ey = to.y + rnd(-5, 5);
      c.style.left = `${sx}px`;
      c.style.top = `${sy}px`;
      layer.append(c);
      const mx = (ex - sx) / 2;
      const my = (ey - sy) / 2 - lift;
      c.animate([
        { transform: 'translate(-50%, -50%) scale(.9)', opacity: 0 },
        { transform: `translate(calc(-50% + ${mx}px), calc(-50% + ${my}px)) scale(1.08)`, opacity: 1, offset: 0.5 },
        { transform: `translate(calc(-50% + ${ex - sx}px), calc(-50% + ${ey - sy}px)) scale(1)`, opacity: 1, offset: 0.92 },
        { transform: `translate(calc(-50% + ${ex - sx}px), calc(-50% + ${ey - sy}px)) scale(1)`, opacity: 0 },
      ], { duration: dur, delay: delay + k * 34, easing: 'ease-in-out', fill: 'both' }).finished
        .catch(() => {}).then(() => c.remove());
    }
  }

  // Горка фишек у банка растёт вместе с банком.
  let pileCount = -1;
  function drawPile(t) {
    const n = t.pot > 0 ? Math.min(28, Math.round(3 + 3.2 * Math.log2(1 + t.pot / (t.bb || 100)))) : 0;
    const p = $('pot');
    if (n > 0 && p.textContent) {
      const r = pos(p);
      pile.style.left = `${r.x - r.w / 2 - 8}px`;
      pile.style.top = `${r.y + 12}px`;
    }
    if (n === pileCount) return;
    const grew = n > pileCount;
    pileCount = n;
    const cols = [];
    const per = 7;
    for (let k = 0; k < n; k++) {
      const col = Math.floor(k / per);
      if (!cols[col]) cols[col] = el('div', { class: 'fx-col' });
      const c = chipNode(chipColor(t.pot / ((k % per) + 1), t.bb));
      c.style.bottom = `${(k % per) * 3.2}px`;
      cols[col].append(c);
    }
    pile.replaceChildren(...cols);
    if (grew && n > 0) {
      pile.classList.remove('bump');
      void pile.offsetWidth;
      pile.classList.add('bump');
    }
  }

  // Стек досчитывается до нового значения — число на плашке и горка фишек;
  // delay — пока не долетели фишки из банка.
  const tweens = new Map();
  function countUp(i, from, to, ms = 1100, delay = 0) {
    tweens.set(i, { from, to, start: nowMs() + delay, ms });
  }
  function applyTweens() {
    for (const [i, tw] of tweens) {
      const n = seatNodes[i];
      const k = Math.max(0, Math.min(1, (nowMs() - tw.start) / tw.ms));
      const v = tw.from + (tw.to - tw.from) * (1 - Math.pow(1 - k, 3));
      if (n) n.stack.textContent = chips(v);
      drawStack(i, v);
      if (k >= 1) tweens.delete(i);
    }
  }

  // ------------------------------------------------------------ штампы и тычки
  function stampAt(i, text, cls) {
    const p = seatPos(i);
    const s = el('div', { class: `fx-stamp ${cls}`, text });
    s.style.left = `${p.x}px`;
    s.style.top = `${p.y - 6}px`;
    layer.append(s);
    setTimeout(() => s.remove(), 2600);
  }
  function nudge(i, cls, ms = 600) {
    const n = seatNodes[i];
    if (!n) return;
    n.root.classList.remove(cls);
    void n.root.offsetWidth;
    n.root.classList.add(cls);
    setTimeout(() => n.root.classList.remove(cls), ms);
  }

  // ------------------------------------------------------------ олл-ин
  const drama = { on: false, seats: new Set(), hand: 0, hist: new Map(), riser: 0, exit: 0 };

  function isRunout(t) {
    if (!ACTS.includes(t.street) || t.actor >= 0) return false;
    const live = t.seats.filter((s) => s && s.inHand && !s.folded);
    return live.length >= 2 && live.filter((s) => !s.allIn).length <= 1 && live.some((s) => s.allIn);
  }

  function dramaEnter(t) {
    drama.on = true;
    drama.hand = t.hand;
    drama.seats = new Set();
    drama.hist = new Map();
    clearTimeout(drama.exit);
    t.seats.forEach((s, i) => { if (s && s.inHand && !s.folded) drama.seats.add(i); });
    stage.classList.add('fx-allin');
    seatNodes.forEach((n, i) => {
      if (!n) return;
      n.root.classList.toggle('fx-in', drama.seats.has(i));
      n.root.classList.toggle('fx-out', !drama.seats.has(i));
    });
    if (S) S.setTension(true);
    sfx('heart', 74);
    eqBox.replaceChildren(el('div', { class: 'fx-eqhead', text: RU ? 'ОЛЛ-ИН · ОТКРЫВАЕМ БОРД' : 'ALL IN · RUNNING IT OUT' }));
    for (const i of drama.seats) {
      const s = t.seats[i];
      const p = who(s.avatar);
      const bar = el('i');
      const ghost = el('b');
      const row = el('div', { class: 'fx-eqrow', 'data-seat': i },
        el('div', { class: 'fx-eqname', style: { color: p.color }, text: p.short || s.name }),
        el('div', { class: 'fx-eqbar' }, ghost, bar),
        el('div', { class: 'fx-eqpct', text: '' }));
      bar.style.background = p.color;
      eqBox.append(row);
    }
    eqBox.classList.add('on');
    dramaUpdate(t);
  }

  function dramaUpdate(t) {
    for (const row of eqBox.querySelectorAll('.fx-eqrow')) {
      const i = +row.dataset.seat;
      const s = t.seats[i];
      if (!s) continue;
      const e = t.results.length ? (t.results.some((r) => r.winners.includes(i)) ? 1 : 0)
        : typeof s.equity === 'number' ? s.equity : null;
      if (e == null) continue;
      const bar = row.querySelector('i');
      const ghost = row.querySelector('b');
      const pct = row.querySelector('.fx-eqpct');
      const before = drama.hist.get(i);
      if (before != null && Math.abs(before - e) > 0.001) {
        ghost.style.width = `${Math.round(before * 100)}%`;
        row.classList.toggle('up', e > before + 0.12);
        row.classList.toggle('down', e < before - 0.12);
      }
      drama.hist.set(i, e);
      bar.style.width = `${Math.round(e * 100)}%`;
      pct.textContent = `${Math.round(e * 100)}%`;
    }
  }

  function dramaExit(delay = 0) {
    clearTimeout(drama.exit);
    clearTimeout(drama.riser);
    drama.exit = setTimeout(() => {
      drama.on = false;
      stage.classList.remove('fx-allin');
      eqBox.classList.remove('on');
      seatNodes.forEach((n) => n && n.root.classList.remove('fx-in', 'fx-out'));
      sfx('heartStop');
      if (S) S.setTension(false);
    }, delay);
  }

  // ------------------------------------------------------------ разбор снимка
  let prev = null;
  const lastEq = [];   // шансы места на прошлой улице (для «камбэков»)

  function actionKind(text) {
    const a = (text || '').toLowerCase();
    if (a.startsWith('all-in')) return 'allin';
    if (a.startsWith('fold')) return 'fold';
    if (a.startsWith('check')) return 'check';
    if (a.startsWith('call')) return 'call';
    if (a.startsWith('raise') || a.startsWith('bet')) return 'raise';
    return '';
  }

  function render(t) {
    if (!t || !t.seats) return;
    const p = prev;
    const newHand = p && t.hand !== p.hand;
    const bb = t.bb || 100;

    // Фишки сначала досчитываем от старого значения (tv.js уже вписал новое).
    applyHidden();
    applyTweens();

    if (p) {
      if (newHand && t.street === 'preflop') {
        hidden.clear();
        dealHand(t);
        lastEq.length = 0;
        react.length = 0;
        foldedAt.length = 0;
        if (drama.on) dramaExit(0);
      }

      // Ставки: из стопки на сукно.
      if (!newHand) {
        t.seats.forEach((s, i) => {
          const q = p.seats[i];
          if (!s || !q || s.avatar !== q.avatar) return;
          if (s.bet > q.bet && t.street === p.street) {
            flyChips(stackPos(i), betPos(i), s.bet - q.bet, bb, { spread: 6 });
            sfx('chips', Math.log2(1 + (s.bet - q.bet) / bb), 0.3);
          }
          if (s.lastAction !== q.lastAction && s.lastAction) onAction(t, i, s, actionKind(s.lastAction));
        });
      } else {
        t.seats.forEach((s, i) => {
          if (s && s.bet > 0) {
            flyChips(stackPos(i), betPos(i), s.bet, bb, { delay: 250, count: 2, spread: 4 });
          }
        });
      }

      // Улица кончилась: ставки съезжают в банк.
      if (!newHand && t.street !== p.street && p.seats.some((q) => q && q.bet > 0)) {
        const to = potPos();
        p.seats.forEach((q, i) => {
          if (q && q.bet > 0) flyChips(betPos(i), to, q.bet, bb, { dur: 480, lift: 14, count: Math.min(5, chipCount(q.bet, bb)) });
        });
        sfx('slide');
      }

      // Карты на столе.
      if (!newHand && t.board.length > p.board.length) {
        if (drama.on && t.board.length === 4) {
          // Перед ривером на олл-ине сервер держит паузу — нагнетаем.
          sfx('heart', 96);
          clearTimeout(drama.riser);
          drama.riser = setTimeout(() => sfx('riser', 2.6), 2200);
        } else if (drama.on) {
          sfx('heart', 84);
        }
        dealBoard(t, p.board.length);
      }
    }

    // Олл-ин: раскрут борда.
    if (isRunout(t) && (!drama.on || drama.hand !== t.hand)) dramaEnter(t);
    else if (drama.on) dramaUpdate(t);
    if (drama.on && (t.hand !== drama.hand || t.street === 'waiting')) dramaExit(0);

    // Итог раздачи: банк к победителям, лица, досчёт стека.
    if (p && t.results.length && !p.results.length) onResults(t, p);

    // Кто сбросил — когда: сонное лицо через время.
    t.seats.forEach((s, i) => {
      if (!s) return;
      if ((s.folded || !s.inHand) && !foldedAt[i]) foldedAt[i] = nowMs();
      if (!s.folded && s.inHand) foldedAt[i] = 0;
      if (typeof s.equity === 'number' && !t.results.length) lastEq[i] = s.equity;
    });

    drawPile(t);
    updateFaces(t);
    prev = {
      hand: t.hand, street: t.street, board: t.board.slice(), results: t.results.slice(),
      seats: t.seats.map((s) => s && { avatar: s.avatar, bet: s.bet, stack: s.stack, lastAction: s.lastAction, equity: s.equity }),
    };
  }

  function onAction(t, i, s, kind) {
    const e = typeof s.equity === 'number' ? s.equity : 0.5;
    if (kind === 'fold') {
      sfx('fold');
      nudge(i, 'fx-toss', 500);
      feel(i, e >= 0.5 ? 'sad' : 'bored', 1800);
    } else if (kind === 'check') {
      sfx('knock');
      nudge(i, 'fx-knock', 420);
    } else if (kind === 'call') {
      feel(i, e >= 0.55 ? 'smug' : 'think', 1800);
    } else if (kind === 'raise') {
      nudge(i, 'fx-raise', 700);
      feel(i, e >= 0.5 ? 'smug' : 'nervous', 2600);
    } else if (kind === 'allin') {
      sfx('allin');
      stampAt(i, RU ? 'ОЛЛ-ИН' : 'ALL IN', 'allin');
      nudge(i, 'fx-raise', 900);
      feel(i, e >= 0.5 ? 'smug' : 'nervous', 3200);
      // Остальные в раздаче — в шоке.
      t.seats.forEach((o, j) => {
        if (o && j !== i && o.inHand && !o.folded) feel(j, 'shock', 1300);
      });
    }
  }

  function onResults(t, p) {
    const bb = t.bb || 100;
    const from = potPos();
    const winners = new Set(t.results.flatMap((r) => r.winners));
    let delay = 350;
    let big = false;
    for (const r of t.results) {
      const share = r.amount / Math.max(1, r.winners.length);
      if (r.amount >= bb * 25) big = true;
      for (const w of r.winners) {
        flyChips(from, stackPos(w), share, bb, { delay, dur: 650, lift: 46, count: Math.min(7, chipCount(share, bb) + 1) });
        delay += 140;
      }
    }
    setTimeout(() => sfx('win', big), 350);
    const showdown = t.seats.filter((s) => s && s.inHand && !s.folded).length >= 2;
    t.seats.forEach((s, i) => {
      if (!s) return;
      const q = p.seats[i];
      if (winners.has(i)) {
        if (s.won > 0) countUp(i, s.stack - s.won, s.stack, 1000, 800);
        const wasBehind = (lastEq[i] ?? 1) < 0.35;
        feel(i, big || wasBehind ? 'joy' : 'happy', 5200);
      } else if (showdown && s.inHand && !s.folded) {
        const wasAhead = (lastEq[i] ?? 0) >= 0.65;
        if (s.stack === 0) {
          feel(i, 'busted', 7000);
          stampAt(i, RU ? Ru.g(s.avatar, 'ВЫБЫЛ', 'ВЫБЫЛА') : 'BUSTED', 'bust');
        } else if (wasAhead) {
          feel(i, 'shock', 1500);
          setTimeout(() => feel(i, 'furious', 3800), 1500);
        } else {
          feel(i, 'sad', 4500);
        }
      }
    });
    if (drama.on) {
      eqBox.classList.remove('on');
      dramaExit(4200);
    }
  }

  // ------------------------------------------------------------ голос
  let meter = null;
  let meterKey = null;
  let talkLevel = 0;
  function onSpeech(line, audio) {
    meterKey = line.who || 'caster';
    meter = S ? S.voice(audio) : null;
    if (!meter) {
      // Звук не разрешён — рот всё равно шевелится, пока идут субтитры.
      const until = nowMs() + Math.max(1500, line.ms || 2500);
      meter = () => (nowMs() < until && playing === line ? 0.25 + 0.55 * Math.abs(Math.sin(nowMs() / 70)) * Math.random() : 0);
    }
  }

  // Кто говорит — шевелит ртом с лицом своей реплики (поле emo,
  // arena/banter.py); второй смотрит на него, в тишине оба смотрят на стол.
  const BOOTH_LOOK = { caster: [1, -0.1], cohost: [-1, -0.1] };
  function frame() {
    applyTweens();
    const speaker = playing ? playing.who || 'caster' : null;
    let level = 0;
    if (meter && playing) level = meter();
    else meter = null;
    talkLevel = level > talkLevel ? level : talkLevel * 0.7 + level * 0.3;
    const open = talkLevel > 0.05 ? talkLevel : 0;
    for (const [k, n] of casterFaces) {
      const talking = k === (meterKey || speaker) && !!playing;
      Faces.talk(n, talking ? open : 0);
      Faces.emote(n, k === speaker ? playing.emo || 'neutral' : 'neutral');
      const [dx, dy] = speaker && k !== speaker ? BOOTH_LOOK[k] : speaker ? [0.3, -0.4] : [0.6, -0.7];
      Faces.look(n, dx, dy);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  // Пульс для сторожа эфира (tv/run.sh): заголовок меняется, пока страница
  // жива. Завис главный поток — заголовок встал, и сторож перезапустит браузер.
  let beat = 0;
  setInterval(() => { document.title = `${RU ? 'Покерная ночь ИИ' : 'AI Poker Night'} · ${++beat}`; }, 5000);

  return { render, onSpeech };
})();
