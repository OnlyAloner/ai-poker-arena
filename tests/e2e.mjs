// Прогон живого сервиса: два игрока через dev-вход, стол, раздачи, бот, чат.
// Нужен запущенный контейнер с POKER_DEV_LOGIN=1:
//   node tests/e2e.mjs http://127.0.0.1:8800
const BASE = process.argv[2] || 'http://127.0.0.1:8800';
const WS = BASE.replace(/^http/, 'ws') + '/ws';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let failures = 0;
function check(cond, what) {
  console.log(`${cond ? 'ok  ' : 'FAIL'} ${what}`);
  if (!cond) failures++;
}

async function api(path, token, body) {
  const res = await fetch(BASE + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Poker-Session': token } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return { status: res.status, data: await res.json().catch(() => ({})) };
}

class Player {
  constructor(name) { this.name = name; this.table = null; this.errors = []; }
  async login() {
    const r = await api('/api/auth/dev', null, { name: this.name });
    this.token = r.data.token;
    this.me = r.data.me;
    return r.status;
  }
  connect() {
    return new Promise((resolve, reject) => {
      this.ws = new WebSocket(WS);
      this.ws.onopen = () => { this.ws.send(JSON.stringify({ op: 'auth', token: this.token })); resolve(); };
      this.ws.onerror = reject;
      this.ws.onclose = (e) => { if (!this.closing) console.log(`  [${this.name}] сокет закрыт: ${e.code} ${e.reason} ${new Date().toISOString()} last=${(this.last || "").length}`); };
      this.ws.onmessage = (ev) => {
        this.last = ev.data;
        const m = JSON.parse(ev.data);
        if (m.type === 'table') this.table = m;
        if (m.type === 'error') this.errors.push(m.text);
      };
    });
  }
  send(m) { this.ws.send(JSON.stringify(m)); }
  async until(pred, ms = 8000) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      if (this.table && pred(this.table)) return true;
      await sleep(25);
    }
    return false;
  }
}

const alice = new Player('Алиса e2e');
const bob = new Player('Боб e2e');

check((await alice.login()) === 200 && alice.token, 'dev-вход Алисы');
check((await bob.login()) === 200 && bob.token, 'dev-вход Боба');
check((await api('/api/me', null)).status === 401, 'без сессии /api/me — 401');

const lobby = await api('/api/lobby', alice.token);
check(lobby.data.tables && lobby.data.tables.filter((t) => !t.private).length === 4, 'в лобби четыре общих стола');
const startA = lobby.data.me.balance;
const startB = (await api('/api/me', bob.token)).data.balance;

await alice.connect();
await bob.connect();
alice.send({ op: 'watch', table: 't1' });
bob.send({ op: 'watch', table: 't1' });
check(await alice.until((t) => t.id === 't1'), 'снимок стола пришёл');

alice.send({ op: 'sit', seat: 0, buyin: 1000 });
bob.send({ op: 'sit', seat: 3, buyin: 1000 });
check(await alice.until((t) => t.street === 'preflop'), 'раздача началась');
const s = alice.table;
check(s.seats[3].cards.every((c) => c === 'xx'), 'карты Боба Алисе не видны');
check(s.seats[0].cards.every((c) => c !== 'xx') && s.seats[0].cards.length === 2, 'свои карты видны');

// Три раздачи: кто ходит — коллирует или чекает.
let hands = new Set();
const players = [alice, bob];
const end = Date.now() + 60000;
while (Date.now() < end && hands.size < 4) {
  for (const p of players) {
    const t = p.table;
    if (!t) continue;
    if (t.street !== 'waiting') hands.add(t.hand);
    if (t.you.myTurn) {
      p.send({ op: 'act', action: t.you.canCheck ? 'check' : 'call' });
      await sleep(60);
    }
  }
  await sleep(40);
}
check(hands.size >= 4, `сыграно раздач: ${hands.size}`);
check(alice.table.log.some((l) => l.text.includes('Флоп')), 'в журнале есть флоп');

bob.send({ op: 'chat', text: 'привет из теста' });
check(await alice.until((t) => t.chat.some((c) => c.text === 'привет из теста')), 'чат доходит до соседа');

// Встают между раздачами — фишки должны вернуться целиком.
for (const p of players) p.send({ op: 'leave' });
check(await alice.until((t) => t.you.seat < 0), 'Алиса встала');
await sleep(300);
const endA = (await api('/api/me', alice.token)).data;
const endB = (await api('/api/me', bob.token)).data;
check(endA.balance + endB.balance === startA + startB, `фишки сохранились: ${startA + startB} → ${endA.balance + endB.balance}`);
check(endA.inPlay === 0 && endB.inPlay === 0, 'на столах ничего не осталось');

// Бот садится к живому игроку и играет.
alice.send({ op: 'sit', seat: 1, buyin: 500 });
await alice.until((t) => t.you.seat === 1);
alice.send({ op: 'bot' });
check(await alice.until((t) => t.seats.some((x) => x && x.bot)), 'бот сел за стол');
let botActed = false;
const botEnd = Date.now() + 20000;
while (Date.now() < botEnd && !botActed) {
  const t = alice.table;
  if (t.you.myTurn) alice.send({ op: 'act', action: t.you.canCheck ? 'check' : 'call' });
  botActed = t.seats.some((x) => x && x.bot && x.lastAction && !x.lastAction.startsWith('МБ') && !x.lastAction.startsWith('ББ'));
  await sleep(80);
}
check(botActed, 'бот сделал ход');
alice.send({ op: 'leave' });
check(await alice.until((t) => !t.seats.some((x) => x && x.bot && !x.leaving), 15000), 'без людей бот ушёл');

// Закрытый стол по ссылке.
const created = await api('/api/tables', alice.token, { name: 'Тестовый', bb: 20, seats: 6 });
check(created.status === 200 && created.data.id, 'закрытый стол создан');
bob.send({ op: 'watch', table: created.data.id });
check(await bob.until((t) => t.id === created.data.id && t.private), 'Боб открыл закрытый стол по id');
const bobLobby = await api('/api/lobby', bob.token);
check(!bobLobby.data.tables.some((t) => t.id === created.data.id), 'в лобби Боба чужой закрытый стол не виден');

check((await api('/api/bonus', alice.token, {})).status === 400, 'бонус богатым не положен');
const top = await api('/api/leaderboard', alice.token);
check(top.data.top.some((u) => u.name === 'Алиса e2e'), 'Алиса в таблице лидеров');
check(alice.errors.length === 0 && bob.errors.length === 0, `ошибок от сервера: ${[...alice.errors, ...bob.errors].join('; ') || 'нет'}`);

alice.closing = bob.closing = true;
alice.ws.close();
bob.ws.close();
console.log(failures ? `\n${failures} проверок упало` : '\nвсё прошло');
process.exit(failures ? 1 : 0);
