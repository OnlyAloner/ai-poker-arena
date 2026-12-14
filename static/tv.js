'use strict';

// AI Poker Night: опрашиваем /api/arena/view, рисуем кадр 1280×720 и играем
// голос комментатора по очереди, с субтитрами (игроки в эфире молчат). Ту же страницу снимает контейнер tv и шлёт на YouTube.
// Раскладка как у ТВ-покера (WSOP, Triton): стол на весь кадр, у места — плашка
// с лицом, стеком и шансом; по углам значок турнира и LIVE; внизу слева двое
// комментаторов, по центру субтитры. Таблица фишок и карточка игрока выезжают
// справа ненадолго — сами или по реплике комментатора (scene: chips, player:<ключ>).

const W = 1280;
const H = 720;
const stage = document.getElementById('stage');
const $ = (id) => document.getElementById(id);
if (RU) Ru.page();  // ?lang=ru: неизменный текст страницы по-русски (tv-ru.js)

function fit() {
  const k = Math.min(innerWidth / W, innerHeight / H);
  stage.style.transform = `scale(${k})`;
  stage.style.left = `${(innerWidth - W * k) / 2}px`;
  stage.style.top = `${(innerHeight - H * k) / 2}px`;
}
addEventListener('resize', fit);
fit();

// Центры мест в координатах кадра по часовой, от верхнего левого; top — карты
// под плашкой, low — над ней. Рядом — где лежат ставки, фишка дилера и горка
// фишек игрока (низ середины горки). Столов два: на шестерых (туда же садятся
// дуэль и малые составы — сервер даёт им места 0–5) и полный на десятерых,
// где плашки мельче (body.ring10). tv-fx.js берёт BETS отсюда же.
const RINGS = {
  6: {
    seats: [[440, 108, 'top'], [840, 108, 'top'], [1106, 320, 'low'], [840, 548, 'low'], [440, 548, 'low'], [174, 320, 'low']],
    bets: [[490, 230], [790, 230], [915, 320], [815, 432], [465, 432], [365, 320]],
    dealer: [[400, 184], [800, 184], [950, 382], [950, 458], [400, 462], [330, 382]],
    stacks: [[345, 208], [745, 208], [945, 286], [745, 500], [345, 500], [335, 286]],
    w: 262, h: 60,
  },
  10: {
    seats: [[330, 100, 'top'], [640, 96, 'top'], [950, 100, 'top'], [1138, 266, 'low'], [1138, 446, 'low'],
      [950, 574, 'low'], [640, 580, 'low'], [330, 574, 'low'], [142, 446, 'low'], [142, 266, 'low']],
    bets: [[420, 202], [745, 196], [860, 202], [995, 282], [995, 392], [880, 478], [640, 478], [420, 478], [285, 392], [285, 282]],
    dealer: [[430, 160], [740, 158], [906, 160], [1010, 306], [1010, 420], [1048, 520], [738, 522], [428, 520], [270, 420], [270, 306]],
    stacks: [[282, 178], [596, 176], [1066, 178], [1004, 250], [1004, 466], [912, 540], [600, 544], [292, 540], [276, 466], [276, 250]],
    w: 216, h: 52,
  },
};
let ring = 6;
let SEATS = RINGS[6].seats;
let BETS = RINGS[6].bets;
let DEALER = RINGS[6].dealer;
let STACKS = RINGS[6].stacks;
let SEAT_W = RINGS[6].w;
let SEAT_H = RINGS[6].h;
// Пересадить плашки и горки на другой стол (полный стол ↔ на шестерых).
function setRing(n) {
  if (ring === n || !RINGS[n]) return;
  ring = n;
  ({ seats: SEATS, bets: BETS, dealer: DEALER, stacks: STACKS, w: SEAT_W, h: SEAT_H } = RINGS[n]);
  document.body.classList.toggle('ring10', n === 10);
  seatNodes.forEach((node, i) => {
    if (!node) return;
    const [x, y, side] = SEATS[i % SEATS.length];
    Object.assign(node.root.style, { left: `${x - SEAT_W / 2}px`, top: `${y - SEAT_H / 2}px` });
    node.root.classList.remove('top', 'low');
    node.root.classList.add(side);
  });
  stackNodes.forEach((node, i) => {
    if (!node) return;
    const [x, y] = STACKS[i % STACKS.length];
    Object.assign(node.style, { left: `${x}px`, top: `${y}px` });
  });
}
const CLOCK_LEN = 2 * Math.PI * 36;
// Двое у микрофона (arena/banter.py): Norman ведёт игру, Kara разбирает.
const CASTERS = {
  caster: { short: RU ? 'Норман Чатт' : 'Norman Chatt', first: RU ? 'Норман' : 'Norman', emoji: '🎤', color: '#ced4da' },
  cohost: { short: RU ? 'Кара Спотт' : 'Kara Spott', first: RU ? 'Кара' : 'Kara', emoji: '🎙️', color: '#fcc419' },
};

function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
    else if (k === 'text') node.textContent = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) node.append(kid.nodeType ? kid : document.createTextNode(kid));
  return node;
}
function svg(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

const chips = RU ? Ru.chips : (n) => Math.round(n).toLocaleString('en-US');
const BB = RU ? 'ББ' : 'BB';
const signed = (n) => (n > 0 ? '+' : n < 0 ? '−' : '') + chips(Math.abs(n));

const RANKS = { T: '10' };
const SUITS = { s: '♠', h: '♥', d: '♦', c: '♣' };
function cardNode(name, cls = '') {
  if (!name || name === 'xx') return el('div', { class: `card slot ${cls}` });
  const r = RANKS[name[0]] || name[0];
  const s = name[1];
  return el('div', { class: `card ${s} ${cls}` }, el('span', { class: 'r', text: r }), el('span', { class: 's', text: SUITS[s] }));
}

// Карты перерисовываем, только когда они поменялись, — иначе анимация сдачи мигает.
function setCards(box, cards, cls) {
  const key = cards.join(',') + '|' + cls.join(',');
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren(...cards.map((c, i) => cardNode(c, cls[i] || '')));
}

function actionClass(text) {
  const t = (text || '').toLowerCase();
  if (t.startsWith('fold') || t.startsWith('left') || t.startsWith('muck')) return 'fold';
  if (t.startsWith('raise') || t.startsWith('bet') || t.startsWith('all-in')) return 'raise';
  if (t.startsWith('call') || t.startsWith('check')) return 'call';
  return '';
}

let state = null;
let turnAt = 0;
const seatNodes = [];
const stackNodes = [];

// Горка фишек перед игроком по его стеку: стартовый стек турнира (за обычным
// столом — сто больших блайндов) — десять фишек, больше шестидесяти не бывает.
// Складывает каждый по-своему (STACK_STYLE): Ivory — ровные колонки по десять,
// Hellmouth — одна высокая башня, Negreanoo — стопки по цветам, как номиналы,
// Harmless — ряды одинаковых низких стопок, Moneytaker — кривые колонки и одна
// рассыпанная, Dwarn — россыпь по сукну. Случай у каждого свой и постоянный:
// фишка номер k лежит на своём месте, горка растёт и тает, а не тасуется.
const CHIP_TINTS = ['#e03131', '#212529', '#2f9e44', '#7048e8', '#1c7ed6', '#e8590c'];
const CHIP_W = 17;
const CHIP_STEP = 3.2;
const STACK_STYLE = { ivory: 'tidy', hellmouth: 'tower', negreanoo: 'sorted', harmless: 'rows', moneytaker: 'messy', dwarn: 'scatter',
  handsome: 'scatter', boree: 'sorted', sidle: 'rows', selfbest: 'tower' };
function chipUnit() {
  const start = state && state.tournament && state.tournament.event && state.tournament.event.stack;
  return (start || (state && state.bb ? state.bb * 100 : 10000)) / 10;
}
function hashKey(s) {
  let h = 2166136261;
  for (let k = 0; k < s.length; k++) h = Math.imul(h ^ s.charCodeAt(k), 16777619);
  return h >>> 0;
}
// Число 0..1 из ключа игрока и номера — одно и то же в каждом кадре.
function rnd(seed, k) {
  let x = Math.imul(seed ^ Math.imul(k + 1, 0x9e3779b1), 0x85ebca6b);
  x ^= x >>> 13;
  x = Math.imul(x, 0xc2b2ae35);
  return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
}
const tint = (k) => CHIP_TINTS[((k % CHIP_TINTS.length) + CHIP_TINTS.length) % CHIP_TINTS.length];

// Каждая раскладка отдаёт фишки { x, y, c, z }: x — центр фишки от середины
// горки, y — низ фишки над сукном, z — глубина стопки (дальние рисуются первыми).
const LAYOUTS = {
  tidy(n) {
    const out = [];
    const cols = Math.ceil(n / 10);
    const width = Math.max(Math.min(3, cols) * CHIP_W, cols > 3 ? (cols - 3) * CHIP_W + CHIP_W / 2 : 0);
    for (let c = 0; c < cols; c++) {
      const row = c >= 3 ? 1 : 0;
      const x = (c % 3) * CHIP_W + row * CHIP_W / 2 + CHIP_W / 2 - width / 2;
      for (let k = 0; k < Math.min(10, n - c * 10); k++) out.push({ x, y: row * 7 + k * CHIP_STEP, c: tint(c), z: row });
    }
    return out;
  },
  // Одна башня почти вдвое выше обычной колонки, полосами по четыре; выросла
  // до 26 — рядом встаёт вторая, потом третья.
  tower(n) {
    const out = [];
    const m = Math.min(78, Math.round(n * 1.8));
    const spots = [[0, 0], [15, 5], [-15, 5]];
    for (let k = 0; k < m; k++) {
      const [x, y] = spots[Math.floor(k / 26)];
      out.push({ x, y: y + (k % 26) * 2.3, c: tint(Math.floor(k / 4) * 2), z: y });
    }
    return out;
  },
  // Пять стопок разной высоты по цвету, как номиналы: на каждые 15 фишек
  // 5+4+3+2+1. Стопка выше 12 — остаток стоит за ней.
  sorted(n) {
    const out = [];
    const order = [0, 1, 0, 2, 1, 0, 3, 2, 1, 0, 4, 3, 2, 1, 0];
    const cnt = [0, 0, 0, 0, 0];
    for (let k = 0; k < n; k++) {
      const c = order[k % order.length];
      const h = cnt[c]++;
      const back = h >= 12 ? 1 : 0;
      out.push({ x: (c - 2) * (CHIP_W + 1) + back * 6, y: back * 7 + (h % 12) * CHIP_STEP, c: tint(c + 2), z: back });
    }
    return out;
  },
  // Низкие стопки по пять, по четыре в ряд; следующий ряд дальше и со сдвигом.
  rows(n) {
    const out = [];
    for (let k = 0; k < n; k++) {
      const s = Math.floor(k / 5);
      const row = Math.floor(s / 4);
      out.push({ x: (s % 4 - 1.5) * (CHIP_W + 1) + (row % 2) * CHIP_W / 2, y: row * 6 + (k % 5) * CHIP_STEP, c: tint(row ? 1 : 0), z: row });
    }
    return out;
  },
  // Колонки разной высоты с наклоном и дрожью; вторая колонка съехала на сукно.
  messy(n, seed) {
    const out = [];
    let k = 0;
    for (let c = 0; k < n; c++) {
      const row = Math.floor(c / 3);
      const x0 = (c % 3 - 1) * CHIP_W + (row % 2) * CHIP_W / 2 + (rnd(seed, c * 7) - 0.5) * 6;
      const y0 = row * 7 + rnd(seed, c * 7 + 1) * 3;
      const spilled = c === 1;
      const h = spilled ? 5 : 3 + Math.floor(rnd(seed, c * 7 + 2) * 8);
      const lean = (rnd(seed, c * 7 + 3) - 0.5) * 1.6;
      const base = Math.floor(rnd(seed, c * 7 + 4) * CHIP_TINTS.length);
      for (let j = 0; j < h && k < n; j++, k++) {
        const odd = rnd(seed, 1000 + k) < 0.2;
        const c2 = tint(odd ? base + 1 + Math.floor(rnd(seed, 2000 + k) * 5) : base);
        if (spilled) out.push({ x: x0 - 6 + j * 4.5, y: y0 - 3 + j * 0.6, c: c2, z: y0 });
        else out.push({ x: x0 + lean * j + (rnd(seed, 3000 + k) - 0.5) * 3.5, y: y0 + j * CHIP_STEP, c: c2, z: y0 });
      }
    }
    return out;
  },
  // Россыпь подсолнухом от середины: больше одиночных фишек, иногда кучка из
  // двух-трёх; чем больше фишек, тем шире разбросано.
  scatter(n, seed) {
    const out = [];
    let k = 0;
    for (let p = 0; k < n; p++) {
      const a = p * 2.39996 + rnd(seed, p * 5) * 0.8;
      const r = 9 * Math.sqrt(p + 0.3) * (0.85 + rnd(seed, p * 5 + 1) * 0.3);
      const x = Math.cos(a) * r;
      const y = 14 + Math.sin(a) * r * 0.4;
      const h = rnd(seed, p * 5 + 2) < 0.7 ? 1 : 2 + Math.floor(rnd(seed, p * 5 + 3) * 2);
      const c = tint(Math.floor(rnd(seed, p * 5 + 4) * CHIP_TINTS.length));
      for (let j = 0; j < h && k < n; j++, k++) out.push({ x: x + (rnd(seed, 5000 + k) - 0.5) * 3, y: y + j * 2.6, c, z: y });
    }
    return out;
  },
};
const LAYOUT_NAMES = Object.keys(LAYOUTS);

function drawStack(i, amount) {
  const box = stackNodes[i];
  if (!box) return;
  const n = amount > 0 ? Math.max(1, Math.min(60, Math.round(amount / chipUnit()))) : 0;
  const seat = state && state.seats && state.seats[i];
  const key = (seat && seat.avatar) || String(i);
  if (box.dataset.n === String(n) && box.dataset.key === key) return;
  box.dataset.n = n;
  box.dataset.key = key;
  const seed = hashKey(key);
  const style = STACK_STYLE[key] || LAYOUT_NAMES[seed % LAYOUT_NAMES.length];
  const chipsOut = LAYOUTS[style](n, seed).sort((a, b) => b.z - a.z);
  box.replaceChildren(...chipsOut.map((p) => {
    const chip = el('i', { style: { left: `${p.x - CHIP_W / 2}px`, bottom: `${p.y}px` } });
    chip.style.setProperty('--c', p.c);
    return chip;
  }));
}
function stackNode(i) {
  if (!stackNodes[i]) {
    const [x, y] = STACKS[i % STACKS.length];
    stackNodes[i] = el('div', { class: 'chipstack', style: { left: `${x}px`, top: `${y}px` } });
    $('stacks').append(stackNodes[i]);
  }
  return stackNodes[i];
}
const profile = (key) => (state && state.profiles && state.profiles[key]) || null;
const whoEn = (key) => CASTERS[key] || profile(key) || { short: key, emoji: '🤖', color: '#55607a' };
// ?lang=ru: у шестерых за столом — русские имя, ник и биография (tv-ru.js).
const who = RU ? (key) => Ru.who(key, whoEn(key)) : whoEn;

// Лицо персонажа (tv-faces.js), а без живого стола (?fx=0) — эмодзи в кружке.
function miniFace(key, size, emo) {
  if (document.body.classList.contains('fx') && typeof Faces !== 'undefined') {
    const f = Faces.create(key, size);
    if (emo) Faces.emote(f, emo);
    return f;
  }
  const p = who(key);
  return el('span', { class: 'fc', style: { background: p.color }, text: p.emoji });
}

function seatNode(i) {
  if (seatNodes[i]) return seatNodes[i];
  const [x, y, side] = SEATS[i % SEATS.length];
  const fg = svg('circle', { class: 'fg', cx: 40, cy: 40, r: 36, 'stroke-dasharray': CLOCK_LEN.toFixed(1) });
  const clock = svg('svg', { class: 'clock', viewBox: '0 0 80 80' });
  clock.append(svg('circle', { class: 'bg', cx: 40, cy: 40, r: 36 }), fg);
  const n = {
    root: el('div', { class: `seat ${side}`, style: { left: `${x - SEAT_W / 2}px`, top: `${y - SEAT_H / 2}px` } }),
    faceSlot: el('div', { class: 'face-slot' }),
    tag: el('div', { class: 'tag' }),
    plate: el('div', { class: 'plate' }),
    name: el('div', { class: 'name' }),
    stack: el('span'),
    bb: el('small'),
    ko: el('span', { class: 'ko' }),
    eq: el('div', { class: 'eq' }),
    cards: el('div', { class: 'cards' }),
    act: el('div', { class: 'act' }),
    clock: fg,
  };
  n.faceSlot.append(n.tag, n.ko);
  n.plate.append(n.name, el('div', { class: 'st' }, n.stack, n.bb), n.eq);
  n.root.append(n.cards, n.plate, n.faceSlot, clock, n.act);
  $('seats').append(n.root);
  seatNodes[i] = n;
  return n;
}

// Ярлык действия у плашки: кто думает (и сколько ему доставить), выигрыш с
// рукой, рука на вскрытии или последний ход.
function setAct(n, t, i, s, actor) {
  const act = n.act;
  // Пока ходит — только таймер вокруг лица, без ярлыка.
  if (actor) {
    act.style.display = 'none';
    return;
  }
  const hand = t.results.length && s.handName && !s.folded ? s.handName : '';
  // Проиграл вскрытие и сбросил, не показав: зритель карты видит, стол — нет.
  const mucked = t.results.length && s.mucked && !s.folded;
  const won = s.won > 0 ? `+${chips(s.won)}` : '';
  const text = won ? [won, hand].filter(Boolean).join(' · ') : hand || (mucked ? 'Mucks' : '') || s.lastAction || '';
  act.dataset.key = '';
  act.className = `act ${won ? 'won' : hand ? 'hand' : actionClass(text)}`;
  // Со стола ход и рука приходят по-английски: цвет ярлыка — по ним, текст — по-русски.
  act.textContent = !RU ? text
    : won ? [won, Ru.handShort(hand)].filter(Boolean).join(' · ') : hand ? Ru.hand(hand)
      : mucked ? Ru.g(s.avatar, 'Не показал', 'Не показала') : Ru.action(s.lastAction, s.avatar);
  act.style.display = text ? '' : 'none';
}

function render(t) {
  state = t;
  turnAt = performance.now();
  const n = t.seats.length;
  const seated = t.seats.filter(Boolean).length;
  const bb = t.bb || 1;
  // Полный стол — десять мест помельче; остальные форматы сидят на местах стола на шестерых.
  const tour = t.tournament && t.tournament.phase === 'running' ? t.tournament : null;
  setRing((tour ? tour.entrants : seated) > 6 ? 10 : 6);
  // Охота за головами: у каждого на плашке — сколько голов он уже взял.
  const kos = tour && tour.event && tour.event.bounty ? Object.fromEntries((tour.players || []).map((p) => [p.key, p.kos || 0])) : null;
  if (!t.tournament) {
    $('bug-title').textContent = RU ? 'Покерная ночь ИИ' : 'AI Poker Night';
    $('bug-level').textContent = '';
    if (RU) $('meta').replaceChildren(`Раздача №${t.hand || 0} · блайнды `, el('b', { text: `${chips(t.sb)}/${chips(t.bb)}` }), ` · ${Ru.count(seated, 'игрок', 'игрока', 'игроков')}`);
    else $('meta').replaceChildren(`Hand #${t.hand || 0} · Blinds `, el('b', { text: `${chips(t.sb)}/${chips(t.bb)}` }), ` · ${seated} players`);
  }
  const live = t.arena && t.arena.live && !t.arena.paused;
  $('live').textContent = RU ? (live ? '● ЭФИР' : '❚❚ ПЕРЕРЫВ') : live ? '● LIVE' : '❚❚ BREAK';
  $('live').classList.toggle('off', !live);

  // Банк и борд.
  $('pot').replaceChildren(...(t.pot > 0 ? [`${RU ? 'БАНК' : 'POT'} ${chips(t.pot)}`, el('small', { text: `${Math.round(t.pot / bb)} ${BB}` })] : []));
  const bestSet = new Set();
  for (const s of t.seats) if (s && s.best && t.results.some((r) => r.winners.includes(s.seat))) s.best.forEach((c) => bestSet.add(c));
  const board = [...t.board];
  while (board.length < 5) board.push('');
  setCards($('board'), board, board.map((c) => (bestSet.has(c) ? 'best' : '')));

  const winners = new Set(t.results.flatMap((r) => r.winners));
  $('result').textContent = t.results.map((r) => {
    const names = r.winners.map((w) => (t.seats[w] ? who(t.seats[w].avatar).short : '?')).join(RU ? ' и ' : ' & ');
    if (RU) return `${names} ${r.winners.length > 1 ? 'делят' : 'забирает'} ${chips(r.amount)}${r.hand ? ' — ' + Ru.lower(Ru.hand(r.hand)) : ''}`;
    return `${names} ${r.winners.length > 1 ? 'split' : 'wins'} ${chips(r.amount)}${r.hand ? ' — ' + r.hand : ''}`;
  }).join(' · ');

  // Места.
  const bets = [];
  for (let i = 0; i < Math.max(n, seatNodes.length); i++) {
    const s = t.seats[i];
    const node = seatNode(i);
    const pile = stackNode(i);
    if (!s) {
      node.root.style.display = 'none';
      pile.style.display = 'none';
      continue;
    }
    node.root.style.display = '';
    pile.style.display = '';
    drawStack(i, s.stack);
    const p = who(s.avatar);
    node.tag.textContent = p.emoji;
    node.tag.style.background = p.color;
    node.name.textContent = p.short || s.name;
    node.plate.style.borderLeftColor = p.color;
    node.stack.textContent = chips(s.stack);
    node.bb.textContent = `${Math.round(s.stack / bb)} ${BB}`;
    node.ko.textContent = kos && kos[s.avatar] ? `🎯${kos[s.avatar]}` : '';
    const actor = t.actor === i;
    node.root.classList.toggle('actor', actor);
    node.root.classList.toggle('folded', !!s.folded || !s.inHand);
    node.root.classList.toggle('mucked', !!s.mucked && !s.folded);
    node.root.classList.toggle('winner', winners.has(i));

    const cards = s.cards.length ? s.cards : (s.inHand ? ['xx', 'xx'] : []);
    setCards(node.cards, cards, cards.map((c) => (bestSet.has(c) && winners.has(i) ? 'best' : '')));

    // Шанс на победу — только у тех, кто ещё в раздаче.
    const eq = typeof s.equity === 'number' && !s.folded && s.inHand ? s.equity : null;
    node.eq.style.display = eq == null ? 'none' : '';
    node.eq.textContent = eq == null ? '' : `${Math.round(eq * 100)}%`;
    node.eq.classList.toggle('lead', eq != null && eq >= 0.5);

    setAct(node, t, i, s, actor);

    if (s.bet > 0) {
      const [x, y] = BETS[i % BETS.length];
      bets.push(el('div', { class: 'bet', style: { left: `${x}px`, top: `${y}px` } }, chips(s.bet)));
    }
  }
  $('bets').replaceChildren(...bets);

  const dealer = $('dealer');
  if (t.button >= 0 && t.seats[t.button] && t.street !== 'waiting') {
    const [x, y] = DEALER[t.button % DEALER.length];
    dealer.style.left = `${x}px`;
    dealer.style.top = `${y}px`;
    dealer.style.visibility = 'visible';
  } else {
    dealer.style.visibility = 'hidden';
  }

  // Пауза или сбор игроков.
  const overlay = $('overlay');
  let text = '';
  if (RU) {
    if (t.arena && t.arena.paused) text = `Перерыв<small>${Ru.reason(t.arena.reason)}</small>`;
    else if (t.street === 'waiting' && seated < 2) text = 'Игроки рассаживаются…';
    else if (t.street === 'waiting' && !(t.arena && t.arena.live)) text = 'Ждём игроков…';
  } else if (t.arena && t.arena.paused) text = `Break<small>${t.arena.reason || 'the players are resting'}</small>`;
  else if (t.street === 'waiting' && seated < 2) text = 'The players are taking their seats…';
  else if (t.street === 'waiting' && !(t.arena && t.arena.live)) text = 'Waiting for the players…';
  overlay.innerHTML = text;
  overlay.classList.toggle('on', !!text && t.street === 'waiting');

  queueSpeech(t.speech || []);
  renderCaption();
  if (typeof Tour !== 'undefined') Tour.render(t);  // турнир: значок, плашки событий, экран перерыва (tv-tour.js)
  if (typeof FX !== 'undefined') FX.render(t);  // лица, полёт карт и фишек, олл-ин, тильт (tv-fx.js)
}

// ------------------------------------------- справа: фишки или карточка игрока

let sideTimer = 0;
function countsCard() {
  const t = state;
  const bb = t.bb || 1;
  const rows = t.seats.filter((s) => s && (s.stack > 0 || s.inHand))
    .map((s) => ({ key: s.avatar, name: who(s.avatar).short || s.name, stack: s.stack + (s.bet || 0) }))
    .sort((a, b) => b.stack - a.stack);
  const lv = t.tournament && t.tournament.phase === 'running' && t.tournament.level;
  const head = el('h3', { text: RU ? (lv ? `Фишки · уровень ${lv.n}` : `Фишки · раздача ${t.hand || 0}`)
    : lv ? `Chip counts · Level ${lv.n}` : `Chip counts · hand ${t.hand || 0}` });
  // Полный стол: десять строк не лезут — полоса под бордом, пять в ряд.
  if (ring === 10) {
    return el('div', { class: 'chips10' }, head,
      ...rows.map((r, k) => el('div', { class: 'cc' },
        el('div', { class: 'fc' }, miniFace(r.key, 22)),
        el('div', {}, el('div', { class: 'nm', text: `${k + 1}. ${r.name}` }),
          el('div', { class: 'ch' }, chips(r.stack), el('small', { text: `${Math.round(r.stack / bb)} ${BB}` }))))));
  }
  return el('div', {},
    head,
    ...rows.map((r, k) => el('div', { class: 'chrow' },
      el('div', { class: 'pl', text: String(k + 1) }),
      el('div', { class: 'fc' }, miniFace(r.key, 26)),
      el('div', { class: 'nm', text: r.name }),
      el('div', { class: 'ch' }, chips(r.stack), el('small', { text: `${Math.round(r.stack / bb)} ${BB}` })))));
}
function playerCard(key) {
  if (!profile(key)) return null;
  const p = RU ? who(key) : profile(key);
  const seat = state.seats.find((s) => s && s.avatar === key);
  const entrant = ((state.tournament && state.tournament.players) || []).find((x) => x.key === key);
  // Настроение на этот турнир (arena/spirit.py): ярлык под ником и лицо в кружке.
  const vibe = (state.mood && state.mood[key]) || {};
  return el('div', { class: 'pcard', style: { borderLeftColor: p.color } },
    el('div', { class: 'fc' }, miniFace(key, 56, vibe.vibeFace || 'smug')),
    el('div', {}, el('div', { class: 'nm', text: (RU && p.full) || (seat && seat.name) || (entrant && entrant.name) || p.short }),
      p.nickname ? el('div', { class: 'nick', text: RU ? `«${p.nickname}»` : `“${p.nickname}”` }) : '',
      RU ? (Ru.vibe(key, vibe) ? el('div', { class: 'vibe', text: `Сегодня: ${Ru.vibe(key, vibe)}` }) : '')
        : vibe.vibeLabel ? el('div', { class: 'vibe', text: `Today: ${vibe.vibeLabel}` }) : '',
      el('div', { class: 'bio', text: p.bio || '' })));
}
// Что справа — решает реплика комментатора (поле scene), сама карточка не выезжает:
// показали — о ней и говорят (25.09, хозяин). 'chips' — таблица фишек,
// 'player:<ключ>' — карточка персонажа, 'standings' — таблица серии,
// 'schedule' — что дальше (последние две рисует tv-tour.js).
const SIDE_SCENES = ['chips', 'standings', 'schedule'];
const isSideScene = (scene) => !!scene && (SIDE_SCENES.includes(scene) || scene.startsWith('player:'));
function showSide(scene, ms) {
  if (!state) return;
  const box = $('sidecard');
  const body = scene === 'chips' ? countsCard() : scene.startsWith('player:') ? playerCard(scene.slice(7))
    : typeof Tour !== 'undefined' ? Tour.side(scene) : null;
  if (!body) return;
  box.dataset.scene = scene;
  box.replaceChildren(body);
  box.classList.add('on');
  clearTimeout(sideTimer);
  sideTimer = setTimeout(() => box.classList.remove('on'), ms);
}

// ------------------------------------------------------------ голос и субтитры

const queue = [];
let lastQueued = -1;
let playing = null;
let playingAudio = null;
let blockedTimer = 0;
let lastSpoken = null;
let soundBlocked = false;
const STALE_MS = 20000;
// Плееры реплик — три на всю страницу, по кругу. Свой Audio на каждую реплику
// нельзя: элемент, пропущенный через микшер (Sound.voice), Chromium не отпускает,
// а медиаплееров на страницу не больше ~1000 — 25.09 эфир так онемел за ~10 ч.
const players = [new Audio(), new Audio(), new Audio()];
let playerTurn = 0;

function queueSpeech(items) {
  const top = items.reduce((m, it) => Math.max(m, it.id), 0);
  // Первый снимок: старое не проигрываем, начинаем с того, что прозвучит дальше.
  // Номер ниже прежнего — сервер покера перезапустился и считает реплики с нуля:
  // начинаем заново, иначе всё новое сойдёт за сказанное (25.09 эфир так молчал 45 минут).
  if (lastQueued < 0 || top < lastQueued) {
    lastQueued = top;
    return;
  }
  for (const it of items) {
    if (it.id <= lastQueued) continue;
    lastQueued = it.id;
    if (!it.audio || it.kind !== 'cast') continue;
    if (it.cut) {
      // Карта раскрута олл-ина: недоговорённое про прошлую улицу снимаем, кто говорит — обрываем.
      queue.length = 0;
      interrupt();
    }
    queue.push({ ...it, at: performance.now() });
  }
  if (!playing) playNext();
}

// Оборвать реплику на полуслове: голос гаснет за десятую секунды (без щелчка), следующая уже звучит.
// Последние слова (меньше секунды) не рубим — карта прозвучит сразу за ними.
function interrupt() {
  const audio = playingAudio;
  if (audio && !soundBlocked && audio.duration - audio.currentTime < 1) return;
  clearTimeout(blockedTimer);
  playing = null;
  playingAudio = null;
  if (!audio) return;
  audio.onended = audio.onerror = null;
  if (typeof Sound !== 'undefined' && Sound.fade) Sound.fade(audio, 120);
  const src = audio.src;
  setTimeout(() => { if (audio.src === src) audio.pause(); }, 140);  // плеер уже под новой репликой — не трогаем
}

function playNext() {
  while (queue.length && performance.now() - queue[0].at > STALE_MS) queue.shift();
  const next = queue.shift();
  if (!next) {
    playing = null;
    renderCaption();
    return;
  }
  playing = next;
  lastSpoken = next;
  renderCaption();
  if (typeof Tour !== 'undefined') Tour.onSpeech(next);
  const tour = state && state.tournament;
  if (isSideScene(next.scene) && !(tour && tour.phase === 'break')) {
    // Одна карточка на всю связку: следующая реплика с той же сценой её продлевает.
    showSide(next.scene, Math.max(6000, (next.ms || 3000) + 2500));
  }
  const audio = players[playerTurn++ % players.length];
  audio.onended = () => playNext();
  audio.onerror = () => playNext();
  audio.src = `/api/arena/audio?id=${next.id}`;
  playingAudio = audio;
  if (typeof FX !== 'undefined') FX.onSpeech(next, audio);  // губы и присед музыки (tv-fx.js)
  audio.play().then(() => {
    soundBlocked = false;
    $('sound').hidden = true;
  }).catch(() => {
    // Браузер не даёт звук без клика: показываем кнопку, субтитры всё равно идут.
    soundBlocked = true;
    $('sound').hidden = false;
    if (playing === next) blockedTimer = setTimeout(playNext, Math.max(1500, next.ms || 2500));
  });
}

$('sound').onclick = () => {
  $('sound').hidden = true;
  const unlock = new Audio();
  unlock.play().catch(() => {});
  soundBlocked = false;
};

// Будка: оба комментатора; кто говорит — крупно и в кольце, второй в тени.
// Лица вставляет tv-fx.js, без него — эмодзи.
const boothNodes = {};
for (const key of ['caster', 'cohost']) {
  const c = CASTERS[key];
  boothNodes[key] = el('div', { class: 'cf', 'data-key': key },
    el('div', { class: 'emo', style: { background: c.color }, text: c.emoji }),
    el('div', { class: 'ring' }),
    el('div', { class: 'lbl', text: c.first.toUpperCase() }));
  $('booth').append(boothNodes[key]);
}

// Субтитры — только пока звучит реплика и пару секунд после.
const QUIET_MS = 2500;
let quietSince = 0;
let capTimer = 0;
function renderCaption() {
  const cap = $('caption');
  clearTimeout(capTimer);
  if (playing) {
    quietSince = 0;
    if (cap.dataset.id !== String(playing.id)) {
      cap.dataset.id = playing.id;
      const p = who(playing.who || 'caster');
      cap.replaceChildren(el('span', {}, el('b', { style: { color: p.color }, text: `${(p.first || p.short).toUpperCase()}: ` }), playing.text));
    }
    cap.classList.remove('idle');
  } else if (!lastSpoken) {
    if (!cap.dataset.id) {
      cap.dataset.id = 'intro';
      cap.replaceChildren(el('span', { text: RU ? 'За легенд покера играет ИИ. Чужих карт они не видят — а вы видите.'
        : 'Poker legends, played by AI. They can’t see each other’s cards — you can.' }));
    }
  } else {
    if (!quietSince) quietSince = performance.now();
    const left = QUIET_MS - (performance.now() - quietSince);
    if (left > 0) capTimer = setTimeout(renderCaption, left + 20);
    else cap.classList.add('idle');
  }
  const speaker = playing ? playing.who || 'caster'
    : lastSpoken && quietSince && performance.now() - quietSince < QUIET_MS ? lastSpoken.who || 'caster' : null;
  for (const [key, node] of Object.entries(boothNodes)) {
    node.classList.toggle('on', key === speaker);
    node.classList.toggle('off', !!speaker && key !== speaker);
  }
}

// Кольцо времени на ход — между снимками досчитываем сами.
function tick() {
  if (state && state.actor >= 0 && seatNodes[state.actor]) {
    const left = Math.max(0, state.turnLeftMs - (performance.now() - turnAt));
    seatNodes[state.actor].clock.style.strokeDashoffset = `${(CLOCK_LEN * (1 - left / (state.turnMs || 1))).toFixed(1)}`;
  }
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);

let version = -1;
async function poll() {
  try {
    // ?lang=ru — сервер отдаёт русскую дорожку комментаторов.
    const r = await fetch(`/api/arena/view?since=${version}${RU ? '&lang=ru' : ''}`, { cache: 'no-store' });
    const j = await r.json();
    if (j.seats) {
      version = j.version;
      render(j);
    } else if (j.error) {
      $('overlay').innerHTML = j.error;
      $('overlay').classList.add('on');
    }
  } catch (e) {
    // сеть моргнула — следующий опрос догонит
  }
  setTimeout(poll, 350);
}
poll();
