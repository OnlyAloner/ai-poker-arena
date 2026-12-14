'use strict';

// Покер: вход через Telegram, лобби и живой стол по вебсокету.
// Сервер присылает снимок стола целиком после каждого изменения — здесь его
// только рисуем, ничего не считаем за сервер.

const tg = window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData ? window.Telegram.WebApp : null;
const TOKEN_KEY = 'poker_token';

const S = {
  config: { bot: '', botReady: false, dev: false },
  me: null,
  token: localStorage.getItem(TOKEN_KEY) || '',
  view: 'boot',
  tableId: null,
  table: null,
  prev: null,
  ws: null,
  wsOpen: false,
  wsRetry: 0,
  lobbyTimer: null,
  raiseTo: 0,
  turnKey: '',
  tab: 'chat',
  seen: { log: 0, chat: 0 },
  receivedAt: 0,
  pendingTable: null,
};

// ---------------------------------------------------------------- утилиты

const $ = (sel, root = document) => root.querySelector(sel);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
    else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
    else if (k === 'html') node.innerHTML = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (n) => Number(n || 0).toLocaleString('ru-RU');

function initials(name) {
  const parts = String(name || '?').trim().split(/\s+/);
  return ((parts[0] || '?')[0] + (parts[1] ? parts[1][0] : '')).toUpperCase();
}

function avatarNode(cls, name, photo, bot) {
  const node = el('div', { class: cls });
  if (bot) node.textContent = '🤖';
  else if (photo) node.style.backgroundImage = `url("${photo.replace(/"/g, '')}")`;
  else node.textContent = initials(name);
  return node;
}

function toast(text, ok = false) {
  const t = el('div', { class: 'toast' + (ok ? ' ok' : '') }, text);
  $('#toasts').append(t);
  setTimeout(() => t.remove(), 3200);
  if (!ok) haptic('error');
}

function haptic(kind) {
  if (!tg || !tg.HapticFeedback) return;
  try {
    if (kind === 'error' || kind === 'success' || kind === 'warning') tg.HapticFeedback.notificationOccurred(kind);
    else tg.HapticFeedback.impactOccurred(kind || 'light');
  } catch (e) { /* старый клиент */ }
}

async function api(path, body) {
  const opts = { method: body === undefined ? 'GET' : 'POST', headers: {}, credentials: 'same-origin' };
  if (S.token) opts.headers['X-Poker-Session'] = S.token;
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (e) { /* пусто */ }
  if (!res.ok) {
    const err = new Error(data.error || `Ошибка ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function saveSession(data) {
  S.token = data.token;
  S.me = data.me;
  localStorage.setItem(TOKEN_KEY, S.token);
}

function modal(build) {
  const root = $('#modal-root');
  const close = () => { root.innerHTML = ''; };
  const veil = el('div', { class: 'veil', onclick: (e) => { if (e.target === veil) close(); } });
  veil.append(build(close));
  root.innerHTML = '';
  root.append(veil);
  return close;
}

// ---------------------------------------------------------------- старт

async function boot() {
  const hash = new URLSearchParams(location.hash.slice(1));
  if (hash.get('s')) {
    S.token = hash.get('s');
    localStorage.setItem(TOKEN_KEY, S.token);
  }
  if (hash.get('t')) S.pendingTable = hash.get('t');
  if (hash.get('err') === 'link') setTimeout(() => toast('Ссылка для входа устарела — попросите у бота новую'), 300);
  if (tg) {
    tg.ready();
    tg.expand();
    try { tg.setHeaderColor('#0b1511'); tg.setBackgroundColor('#0b1511'); } catch (e) { /* старый клиент */ }
    const start = tg.initDataUnsafe && tg.initDataUnsafe.start_param;
    if (start && start.startsWith('t_')) S.pendingTable = start.slice(2);
  }
  history.replaceState(null, '', location.pathname + (S.pendingTable ? `#t=${S.pendingTable}` : ''));

  try { S.config = await api('/api/config'); } catch (e) { /* покажем вход как есть */ }

  if (S.token) {
    try {
      S.me = await api('/api/me');
      return afterLogin();
    } catch (e) {
      S.token = '';
      localStorage.removeItem(TOKEN_KEY);
    }
  }
  if (tg) {
    try {
      saveSession(await api('/api/auth/webapp', { initData: tg.initData }));
      return afterLogin();
    } catch (e) {
      toast('Telegram не подтвердил вход: ' + e.message);
    }
  }
  showLogin();
}

function afterLogin() {
  connect();
  if (S.pendingTable) {
    const id = S.pendingTable;
    S.pendingTable = null;
    openTable(id);
  } else {
    showLobby();
  }
}

// ---------------------------------------------------------------- вход

window.onTelegramAuth = async (user) => {
  try {
    saveSession(await api('/api/auth/telegram', user));
    afterLogin();
  } catch (e) {
    toast(e.message);
  }
};

function showLogin() {
  S.view = 'login';
  const app = $('#app');
  app.innerHTML = '';
  const box = el('div', { class: 'box' });
  const bot = S.config.bot;

  if (!S.config.botReady) {
    box.append(el('div', { class: 'hint' }, 'Бот для входа ещё не подключён — загляните чуть позже.'));
  } else {
    if (bot) {
      const holder = el('div', { style: { minHeight: '46px', display: 'flex', justifyContent: 'center' } });
      const widget = document.createElement('script');
      widget.async = true;
      widget.src = 'https://telegram.org/js/telegram-widget.js?22';
      widget.setAttribute('data-telegram-login', bot);
      widget.setAttribute('data-size', 'large');
      widget.setAttribute('data-radius', '12');
      widget.setAttribute('data-onauth', 'onTelegramAuth(user)');
      holder.append(widget);
      box.append(holder);
      const start = S.pendingTable ? `t_${S.pendingTable}` : 'login';
      // Кнопка входа одна — виджет Telegram. Бот — запасной путь мелкой ссылкой:
      // там игра открывается прямо в Telegram, а /start присылает ссылку для браузера.
      box.append(el('div', { class: 'hint' }, 'Или играйте прямо в Telegram: ',
        el('a', { href: `https://t.me/${bot}?start=${start}`, target: '_blank', rel: 'noopener' }, `@${bot}`)));
    } else {
      box.append(el('div', { class: 'hint' }, 'Бот просыпается, обновите страницу через минуту.'));
    }
  }

  if (S.config.dev) {
    const input = el('input', { placeholder: 'Имя для проверки', maxlength: 32 });
    box.append(
      el('div', { class: 'hint' }, 'Режим разработки: вход без Telegram.'),
      input,
      el('button', {
        class: 'btn ghost',
        onclick: async () => {
          try {
            saveSession(await api('/api/auth/dev', { name: input.value.trim() }));
            afterLogin();
          } catch (e) { toast(e.message); }
        },
      }, 'Войти (dev)'),
    );
  }

  app.append(el('div', { class: 'login' },
    el('div', { class: 'suits', html: '♠ <span class="r">♥</span> ♣ <span class="r">♦</span>' }),
    el('h1', { html: 'Покер <span>с друзьями</span>' }),
    el('p', {}, 'Техасский холдем на игровые фишки. Садитесь за общий стол или соберите свой и позовите друзей.'),
    box,
  ));
}

async function logout() {
  try { await api('/api/logout', {}); } catch (e) { /* всё равно выходим */ }
  S.token = '';
  S.me = null;
  localStorage.removeItem(TOKEN_KEY);
  if (S.ws) S.ws.close();
  S.ws = null;
  showLogin();
}

// ---------------------------------------------------------------- вебсокет

function connect() {
  if (S.ws) return;
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  S.ws = ws;
  ws.onopen = () => {
    S.wsOpen = true;
    S.wsRetry = 0;
    ws.send(JSON.stringify({ op: 'auth', token: S.token }));
    setConn('');
    if (S.view === 'table' && S.tableId) send({ op: 'watch', table: S.tableId });
  };
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch (e) { return; }
    if (msg.type === 'table') onTable(msg);
    else if (msg.type === 'error') {
      toast(msg.text);
      if (S.view === 'table' && !S.table && /не найден/.test(msg.text)) showLobby();
    }
  };
  ws.onclose = () => {
    S.wsOpen = false;
    if (S.ws !== ws) return;
    S.ws = null;
    if (!S.token) return;
    setConn('Нет связи, переподключаюсь…');
    const delay = Math.min(10000, 500 * 2 ** S.wsRetry++);
    setTimeout(() => { if (!S.ws && S.token) connect(); }, delay);
  };
}

function send(msg) {
  if (S.ws && S.wsOpen) S.ws.send(JSON.stringify(msg));
  else toast('Нет связи с сервером');
}

function setConn(text) {
  let node = $('.conn');
  if (!text) { if (node) node.remove(); return; }
  if (!node) { node = el('div', { class: 'conn' }); document.body.append(node); }
  node.textContent = text;
}

setInterval(() => { if (S.ws && S.wsOpen) S.ws.send('{"op":"ping"}'); }, 30000);

// ---------------------------------------------------------------- лобби

function topbar(title, sub, left, right) {
  return el('div', { class: 'topbar' },
    left,
    el('div', { class: 'title' }, title, sub ? el('div', { class: 'sub' }, sub) : null),
    right,
  );
}

async function showLobby() {
  S.view = 'lobby';
  S.tableId = null;
  S.table = null;
  S.prev = null;
  if (S.ws && S.wsOpen) send({ op: 'unwatch' });
  if (tg && tg.BackButton) tg.BackButton.hide();
  const app = $('#app');
  app.innerHTML = '';
  const balance = el('span', { class: 'chips-badge', id: 'balance' }, fmt(S.me ? S.me.balance : 0));
  app.append(topbar(S.me ? S.me.name : 'Покер', 'Техасский холдем', avatarNode('avatar', S.me && S.me.name, S.me && S.me.photo),
    el('div', { style: { display: 'flex', gap: '8px', alignItems: 'center' } },
      balance,
      el('button', { class: 'btn small ghost', onclick: logout, title: 'Выйти' }, 'Выйти'))));

  const tables = el('div', { class: 'tables' }, el('div', { class: 'empty' }, 'Загружаю столы…'));
  const bonus = el('div');
  const leaders = el('div', { class: 'leaders' });

  const name = el('input', { placeholder: 'Название, например «Пятничный»', maxlength: 40 });
  const bb = el('select', {}, ...[[10, '5 / 10'], [20, '10 / 20'], [50, '25 / 50'], [100, '50 / 100'], [200, '100 / 200'], [500, '250 / 500']]
    .map(([v, t]) => el('option', { value: v, selected: v === 20 }, t)));
  const seats = el('select', {}, el('option', { value: 2 }, '2 — один на один'), el('option', { value: 6, selected: true }, '6 мест'), el('option', { value: 9 }, '9 мест'));

  app.append(el('div', { class: 'lobby' },
    bonus,
    el('h2', {}, 'Столы'),
    tables,
    el('h2', {}, 'Свой стол для друзей'),
    el('div', { class: 'panel' },
      el('div', { class: 'form-row' },
        el('label', {}, 'Название', name),
        el('label', {}, 'Блайнды', bb),
        el('label', {}, 'Мест', seats),
        el('button', {
          class: 'btn gold',
          onclick: async () => {
            try {
              const r = await api('/api/tables', { name: name.value.trim(), bb: Number(bb.value), seats: Number(seats.value) });
              await openTable(r.id);
              invite();
            } catch (e) { toast(e.message); }
          },
        }, 'Создать')),
      el('div', { class: 'empty', style: { marginTop: '10px', fontSize: '13px' } },
        'Закрытый стол виден только вам и тем, кому вы отправите приглашение. Пустой стол закроется сам через 15 минут.')),
    el('h2', {}, 'Лидеры'),
    el('div', { class: 'panel' }, leaders),
  ));

  const refresh = async () => {
    if (S.view !== 'lobby') return;
    try {
      const data = await api('/api/lobby');
      S.me = data.me;
      balance.textContent = fmt(S.me.balance);
      renderTables(tables, data.tables);
      renderBonus(bonus);
    } catch (e) {
      if (e.status === 401) return logout();
    }
  };
  const loadLeaders = async () => {
    try {
      const data = await api('/api/leaderboard');
      leaders.innerHTML = '';
      if (!data.top.length) leaders.append(el('div', { class: 'empty' }, 'Пока никто не сыграл ни одной раздачи.'));
      data.top.forEach((u, i) => leaders.append(el('div', { class: 'row' + (u.me ? ' me' : '') },
        el('span', { class: 'place' }, i + 1),
        avatarNode('avatar', u.name, u.photo),
        el('span', { class: 'who' }, u.name, el('div', { class: 'empty', style: { fontSize: '12px' } }, `раздач: ${fmt(u.hands)}, выиграно: ${fmt(u.handsWon)}`)),
        el('span', { class: 'num' }, fmt(u.chips)))));
    } catch (e) { /* не страшно */ }
  };
  await refresh();
  loadLeaders();
  clearInterval(S.lobbyTimer);
  S.lobbyTimer = setInterval(refresh, 4000);
}

function renderBonus(node) {
  node.innerHTML = '';
  if (!S.me) return;
  const total = S.me.balance + S.me.inPlay;
  if (total >= 2000) return;
  node.append(el('div', { class: 'panel', style: { display: 'flex', gap: '12px', alignItems: 'center', justifyContent: 'space-between' } },
    el('div', {}, el('b', {}, 'Фишки на исходе?'), el('div', { class: 'empty' }, 'Раз в час можно долить баланс до 10 000.')),
    el('button', {
      class: 'btn gold',
      onclick: async () => {
        try {
          const r = await api('/api/bonus', {});
          S.me = r.me;
          toast(`+${fmt(r.added)} фишек`, true);
          haptic('success');
          showLobby();
        } catch (e) { toast(e.message); }
      },
    }, 'Взять фишки')));
}

function renderTables(node, tables) {
  node.innerHTML = '';
  for (const t of tables) {
    // Стол, где играют только ИИ, в лобби не показываем: сесть за него нельзя, а
    // смотреть его — только на площадках трансляции (/tv снаружи закрыт).
    if (t.arena) continue;
    const dots = [];
    const humans = t.humans;
    for (let i = 0; i < t.maxSeats; i++) dots.push(el('i', { class: i < humans ? 'on' : i < t.seated ? 'bot' : '' }));
    node.append(el('div', { class: 'tcard', onclick: () => openTable(t.id) },
      el('div', { class: 'name' }, t.name,
        t.private ? el('span', { class: 'tag gold' }, t.mine ? 'мой' : 'закрытый') : null,
        t.youSit ? el('span', { class: 'tag' }, 'вы здесь') : null),
      el('div', { class: 'meta' },
        el('span', {}, `Блайнды ${fmt(t.sb)} / ${fmt(t.bb)}`),
        el('span', {}, `Бай-ин ${fmt(t.minBuyin)}–${fmt(t.maxBuyin)}`)),
      el('div', { class: 'seats' }, dots),
      el('div', { class: 'players' }, t.players.length ? t.players.join(', ') : 'Пока пусто — садитесь первым'),
    ));
  }
}

// ---------------------------------------------------------------- стол

async function openTable(id) {
  clearInterval(S.lobbyTimer);
  S.view = 'table';
  S.tableId = id;
  S.table = null;
  S.prev = null;
  S.seen = { log: 0, chat: 0 };
  S.turnKey = '';
  S.dockKey = '';
  history.replaceState(null, '', `${location.pathname}#t=${id}`);
  if (tg && tg.BackButton) {
    tg.BackButton.show();
    tg.BackButton.onClick(backToLobby);
  }
  buildTableView();
  if (!S.ws) connect();
  else if (S.wsOpen) send({ op: 'watch', table: id });
}

function backToLobby() {
  if (tg && tg.BackButton) tg.BackButton.offClick(backToLobby);
  history.replaceState(null, '', location.pathname);
  showLobby();
}

function buildTableView() {
  const app = $('#app');
  app.innerHTML = '';
  const view = el('div', { class: 'table-view' });
  view.append(
    el('div', { class: 'topbar' },
      el('button', { class: 'btn small ghost', onclick: backToLobby }, '←', el('span', { class: 'hide-sm' }, ' Лобби')),
      el('div', { class: 'title', id: 't-title' }, 'Стол', el('div', { class: 'sub', id: 't-sub' }, '')),
      el('span', { class: 'chips-badge', id: 'balance' }, fmt(S.me ? S.me.balance : 0)),
      el('button', { class: 'btn small ghost', onclick: invite, title: 'Позвать друзей' }, 'Позвать'),
      el('button', { class: 'btn small ghost chat-toggle', onclick: () => $('.side').classList.toggle('open') }, '💬'),
    ),
    el('div', { class: 'table-main' },
      el('div', { class: 'stage' },
        el('div', { class: 'felt-wrap' },
          el('div', { class: 'felt', id: 'felt' },
            el('div', { class: 'center' },
              el('div', { class: 'status-line', id: 't-status' }),
              el('div', { class: 'board', id: 't-board' }),
              el('div', { class: 'pot', id: 't-pot' }),
              el('div', { class: 'results', id: 't-results' })))),
        el('div', { class: 'dock', id: 't-dock' })),
      buildSide()),
  );
  app.append(view);
}

function buildSide() {
  const input = el('input', { placeholder: 'Сообщение…', maxlength: 200 });
  const side = el('div', { class: 'side' },
    el('div', { class: 'tabs' },
      el('button', { class: S.tab === 'chat' ? 'on' : '', 'data-tab': 'chat', onclick: () => switchTab('chat') }, 'Чат'),
      el('button', { class: S.tab === 'log' ? 'on' : '', 'data-tab': 'log', onclick: () => switchTab('log') }, 'Раздачи'),
      el('button', { class: 'chat-toggle', onclick: () => side.classList.remove('open') }, '✕')),
    el('div', { class: 'feed', id: 't-feed' }),
    el('form', {
      onsubmit: (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        send({ op: 'chat', text });
        input.value = '';
      },
    }, input, el('button', { class: 'btn small gold', type: 'submit' }, '➤')));
  return side;
}

function switchTab(tab) {
  S.tab = tab;
  document.querySelectorAll('.side .tabs button[data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  renderFeed(true);
}

const portrait = () => window.matchMedia('(max-width: 700px), (max-aspect-ratio: 1/1)').matches;

// Место на овале: «я» всегда внизу, дальше по часовой стрелке.
function seatPos(index, t) {
  const n = t.maxSeats;
  const me = t.you.seat >= 0 ? t.you.seat : 0;
  const k = (index - me + n) % n;
  const angle = Math.PI / 2 + (2 * Math.PI * k) / n;
  const rx = portrait() ? 47 : 49;
  const ry = portrait() ? 47 : 46;
  return { x: 50 + rx * Math.cos(angle), y: 50 + ry * Math.sin(angle), angle };
}

function cardNode(name, opts = {}) {
  if (!name || name === 'xx') return el('div', { class: 'card back' + (opts.deal ? ' deal' : '') });
  const rank = name[0] === 'T' ? '10' : name[0];
  const suit = { c: '♣', d: '♦', h: '♥', s: '♠' }[name[1]];
  const red = name[1] === 'd' || name[1] === 'h';
  return el('div', {
    class: 'card' + (red ? ' red' : '') + (opts.dim ? ' dim' : '') + (opts.best ? ' best' : '') + (opts.deal ? ' deal' : ''),
    style: opts.delay ? { animationDelay: opts.delay } : null,
  }, el('span', { class: 'r' }, rank), el('span', { class: 's1' }, suit), el('span', { class: 's2' }, suit));
}

function onTable(t) {
  if (S.view !== 'table' || t.id !== S.tableId) return;
  S.prev = S.table;
  S.table = t;
  S.receivedAt = performance.now();
  if (S.me) S.me.balance = t.balance;
  renderTable();
}

function renderTable() {
  const t = S.table;
  const prev = S.prev;
  if (!t) return;
  $('#t-title').firstChild.textContent = t.name;
  $('#t-sub').textContent = `Блайнды ${fmt(t.sb)} / ${fmt(t.bb)} · ${t.private ? 'закрытый' : 'общий'} стол`;
  $('#balance').textContent = fmt(t.balance);

  const felt = $('#felt');
  felt.querySelectorAll('.seat, .bet, .dealer').forEach((n) => n.remove());

  const bestSet = new Set();
  const winners = new Set();
  for (const r of t.results) r.winners.forEach((w) => winners.add(w));
  if (t.street === 'showdown') {
    for (const s of t.seats) if (s && s.best && winners.has(s.seat)) s.best.forEach((c) => bestSet.add(c));
  }

  const seated = t.you.seat >= 0;
  t.seats.forEach((s, i) => {
    const pos = seatPos(i, t);
    if (!s) {
      const node = el('div', { class: 'seat empty', style: { left: `${pos.x}%`, top: `${pos.y}%` } },
        el('div', { class: 'plate' }, seated ? 'Свободно' : el('button', { onclick: () => buyIn(i) }, 'Сесть')));
      felt.append(node);
      return;
    }
    const cls = ['seat'];
    if (s.me) cls.push('me');
    if (t.actor === i) cls.push('acting');
    if (s.folded) cls.push('folded');
    if (s.sittingOut) cls.push('out');
    if (winners.has(i) && t.street === 'showdown') cls.push('winner');

    const prevSeat = prev && prev.seats[i];
    const newCards = !prevSeat || prevSeat.name !== s.name || prev.hand !== t.hand || (prevSeat.cards || []).length !== s.cards.length;
    const cards = el('div', { class: 'cards' },
      s.cards.map((c, k) => cardNode(c, { dim: s.folded || s.mucked, deal: newCards && s.cards.length > 0, delay: `${k * 90}ms`, best: bestSet.has(c) && s.cards.length && t.street === 'showdown' })));

    let act = null;
    if (winners.has(i) && t.street === 'showdown' && s.won > 0) act = el('div', { class: 'act win' }, `+${fmt(s.won)}`);
    else if (s.mucked) act = el('div', { class: 'act fold' }, 'Не показал');
    else if (s.leaving) act = el('div', { class: 'act fold' }, 'Ушёл');
    else if (s.sittingOut && !s.inHand) act = el('div', { class: 'act' }, s.stack > 0 ? 'Отошёл' : 'Без фишек');
    else if (s.lastAction) {
      const low = s.lastAction.toLowerCase();
      act = el('div', { class: 'act' + (low.startsWith('фолд') ? ' fold' : low.startsWith('олл') ? ' allin' : '') }, s.lastAction);
    }

    const ava = avatarNode('ava', s.name, s.avatar, s.bot);
    if (t.actor === i) ava.append(el('div', { class: 'ring', id: 'turn-ring' }));
    const node = el('div', { class: cls.join(' '), style: { left: `${pos.x}%`, top: `${pos.y}%` } },
      cards,
      el('div', { class: 'plate' },
        ava,
        el('div', { class: 'info' },
          el('div', { class: 'nm' }, s.name),
          el('div', { class: 'st' }, s.allIn && s.stack === 0 ? 'олл-ин' : fmt(s.stack))),
        act,
        s.handName ? el('div', { class: 'hand' }, s.handName) : null));
    felt.append(node);

    if (s.bet > 0) {
      // на телефоне плашки широкие — фишки сдвигаем к центру сильнее по горизонтали
      const bx = pos.x + (50 - pos.x) * (portrait() ? 0.46 : 0.42);
      const by = pos.y + (50 - pos.y) * (portrait() ? 0.3 : 0.42);
      felt.append(el('div', { class: 'bet', style: { left: `${bx}%`, top: `${by}%` } }, fmt(s.bet)));
    }
    if (t.button === i && t.street !== 'waiting') {
      const a = pos.angle + (Math.PI * 2) / t.maxSeats / 2.6;
      const dx = 50 + 38 * Math.cos(a);
      const dy = 50 + 36 * Math.sin(a);
      felt.append(el('div', { class: 'dealer', style: { left: `${dx}%`, top: `${dy}%` } }, 'D'));
    }
  });

  // борд: новые карты «прилетают», старые стоят на месте
  const board = $('#t-board');
  const prevBoard = prev && prev.hand === t.hand ? prev.board : [];
  board.innerHTML = '';
  for (let k = 0; k < 5; k++) {
    const c = t.board[k];
    if (c) {
      const fresh = k >= prevBoard.length;
      const firstFresh = Math.max(prevBoard.length, 0);
      board.append(cardNode(c, { deal: fresh, delay: fresh ? `${(k - firstFresh) * 110}ms` : null, best: bestSet.has(c) }));
    } else {
      board.append(el('div', { class: 'slot' }));
    }
  }
  $('#t-pot').textContent = t.pot > 0 ? `Банк ${fmt(t.pot)}` : '';

  const status = $('#t-status');
  const humans = t.seats.filter((s) => s && !s.bot).length;
  if (t.street === 'waiting') {
    const ready = t.seats.filter((s) => s && !s.sittingOut && s.stack > 0).length;
    status.textContent = ready >= 2 ? 'Сейчас раздадим…' : humans === 0 ? 'Садитесь — можно позвать ботов' : 'Ждём второго игрока';
  } else if (t.street === 'showdown') {
    status.textContent = `Раздача №${t.hand}`;
  } else {
    status.textContent = portrait() ? '' : `Раздача №${t.hand}`;
  }

  const results = $('#t-results');
  results.innerHTML = '';
  if (t.street === 'showdown') {
    for (const r of t.results) {
      const names = r.winners.map((w) => (t.seats[w] ? t.seats[w].name : '?')).join(', ');
      const verb = r.winners.length > 1 ? 'делят' : 'забирает';
      results.append(el('div', { class: 'result' }, `${names} ${verb} ${fmt(r.amount)}${r.hand ? ' · ' + r.hand : ''}`));
    }
  }

  renderDock();
  renderFeed(false);

  const key = `${t.hand}:${t.street}:${t.currentBet}:${t.actor}`;
  if (t.you.myTurn && key !== S.turnKey) {
    S.turnKey = key;
    S.raiseTo = t.you.minRaiseTo;
    haptic('medium');
    renderDock(true);
  }
}

function renderDock(force) {
  const t = S.table;
  const dock = $('#t-dock');
  if (!dock || !t) return;
  const y = t.you;
  // Панель не перерисовываем зря: иначе сообщение в чате сбивает ползунок рейза.
  const mine = y.seat >= 0 ? t.seats[y.seat] : null;
  const key = JSON.stringify([y, t.street, t.currentBet, t.pot, t.seats.some((s) => !s),
    mine && [mine.stack, mine.inHand, mine.folded]]);
  if (!force && key === S.dockKey) return;
  S.dockKey = key;
  dock.innerHTML = '';

  if (y.seat < 0) {
    const free = t.seats.some((s) => !s);
    dock.append(el('div', { class: 'wait-note' }, free ? 'Вы смотрите. Выберите свободное место, чтобы сесть.' : 'Все места заняты — можно посмотреть игру.'));
    return;
  }

  if (y.myTurn) {
    const toCall = y.toCall;
    const allInCall = toCall >= y.stack;
    const actions = el('div', { class: 'actions' },
      el('button', { class: 'btn red', onclick: () => act('fold') }, 'Фолд'),
      y.canCheck
        ? el('button', { class: 'btn green', onclick: () => act('check') }, 'Чек')
        : el('button', { class: 'btn green', onclick: () => act('call') }, allInCall ? `Олл-ин ${fmt(toCall)}` : `Колл ${fmt(toCall)}`));
    if (y.canRaise) {
      const min = y.minRaiseTo;
      const max = y.maxRaiseTo;
      S.raiseTo = Math.min(max, Math.max(min, S.raiseTo || min));
      const label = () => (S.raiseTo >= max ? `Олл-ин ${fmt(max)}` : `${t.currentBet > 0 ? 'Рейз до' : 'Бет'} ${fmt(S.raiseTo)}`);
      const raiseBtn = el('button', { class: 'btn gold', onclick: () => act('raise', S.raiseTo) }, label());
      actions.append(raiseBtn);

      const range = el('input', { type: 'range', min, max, step: Math.max(1, Math.floor(t.bb / 2)), value: S.raiseTo });
      const num = el('input', { type: 'number', min, max, value: S.raiseTo, inputmode: 'numeric' });
      const set = (v) => {
        S.raiseTo = Math.min(max, Math.max(min, Math.round(Number(v) || min)));
        range.value = S.raiseTo;
        num.value = S.raiseTo;
        raiseBtn.textContent = label();
      };
      range.addEventListener('input', () => set(range.value));
      num.addEventListener('change', () => set(num.value));
      const pot = t.pot;
      const potRaise = (frac) => t.currentBet + Math.round((pot + toCall) * frac);
      const presets = el('div', { class: 'presets' },
        el('button', { class: 'btn', onclick: () => set(min) }, 'Мин'),
        el('button', { class: 'btn', onclick: () => set(potRaise(0.5)) }, '½ банка'),
        el('button', { class: 'btn', onclick: () => set(potRaise(0.75)) }, '¾'),
        el('button', { class: 'btn', onclick: () => set(potRaise(1)) }, 'Банк'),
        el('button', { class: 'btn', onclick: () => set(max) }, 'Олл-ин'));
      dock.append(el('div', { class: 'raise-box' }, presets, el('div', { class: 'line' }, range, num)));
    }
    dock.append(actions);
    return;
  }

  const me = t.seats[y.seat];
  const tools = el('div', { class: 'seat-tools' });
  if (me && me.stack === 0 && !me.inHand) {
    tools.append(el('button', { class: 'btn gold', onclick: topUp }, 'Докупить фишки'));
  } else if (y.sittingOut) {
    tools.append(el('button', { class: 'btn gold', onclick: () => send({ op: 'sitout', value: false }) }, 'Вернуться в игру'));
  } else {
    tools.append(el('button', { class: 'btn small ghost', onclick: () => send({ op: 'sitout', value: true }) }, 'Отойти'));
  }
  if (y.canTopUp && me && me.stack > 0) tools.append(el('button', { class: 'btn small ghost', onclick: topUp }, 'Докупить'));
  if (t.seats.some((s) => !s)) tools.append(el('button', { class: 'btn small ghost', onclick: () => send({ op: 'bot' }) }, '🤖 Позвать бота'));
  tools.append(el('button', {
    class: 'btn small ghost',
    onclick: () => {
      if (me && me.inHand && !me.folded && t.street !== 'showdown' && t.street !== 'waiting' && !confirm('Раздача идёт — ваши карты уйдут в пас. Встать?')) return;
      send({ op: 'leave' });
    },
  }, 'Встать'));

  if (t.street === 'waiting' || !(me && me.inHand) || (me && me.folded)) {
    const note = t.street === 'waiting' ? '' : me && me.folded ? 'Вы сбросили карты — ждём конца раздачи' : 'Вы сядете в следующую раздачу';
    if (note) dock.append(el('div', { class: 'wait-note' }, note));
  }
  dock.append(tools);
}

function act(action, amount) {
  send({ op: 'act', action, amount: amount || 0 });
  haptic('light');
}

function renderFeed(reset) {
  const t = S.table;
  const feed = $('#t-feed');
  if (!feed || !t) return;
  const items = S.tab === 'chat' ? t.chat : t.log;
  const key = S.tab === 'chat' ? 'chat' : 'log';
  if (reset) { feed.innerHTML = ''; S.seen[key] = 0; S.seen[key === 'chat' ? 'log' : 'chat'] = 0; }
  const atBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 40;
  let added = false;
  for (const it of items) {
    if (it.id <= S.seen[key]) continue;
    S.seen[key] = it.id;
    added = true;
    if (S.tab === 'chat') {
      feed.append(el('div', { class: 'c' + (it.me ? ' mine' : '') }, el('b', {}, it.name + ': '), it.text));
    } else {
      feed.append(el('div', { class: 'l' + (it.text.startsWith('Раздача №') ? ' hand' : '') }, it.text));
    }
  }
  if (!feed.childElementCount) {
    feed.append(el('div', { class: 'empty' }, S.tab === 'chat' ? 'Здесь можно поздороваться с соседями по столу.' : 'Раздачи ещё не было.'));
    S.seen[key] = 0;
  } else if (added) {
    const placeholder = feed.querySelector('.empty');
    if (placeholder) placeholder.remove();
  }
  if (added && (atBottom || reset)) feed.scrollTop = feed.scrollHeight;
}

// кольцо таймера у того, кто ходит
function tick() {
  const t = S.table;
  const ring = document.getElementById('turn-ring');
  if (t && ring && t.actor >= 0) {
    const left = Math.max(0, t.turnLeftMs - (performance.now() - S.receivedAt));
    const frac = Math.max(0, Math.min(1, left / t.turnMs));
    const color = frac > 0.35 ? '#f4c542' : '#e5484d';
    ring.style.background = `conic-gradient(${color} ${frac * 360}deg, transparent 0)`;
    ring.style.webkitMask = 'radial-gradient(circle, transparent 58%, #000 60%)';
    ring.style.mask = 'radial-gradient(circle, transparent 58%, #000 60%)';
  }
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);

// ---------------------------------------------------------------- диалоги

function buyIn(seat) {
  const t = S.table;
  const balance = S.me ? S.me.balance : 0;
  const max = Math.min(t.maxBuyin, balance);
  if (max < t.minBuyin) {
    toast(`Нужно хотя бы ${fmt(t.minBuyin)} фишек, на балансе ${fmt(balance)}`);
    return;
  }
  let value = Math.min(max, Math.max(t.minBuyin, t.bb * 50));
  modal((close) => {
    const big = el('div', { class: 'big' }, fmt(value));
    const range = el('input', { type: 'range', min: t.minBuyin, max, step: t.bb, value });
    range.addEventListener('input', () => { value = Number(range.value); big.textContent = fmt(value); });
    return el('div', { class: 'modal' },
      el('h3', {}, 'Сколько взять за стол?'),
      big,
      range,
      el('div', { class: 'note' }, `От ${fmt(t.minBuyin)} до ${fmt(t.maxBuyin)}. На балансе ${fmt(balance)}. Встанете — фишки вернутся на баланс.`),
      el('div', { class: 'row' },
        el('button', { class: 'btn ghost', onclick: close }, 'Отмена'),
        el('button', { class: 'btn gold', onclick: () => { send({ op: 'sit', seat, buyin: value }); close(); } }, 'Сесть')));
  });
}

function topUp() {
  const t = S.table;
  const me = t.seats[t.you.seat];
  if (!me) return;
  const balance = S.me ? S.me.balance : 0;
  const min = Math.max(1, t.minBuyin - me.stack);
  const max = Math.min(t.maxBuyin - me.stack, balance);
  if (max < min) {
    toast(balance < min ? 'На балансе не хватает фишек — загляните в лобби за бесплатными' : 'У вас уже максимум для этого стола');
    return;
  }
  let value = max;
  modal((close) => {
    const big = el('div', { class: 'big' }, '+' + fmt(value));
    const range = el('input', { type: 'range', min, max, step: 1, value });
    range.addEventListener('input', () => { value = Number(range.value); big.textContent = '+' + fmt(value); });
    return el('div', { class: 'modal' },
      el('h3', {}, 'Докупить фишки'),
      big,
      range,
      el('div', { class: 'note' }, `Сейчас на столе ${fmt(me.stack)}, на балансе ${fmt(balance)}.`),
      el('div', { class: 'row' },
        el('button', { class: 'btn ghost', onclick: close }, 'Отмена'),
        el('button', { class: 'btn gold', onclick: () => { send({ op: 'topup', amount: value }); close(); } }, 'Докупить')));
  });
}

function invite() {
  const id = S.tableId;
  if (!id) return;
  // Ссылка прямо на сайт: без входа он покажет кнопку Telegram и после неё
  // посадит сразу за этот стол — крюк через чат с ботом не нужен.
  const link = `${location.origin}/#t=${id}`;
  const text = 'Садись за покерный стол 🃏';
  modal((close) => el('div', { class: 'modal' },
    el('h3', {}, 'Позвать друзей'),
    el('div', { class: 'note' }, 'По этой ссылке друг попадёт прямо за этот стол.'),
    el('div', { class: 'link' }, link),
    el('div', { class: 'row' },
      el('button', {
        class: 'btn ghost',
        onclick: async () => {
          try { await navigator.clipboard.writeText(link); toast('Ссылка скопирована', true); } catch (e) { toast('Не удалось скопировать'); }
        },
      }, 'Копировать'),
      el('button', {
        class: 'btn tg',
        onclick: () => {
          const share = `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(text)}`;
          if (tg) tg.openTelegramLink(share);
          else window.open(share, '_blank', 'noopener');
          close();
        },
      }, 'Отправить в Telegram'))));
}

window.addEventListener('resize', () => { if (S.view === 'table') renderTable(); });
boot();
