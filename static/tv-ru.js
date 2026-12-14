'use strict';

// Русская версия трансляции: /tv?lang=ru. Стол, игра и звук те же, что у
// английской /tv; сервер отдаёт русскую дорожку комментаторов по lang=ru в
// опросе /api/arena/view, а всё остальное на экране переводим здесь.
// Грузится в <head> раньше всех скриптов /tv: LANG и RU видят tv.js, tv-tour.js
// и tv-fx.js. Без ?lang=ru здесь ничего не происходит — английская страница
// прежняя байт в байт по поведению.
//
// Со стола и турнира приходят английские строки (стол арены английский):
// имена, ходы «Raise to 300», руки «Two Pair, Kings and Sevens» (src/cards.cpp
// DescribeEnglish), журнал раздачи, «Event #3 · Classic». Их разбираем и
// собираем заново по-русски; не разобрали — показываем как есть.

const LANG = new URLSearchParams(location.search).get('lang') === 'ru' ? 'ru' : 'en';
const RU = LANG === 'ru';

const Ru = (() => {
  // Персонажи арены (arena/characters.py): имя, родительный падеж — для
  // «реванша у …», ник, биография; female — для «выбила», «раздражена».
  const PEOPLE = {
    hellmouth: {
      short: 'Хеллмут', gen: 'Хеллмута', full: 'Фил Хеллмут', nickname: 'Покерный хулиган',
      bio: 'Шестнадцать браслетов и ноль скромности. Уверен, что покер — игра мастерства, которым владеет только он: проиграл — не повезло, выиграл — гений.',
    },
    negreanoo: {
      short: 'Негреану', gen: 'Негреану', full: 'Дэниел Негреану', nickname: 'Кид Покер',
      bio: 'Самая дружелюбная акула в пруду. Болтает всю раздачу, называет ваши карты вслух и угадывает достаточно часто, чтобы пугать.',
    },
    ivory: {
      short: 'Айвори', gen: 'Айвори', full: 'Фил Айвори', nickname: 'Тигр',
      bio: 'Почти не говорит и смотрит сквозь вас. Лучший из ныне живущих — по мнению всех, кто хоть раз с ним играл.',
    },
    dwarn: {
      short: 'Дварн', gen: 'Дварна', full: 'Том Дварн', nickname: 'durrrr',
      bio: 'Легенда онлайна: научился игре, проиграв миллионы, а потом отыграл их все. Каждый банк играет как последний на Земле.',
    },
    moneytaker: {
      short: 'Манитейкер', gen: 'Манитейкера', full: 'Крис Манитейкер', nickname: 'Бухгалтер',
      bio: 'Бухгалтер-любитель, который превратил удачный онлайн-отбор в титул чемпиона мира. До сих пор не верит, что он здесь, и до сих пор не умеет сбросить пару.',
    },
    harmless: {
      short: 'Хармлесс', gen: 'Хармлесс', full: 'Дженнифер Хармлесс', nickname: 'Бархатная перчатка', female: true,
      bio: 'Вежливая, терпеливая и смертельно опасная. Извиняется каждый раз, когда забирает ваш стек, — а забирает она часто.',
    },
    handsome: {
      short: 'Хендсом', gen: 'Хендсома', full: 'Гас Хендсом', nickname: 'Великий дог',
      bio: 'Играет любые две карты и умудряется выдать это за план. Никогда не боялся ни банка, ни соперника, ни теории вероятностей — и качели его банкролла тому свидетели.',
    },
    boree: {
      short: 'Бори', gen: 'Бори', full: 'Лив Бори', nickname: 'Профессор', female: true,
      bio: 'Сначала изучала физику, потом покер — и каждую раздачу ведёт как эксперимент с известной погрешностью. Спокойная, любопытная, и сдвинуть её очень трудно.',
    },
    sidle: {
      short: 'Сайдл', gen: 'Сайдла', full: 'Эрик Сайдл', nickname: 'Молчун',
      bio: 'Сидит за столом дольше, чем кто-либо помнит, и сказал за всё это время слов десять. Ждёт, ждёт — а потом одним тихим ходом забирает весь банк.',
    },
    selfbest: {
      short: 'Селфбест', gen: 'Селфбест', full: 'Ванесса Селфбест', nickname: 'Молот', female: true,
      bio: 'Тихая на слова и громкая на фишки. Ставит больше банка ровно тогда, когда вам этого меньше всего хочется, — и уже посчитала, почему это работает.',
    },
  };
  // Английские имена со стола → ключ персонажа (для журнала раздачи и строк сервера).
  const EN = {
    'Phil Hellmouth': 'hellmouth', 'Daniel Negreanoo': 'negreanoo', 'Phil Ivory': 'ivory',
    'Tom Dwarn': 'dwarn', 'Chris Moneytaker': 'moneytaker', 'Jennifer Harmless': 'harmless',
    'Gus Handsome': 'handsome', 'Liv Boree': 'boree', 'Erik Sidle': 'sidle', 'Vanessa Selfbest': 'selfbest',
    Hellmouth: 'hellmouth', Negreanoo: 'negreanoo', Ivory: 'ivory', Dwarn: 'dwarn', Moneytaker: 'moneytaker', Harmless: 'harmless',
    Handsome: 'handsome', Boree: 'boree', Sidle: 'sidle', Selfbest: 'selfbest',
  };
  const CAST_EN = { 'Norman Chatt': 'Норман Чатт', 'Kara Spott': 'Кара Спотт', Norman: 'Норман', Kara: 'Кара' };

  const person = (key) => PEOPLE[key] || null;
  const female = (key) => !!(PEOPLE[key] && PEOPLE[key].female);
  // Род по игроку: g(key, 'выбил', 'выбила').
  const g = (key, m, f) => (female(key) ? f : m);
  // Карточка персонажа из снимка (emoji, color, …) с русскими именем, ником и биографией.
  const who = (key, base) => (PEOPLE[key] ? { ...base, ...PEOPLE[key] } : base);
  const short = (key, fallback) => (PEOPLE[key] ? PEOPLE[key].short : fallback);
  const full = (key, fallback) => (PEOPLE[key] ? PEOPLE[key].full : fallback);
  // Английское имя из строки сервера → русское той же длины (полное → полное).
  const nameEn = (name) => {
    const key = EN[name];
    if (key) return name.includes(' ') ? PEOPLE[key].full : PEOPLE[key].short;
    return CAST_EN[name] || name;
  };
  const NAME_RE = new RegExp(
    [...Object.keys(EN), ...Object.keys(CAST_EN)].sort((a, b) => b.length - a.length).join('|'), 'g');
  const names = (s) => String(s).replace(NAME_RE, nameEn);

  // Числа: 10 000 с неразрывным пробелом, как toLocaleString('ru-RU'), но без
  // надежды на ICU браузера в контейнере эфира.
  const NBSP = ' ';
  const chips = (n) => {
    const v = Math.round(Math.abs(n));
    const s = String(v).replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
    return n < 0 && v ? `-${s}` : s;
  };
  // «1,350» в строке сервера → «1 350».
  const nums = (s) => String(s).replace(/\d{1,3}(?:,\d{3})+/g, (m) => m.replace(/,/g, NBSP));
  // Склонение по числу: plural(5, 'раздача', 'раздачи', 'раздач').
  const plural = (n, one, few, many) => {
    const a = Math.abs(n) % 100;
    const b = a % 10;
    if (a > 10 && a < 20) return many;
    if (b === 1) return one;
    if (b >= 2 && b <= 4) return few;
    return many;
  };
  const count = (n, one, few, many) => `${n} ${plural(n, one, few, many)}`;
  const lower = (s) => (s ? s[0].toLowerCase() + s.slice(1) : s);
  const place = (n) => `${n}-е`;

  // ----------------------------------------------------------- руки словами
  // Ранги: именительный, родительный, мн. именительный, мн. родительный, мн. предложный.
  const RANK_EN = ['Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Jack', 'Queen', 'King', 'Ace'];
  const RANK = [
    ['двойка', 'двойки', 'двойки', 'двоек', 'двойках'],
    ['тройка', 'тройки', 'тройки', 'троек', 'тройках'],
    ['четвёрка', 'четвёрки', 'четвёрки', 'четвёрок', 'четвёрках'],
    ['пятёрка', 'пятёрки', 'пятёрки', 'пятёрок', 'пятёрках'],
    ['шестёрка', 'шестёрки', 'шестёрки', 'шестёрок', 'шестёрках'],
    ['семёрка', 'семёрки', 'семёрки', 'семёрок', 'семёрках'],
    ['восьмёрка', 'восьмёрки', 'восьмёрки', 'восьмёрок', 'восьмёрках'],
    ['девятка', 'девятки', 'девятки', 'девяток', 'девятках'],
    ['десятка', 'десятки', 'десятки', 'десяток', 'десятках'],
    ['валет', 'валета', 'вальты', 'вальтов', 'вальтах'],
    ['дама', 'дамы', 'дамы', 'дам', 'дамах'],
    ['король', 'короля', 'короли', 'королей', 'королях'],
    ['туз', 'туза', 'тузы', 'тузов', 'тузах'],
  ];
  const one = (w) => RANK_EN.findIndex((r) => r.toLowerCase() === String(w).toLowerCase());
  const many = (w) => {
    const x = String(w).toLowerCase();
    return RANK_EN.findIndex((r) => (r === 'Six' ? 'sixes' : `${r.toLowerCase()}s`) === x);
  };
  const HANDS = [
    [/^Royal Flush$/i, () => 'Роял-флеш'],
    [/^(\w+)-High Straight Flush$/i, (a) => one(a) >= 0 && `Стрит-флеш до ${RANK[one(a)][1]}`],
    [/^Straight Flush, (\w+)[ -]high$/i, (a) => one(a) >= 0 && `Стрит-флеш до ${RANK[one(a)][1]}`],
    [/^(\w+)-High Straight$/i, (a) => one(a) >= 0 && `Стрит до ${RANK[one(a)][1]}`],
    [/^Straight, (\w+)[ -]high$/i, (a) => one(a) >= 0 && `Стрит до ${RANK[one(a)][1]}`],
    [/^(\w+)-High Flush$/i, (a) => one(a) >= 0 && `Флеш до ${RANK[one(a)][1]}`],
    [/^Flush, (\w+)[ -]high$/i, (a) => one(a) >= 0 && `Флеш до ${RANK[one(a)][1]}`],
    [/^Full House, (\w+) full of (\w+)$/i, (a, b) => many(a) >= 0 && many(b) >= 0 && `Фулл-хаус: ${RANK[many(a)][2]} на ${RANK[many(b)][4]}`],
    [/^Four (\w+)$/i, (a) => many(a) >= 0 && `Каре ${RANK[many(a)][3]}`],
    [/^Three (\w+)$/i, (a) => many(a) >= 0 && `Сет ${RANK[many(a)][3]}`],
    [/^Two Pair, (\w+) and (\w+)$/i, (a, b) => many(a) >= 0 && many(b) >= 0 && `Две пары: ${RANK[many(a)][2]} и ${RANK[many(b)][2]}`],
    [/^Pair of (\w+)$/i, (a) => many(a) >= 0 && `Пара ${RANK[many(a)][3]}`],
    [/^(\w+) High$/i, (a) => one(a) >= 0 && `Старшая карта: ${RANK[one(a)][0]}`],
    [/^High Card, (\w+)$/i, (a) => one(a) >= 0 && `Старшая карта: ${RANK[one(a)][0]}`],
  ];
  function hand(text) {
    const s = String(text || '').trim();
    if (!s) return '';
    for (const [re, fn] of HANDS) {
      const m = s.match(re);
      if (!m) continue;
      const out = fn(...m.slice(1));
      if (out) return out;
    }
    return s;
  }
  // Коротко — для ярлыка у места рядом с выигрышем: «Фулл-хаус», «Две пары»
  // (подробности — в строке итога под бордом).
  function handShort(text) {
    const full = hand(text);
    return /^(Фулл-хаус|Две пары):/.test(full) ? full.split(':')[0] : full;
  }

  // ------------------------------------------------------------ ходы и журнал
  // Последний ход на плашке места (src/table.cpp: last_action английского стола).
  function action(text, key) {
    const s = String(text || '');
    const m = s.match(/^(Fold|Check|Left|Call|Bet|Raise to|All-in|SB|BB)(?: (.+))?$/);
    if (!m) return nums(s);
    const word = { Fold: 'Фолд', Check: 'Чек', Left: g(key, 'Ушёл', 'Ушла'), Call: 'Колл', Bet: 'Бет', 'Raise to': 'Рейз до', 'All-in': 'Олл-ин', SB: 'МБ', BB: 'ББ' }[m[1]];
    return m[2] ? `${word} ${nums(m[2])}` : word;
  }

  const STREET = { Flop: 'Флоп', Turn: 'Тёрн', River: 'Ривер' };
  const MOVE = { folds: 'фолд', checks: 'чек', 'calls all-in': 'олл-ин, колл', calls: 'колл', 'all-in': 'олл-ин', bets: 'бет', 'raises to': 'рейз до' };
  const POTS = { 'the pot': 'банк', 'the main pot': 'основной банк', 'the side pot': 'побочный банк' };
  const keyOf = (name) => EN[name] || '';
  const blindsText = (s) => nums(s).replace(/, ante /, ', анте ');
  // Строка журнала раздачи (хайлайты перерыва): ход, улица, кто забрал банк, объявления турнира.
  function logLine(text) {
    const s = String(text || '');
    let m;
    if ((m = s.match(/^Hand #(\d+)$/))) return `Раздача №${m[1]}`;
    if ((m = s.match(/^(Flop|Turn|River): (.*)$/))) return `${STREET[m[1]]}: ${m[2]}`;
    if ((m = s.match(/^(.+?): (folds|checks|calls all-in|calls|all-in|bets|raises to)(?: ([\d,]+))?$/))) {
      return `${nameEn(m[1])}: ${MOVE[m[2]]}${m[3] ? ` ${nums(m[3])}` : ''}`;
    }
    if ((m = s.match(/^(.+) (wins|split) (the pot|the main pot|the side pot) ([\d,]+)(?: — (.+))?$/))) {
      const who = m[1].split(', ').map(nameEn).join(', ');
      return `${who} ${m[2] === 'split' ? 'делят' : 'забирает'} ${POTS[m[3]]} ${nums(m[4])}${m[5] ? ` — ${lower(hand(m[5]))}` : ''}`;
    }
    if ((m = s.match(/^Level (\d+): blinds (.+)$/))) return `Уровень ${m[1]}: блайнды ${blindsText(m[2])}`;
    if ((m = s.match(/^(.+) is eliminated in (\d+)(?:st|nd|rd|th) place(?: by (.+?))?(, who collects the bounty)?$/))) {
      const by = m[3] ? `, ${g(keyOf(m[3]), 'выбил', 'выбила')} ${nameEn(m[3])}${m[4] ? ' и забирает награду' : ''}` : '';
      return `${nameEn(m[1])} ${g(keyOf(m[1]), 'выбыл', 'выбыла')} — ${place(+m[2])} место${by}`;
    }
    if ((m = s.match(/^Heads-up for the title: (.+) vs (.+)$/))) return `Хедз-ап за титул: ${nameEn(m[1])} против ${nameEn(m[2])}`;
    if ((m = s.match(/^(.+) wins (Event #.+?)!?$/))) return `${nameEn(m[1])} выигрывает ${lower(title(m[2]))}!`;
    if ((m = s.match(/^(.+) sits out$/))) return `${nameEn(m[1])} ${g(keyOf(m[1]), 'отошёл', 'отошла')} от стола`;
    if ((m = s.match(/^(.+) leaves the table$/))) return `${nameEn(m[1])} встаёт из-за стола`;
    if ((m = s.match(/^(.+) sits down with ([\d,]+)$/))) return `${nameEn(m[1])} садится с ${nums(m[2])}`;
    return nums(names(s));
  }

  // ------------------------------------------------------------ турнир
  const FORMATS = {
    Classic: 'Классика', Turbo: 'Турбо', 'Deep Stack': 'Глубокие стеки', 'Heads-Up Duel': 'Дуэль один на один',
    'Hyper Turbo': 'Гипертурбо', 'Mystery Stacks': 'Стеки вслепую', 'Bounty Hunter': 'Охота за головами', 'Full Ring': 'Полный стол',
    classic: 'Классика', turbo: 'Турбо', deep: 'Глубокие стеки', duel: 'Дуэль один на один', hyper: 'Гипертурбо',
    mystery: 'Стеки вслепую', bounty: 'Охота за головами', fullring: 'Полный стол',
  };
  // Механика формата одной строкой (Format.blurb в src/tournament.cpp) — по ключу формата.
  const BLURBS = {
    classic: 'Шестеро за столом, обычный фризаут.', turbo: 'Блайнды растут каждые пять раздач.',
    duel: 'Один на один: двое за столом, прятаться негде.', hyper: 'Короткие стеки, блайнды каждые три раздачи. Сплошное давление.',
    mystery: 'Стартовые стеки — жребием, от 5 000 до 15 000.', deep: 'Глубокие стеки: 150 больших блайндов на игру.',
    bounty: 'За каждый нокаут — очко серии сверху.', fullring: 'Все десять игроков за одним столом.',
  };
  const blurb = (key, en) => BLURBS[key] || en || '';
  const format = (s) => FORMATS[s] || s || '';
  // «Event #3 · Classic» (src/tournament.cpp Title) → «Турнир №3 · Классика».
  function title(s) {
    const m = String(s || '').match(/^Event #(\d+)(?: · (.+))?$/);
    return m ? `Турнир №${m[1]}${m[2] ? ` · ${format(m[2])}` : ''}` : String(s || '');
  }
  const series = (s) => (!s || s === 'AI Poker Night' ? 'Покерная ночь ИИ' : s);

  // Причина паузы арены (arena/agents.py pause_reason).
  const REASONS = {
    'no OpenRouter key yet': 'ещё нет ключа OpenRouter',
    'the daily budget is spent, back after midnight UTC': 'дневной бюджет кончился, вернёмся после полуночи по UTC',
    "the players' brains are out of credit": 'у игроков кончились деньги на мозги',
  };
  const reason = (s) => REASONS[s] || 'игроки отдыхают';

  // Настроение на турнир (arena/spirit.py MOODS): «Сегодня: …», по роду игрока.
  const VIBES = {
    relaxed: ['спокоен', 'спокойна'],
    confident: ['уверен в себе', 'уверена в себе'],
    cocky: ['самоуверен', 'самоуверенна'],
    fired_up: ['рвётся в бой'],
    lucky: ['чувствует удачу'],
    playful: ['в игривом настроении'],
    focused: ['собран', 'собрана'],
    cautious: ['осторожен', 'осторожна'],
    rattled: ['выбит из колеи', 'выбита из колеи'],
    nervous: ['нервничает'],
    grumpy: ['не в духе'],
    bored: ['скучает'],
    tired: ['устал', 'устала'],
    revenge: ['жаждет реванша'],
  };
  function vibe(key, mood) {
    const v = VIBES[mood && mood.vibe];
    if (!v) return '';
    let text = female(key) && v[1] ? v[1] : v[0];
    if (mood.vibe === 'revenge' && PEOPLE[mood.vibeVs]) text += ` у ${PEOPLE[mood.vibeVs].gen}`;
    return text;
  }
  // Плашка тильта под лицом (tv-fx.js), по уровню 1–3.
  const tilt = (key, level) => ['', g(key, 'раздражён', 'раздражена'), 'тильтует', 'ТИЛЬТ'][level] || '';

  // Неизменный текст страницы (tv.html) — один раз, до первого снимка.
  function page() {
    const set = (id, text) => {
      const node = document.getElementById(id);
      if (node) node.textContent = text;
    };
    set('bug-title', 'Покерная ночь ИИ');
    set('live', '● ЭФИР');
    set('sound', '🔇 Включить комментарий');
  }

  if (RU) {
    document.documentElement.lang = 'ru';
    document.title = 'Покерная ночь ИИ';
    const desc = document.querySelector('meta[name="description"]');
    if (desc) desc.setAttribute('content', 'Шесть легенд покера — лёгкие пародии, за которых играет ИИ, — за одним столом безлимитного холдема. Вы видите все карты, они — нет.');
  }

  return {
    person, female, g, who, short, full, names, chips, nums, plural, count, lower, place,
    hand, handShort, action, logLine, title, format, blurb, series, reason, vibe, tilt, page,
  };
})();
