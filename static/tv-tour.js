'use strict';

// Турнир на трансляции. Во время игры — значок турнира в углу, бегущая строка
// сверху (серия, что дальше, дуэль, нокауты, кто отдыхает), плашки о событиях
// (старт с механикой формата, уровень, вылет, хедз-ап, чемпион) и карточки
// справа — таблица серии и «что дальше», когда о них говорит комментатор.
// В перерыве — экран на весь кадр: расписание с составом, итоги, хайлайты,
// таблица серии, гонка серии графиком. Сцену выбирает комментатор: у его
// реплики есть поле scene, и экран меняется в тот миг, когда реплика начинает
// звучать. Сам экран ничего не показывает молча (25.09, хозяин: что показали —
// о том и говорят): замолчал — через полминуты снова расписание.
//
// Пользуется помощниками tv.js ($, el, chips, who, cardNode) — те объявлены
// в общей области видимости страницы.

const Tour = (() => {
  const KINDS = RU ? {
    final: 'Решающая раздача', suckout: 'Бэд-бит', cooler: 'Кулер', bluff: 'Большой блеф',
    herocall: 'Геройский колл', knockout: 'Нокаут', bigpot: 'Огромный банк',
  } : {
    final: 'The Winning Hand', suckout: 'Bad Beat', cooler: 'Cooler', bluff: 'Big Bluff',
    herocall: 'Hero Call', knockout: 'Knockout', bigpot: 'Monster Pot',
  };
  // ?lang=ru: названия турниров и серии, руки и журнал с английского стола — по-русски (tv-ru.js).
  const T = RU ? Ru.title : (s) => s;
  const series = RU ? Ru.series : (s) => s;
  const SOON = RU ? 'Скоро начнём' : 'Starting soon';
  const CASTER_HOLD_MS = 25000;    // сцену комментатора держим хотя бы столько, потом — расписание
  const TICK_MS = 8000;            // сколько висит одна строка бегущей строки

  let tour = null;
  let prevPhase = null;
  let skew = 0;
  let scene = 'schedule';
  let sceneAt = 0;
  let sceneByCaster = false;
  let lastEvent = -1;
  let bannerTimer = 0;
  let drawnKey = '';

  // /tv?scene=results — держать одну сцену перерыва без анимации (проверить вёрстку).
  const FORCED = new URLSearchParams(location.search).get('scene');
  const root = el('div', { id: 'tour-break', class: 'tb' });
  const banner = el('div', { id: 'tour-banner', class: 'tbanner' });
  const ticker = el('div', { id: 'ticker', class: 'ticker' });
  if (FORCED) root.classList.add('still');
  document.getElementById('stage').append(root, ticker);
  document.querySelector('.table-area').append(banner);

  const now = () => Date.now() + skew;
  const pad = (n) => String(n).padStart(2, '0');
  const utc = (ms) => {
    const d = new Date(ms);
    return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
  };
  const mmss = (ms) => {
    const s = Math.max(0, Math.round(ms / 1000));
    return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
  };
  const minutes = (ms) => `${Math.max(1, Math.round(ms / 60000))} ${RU ? 'мин' : 'min'}`;
  const blinds = (l) => `${chips(l.sb)}/${chips(l.bb)}${l.ante ? ` · ${RU ? 'анте' : 'ante'} ${chips(l.ante)}` : ''}`;
  const face = (key, name) => {
    const p = who(key);
    return el('span', { class: 'tface' }, el('span', { class: 'temo', style: { background: p.color }, text: p.emoji }),
      el('span', { class: 'tnm', text: (RU && name ? Ru.full(key, Ru.names(name)) : name) || p.short }));
  };
  const shortName = (key, name) => (who(key).short && who(key).short !== key ? who(key).short : name);
  const fmtTitle = (s) => (RU ? Ru.format(s.formatTitle || s.format) : s.formatTitle || s.format || '');
  const blurbOf = (s) => (RU ? Ru.blurb(s.format, s.blurb) : s.blurb || '');
  const players = (n) => (RU ? Ru.count(n, 'игрок', 'игрока', 'игроков') : `${n} players`);
  // Повод дуэли словами: английский текст сервера или по виду повода по-русски.
  function matchupText(ev) {
    if (!ev || !ev.matchupText) return '';
    if (!RU) return ev.matchupText;
    const [a, b] = (ev.lineup || []).map((k) => who(k).short);
    const vs = a && b ? `${a} против ${b}` : '';
    if (ev.matchup === 'rematch') return `Реванш прошлого финала: ${vs}`;
    if (ev.matchup === 'title') return `Бой лидеров серии: ${vs}`;
    return `Дуэль: ${vs}`;
  }

  // ------------------------------------------------------------ во время игры

  function renderRunning() {
    const lv = tour.level || {};
    $('bug-title').textContent = T(tour.event.title);
    if (RU) {
      $('bug-level').textContent = `Уровень ${lv.n} · ещё ${Ru.count(lv.handsLeft, 'раздача', 'раздачи', 'раздач')}`;
      $('meta').replaceChildren('Блайнды ', el('b', { text: blinds(lv) }), ' · осталось ', el('b', { text: String(tour.left) }), ` из ${tour.entrants}`);
      return;
    }
    $('bug-level').textContent = `Level ${lv.n} · ${lv.handsLeft} hand${lv.handsLeft === 1 ? '' : 's'} to next`;
    $('meta').replaceChildren('Blinds ', el('b', { text: blinds(lv) }), ' · ', el('b', { text: String(tour.left) }), ` of ${tour.entrants} left`);
  }

  // ------------------------------------------------------------ бегущая строка
  // Сверху справа от значка: одна строка за раз, каждые TICK_MS следующая.
  let tickAt = 0;
  let tickIndex = -1;
  let tickSig = '';

  function tickerItems(room) {
    const items = [];  // [вид, ярлык, узлы, подпись для «не перерисовывать зря»]
    const rows = tour.standings || [];
    if (rows.length) {
      const top = rows.slice(0, room > 500 ? 3 : 2);
      items.push(['series', RU ? 'Серия' : 'Series', () => top.map((r, k) => el('span', { class: 'tk' },
        el('i', { text: String(k + 1) }), miniFace(r.key, 20), el('span', { text: shortName(r.key, r.name) }), el('b', { text: String(r.points) }))),
      top.map((r) => r.key + r.points).join()]);
    }
    const ev = tour.event || {};
    if (ev.matchupText) items.push(['duel', RU ? 'Дуэль' : 'Duel', () => [matchupText(ev)], ev.matchupText]);
    if (ev.bounty) {
      const hunters = (tour.players || []).filter((x) => x.kos > 0).sort((a, b) => b.kos - a.kos).slice(0, 3);
      items.push(['bounty', RU ? 'Нокауты' : 'Bounties', () => (hunters.length
        ? hunters.map((x) => el('span', { class: 'tk' }, miniFace(x.key, 20), el('span', { text: shortName(x.key, x.name) }), el('b', { text: `🎯${x.kos}` })))
        : [RU ? 'Пока никто никого не выбил' : 'No heads taken yet']), hunters.map((x) => x.key + x.kos).join()]);
    }
    const next = (tour.schedule || [])[0];
    if (next) {
      items.push(['next', RU ? 'Дальше' : 'Up next', () => [el('b', { text: `${RU ? '№' : '#'}${next.no} ${fmtTitle(next)}` }),
        ` · ${players(next.field)} · ${next.approx ? '~' : ''}${utc(next.at)}`], `${next.no}${next.at}`]);
    }
    const out = tour.sittingOut || [];
    if (out.length) items.push(['out', RU ? 'Отдыхают' : 'Sitting out', () => [out.map((k) => who(k).short).join(' · ')], out.join()]);
    return items;
  }

  // Строка встаёт между значком турнира и LIVE: значок бывает длинным (формат, по-русски).
  function placeTicker() {
    const bug = $('bug');
    const live = $('live');
    const left = bug.offsetLeft + bug.offsetWidth + 14;
    const right = live.offsetParent.offsetLeft + live.offsetLeft - 14;
    Object.assign(ticker.style, { left: `${left}px`, right: 'auto', maxWidth: `${Math.max(200, right - left)}px` });
    return right - left;
  }

  function renderTicker() {
    const room = tour && tour.phase === 'running' ? placeTicker() : 0;
    const items = room ? tickerItems(room) : [];
    ticker.classList.toggle('on', items.length > 0);
    if (!items.length) return;
    const t = performance.now();
    if (tickIndex < 0 || t - tickAt >= TICK_MS) {
      tickAt = t;
      tickIndex++;
    }
    const [kind, label, body, sig] = items[tickIndex % items.length];
    const full = `${kind}|${sig}|${room > 500}`;
    if (full === tickSig) return;
    tickSig = full;
    ticker.replaceChildren(el('span', { class: 'tl', text: label }), el('span', { class: 'tb2' }, ...body()));
  }
  setInterval(renderTicker, 1000);

  // ------------------------------------------------ карточки справа (по реплике)

  function side(scene) {
    if (!tour) return null;
    if (scene === 'standings') return standingsSide();
    if (scene === 'schedule') return scheduleSide();
    return null;
  }

  // Таблица серии: полоса — очки от лидера; кто сейчас за столом — ярче.
  function standingsSide() {
    const rows = (tour.standings || []).slice(0, ring === 10 ? 6 : 7);
    if (!rows.length) return null;
    const here = new Set((tour.players || []).filter((x) => !x.place).map((x) => x.key));
    const top = Math.max(1, rows[0].points);
    return el('div', { class: 'sside' },
      el('h3', { text: RU ? `Серия · ${Ru.count(tour.played, 'турнир', 'турнира', 'турниров')}` : `Series standings · ${tour.played} events` }),
      ...rows.map((r, k) => el('div', { class: `srw${here.has(r.key) ? ' here' : ''}` },
        el('div', { class: 'pl', text: String(k + 1) }),
        el('div', { class: 'fc' }, miniFace(r.key, 24)),
        el('div', { class: 'nm', text: shortName(r.key, r.name) }),
        el('div', { class: 'bar' }, el('i', { style: { width: `${Math.max(4, Math.round((r.points / top) * 100))}%`, background: who(r.key).color } })),
        el('div', { class: 'pt', text: String(r.points) }))));
  }

  // Что дальше: три ближайших турнира — время, формат, сколько игроков и механика.
  function scheduleSide() {
    const list = (tour.schedule || []).slice(0, 3);
    if (!list.length) return null;
    return el('div', { class: 'nside' },
      el('h3', { text: RU ? 'Дальше в эфире' : 'Coming up' }),
      ...list.map((x) => el('div', { class: 'nrow' },
        el('div', { class: 'time', text: `${x.approx ? '~' : ''}${utc(x.at).replace(' UTC', '')}` }),
        el('div', {},
          el('div', { class: 'what' }, el('b', { text: RU ? `№${x.no}` : `#${x.no}` }), ` ${fmtTitle(x)}`),
          el('div', { class: 'info' }, players(x.field), el('span', { class: 'bl', text: ` · ${blurbOf(x)}` }))))));
  }

  function ordinal(n) {
    if (RU) return Ru.place(n);
    const t = n % 100;
    if (t >= 11 && t <= 13) return `${n}th`;
    return n + ({ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th');
  }

  function showEvents() {
    const events = tour.events || [];
    if (lastEvent < 0) {
      lastEvent = events.reduce((m, e) => Math.max(m, e.id), 0);
      return;
    }
    const fresh = events.filter((e) => e.id > lastEvent);
    if (!fresh.length) return;
    lastEvent = fresh[fresh.length - 1].id;
    const e = fresh[fresh.length - 1];
    const d = e.data || {};
    let big = '';
    let small = '';
    let cls = e.kind;
    if (RU) {
      [big, small] = eventRu(e.kind, d);
      if (!big) return;
    } else if (e.kind === 'level') {
      big = `Level ${d.level}`;
      small = `Blinds ${blinds(d.blinds || {})}${d.anteStarts ? ' — antes begin' : ''}`;
    } else if (e.kind === 'bust') {
      big = `${shortName(d.key, d.name)} is out`;
      small = `${ordinal(d.place)} place${d.byName ? ` · knocked out by ${shortName(d.by, d.byName)}` : ''}${d.bounty ? ` · 🎯${d.byKos}` : ''}`;
    } else if (e.kind === 'headsup') {
      big = 'Heads-up';
      small = (d.keys || []).map((k) => who(k).short).join(' vs ');
    } else if (e.kind === 'winner') {
      big = `🏆 ${shortName(d.key, d.name)}`;
      small = `wins ${d.title}`;
    } else if (e.kind === 'start') {
      // Необычный формат — крупно его имя и механика, дуэль — ещё и повод.
      const plain = !d.format || d.format === 'classic';
      big = plain ? 'Shuffle up and deal' : d.formatTitle || d.title;
      small = d.matchupText || (plain ? `${d.title} · ${chips(d.stack)} chips · blinds ${blinds(d.level || {})}` : `${d.title} · ${d.blurb || ''}`);
    } else {
      return;
    }
    banner.className = `tbanner on ${cls}`;
    banner.replaceChildren(el('div', { class: 'big', text: big }), el('div', { class: 'small', text: small }));
    clearTimeout(bannerTimer);
    bannerTimer = setTimeout(() => banner.classList.remove('on'), e.kind === 'start' ? 9000 : 6500);
  }

  // Плашка события по-русски: из полей data, не из английского текста события.
  function eventRu(kind, d) {
    if (kind === 'level') return [`Уровень ${d.level}`, `Блайнды ${blinds(d.blinds || {})}${d.anteStarts ? ' — в игре анте' : ''}`];
    if (kind === 'bust') {
      return [`${shortName(d.key, d.name)} выбывает`,
        `${ordinal(d.place)} место${d.byName ? ` · ${Ru.g(d.by, 'выбил', 'выбила')} ${shortName(d.by, d.byName)}` : ''}${d.bounty ? ` · 🎯${d.byKos}` : ''}`];
    }
    if (kind === 'headsup') return ['Хедз-ап', (d.keys || []).map((k) => who(k).short).join(' против ')];
    if (kind === 'winner') return [`🏆 ${shortName(d.key, d.name)}`, `выигрывает ${Ru.lower(T(d.title))}`];
    if (kind === 'start') {
      if (d.format && d.format !== 'classic') {
        return [Ru.format(d.format), d.matchupText ? matchupText({ ...d, lineup: d.keys }) : `${T(d.title)} · ${Ru.blurb(d.format, d.blurb)}`];
      }
      return ['Тасуем и сдаём!', `${T(d.title)} · по ${chips(d.stack)} ${Ru.plural(d.stack, 'фишке', 'фишки', 'фишек')} · блайнды ${blinds(d.level || {})}`];
    }
    return ['', ''];
  }

  // ------------------------------------------------------------------ перерыв

  // Итоги, хайлайты, таблицу и гонку серии экран показывает только под слова
  // комментатора; договорили — через CASTER_HOLD_MS снова расписание.
  function pickScene() {
    if (FORCED) {
      scene = FORCED;
      return;
    }
    if (scene === 'schedule' || performance.now() - sceneAt < CASTER_HOLD_MS) return;
    sceneByCaster = false;
    sceneAt = performance.now();
    scene = 'schedule';
  }

  function scheduleScene() {
    const next = (tour.schedule || [])[0] || {};
    const left = (tour.startsAt || next.at || 0) - now();
    // Кто играет — состав, набранный сервером на этот турнир; нет его — все.
    const fields = next.lineup || (tour.event && tour.event.lineup) || Object.keys((state && state.profiles) || {});
    const duel = matchupText(tour.event);
    const leader = (tour.standings || [])[0];
    const last = tour.last;
    return el('div', { class: 'tsched' },
      el('div', { class: 'tnext' },
        el('div', { class: 'tlabel', text: RU ? `Следующий турнир · ${players(next.field || fields.length)}` : `Up next · ${players(next.field || fields.length)}` }),
        el('div', { class: 'ttitle', text: T(next.title || '') }),
        el('div', { class: 'tcount', id: 'tour-count', text: left > 1000 ? mmss(left) : SOON }),
        el('div', { class: 'tat', text: next.at ? (RU ? `Первая раздача в ${utc(next.at)}` : `Cards in the air at ${utc(next.at)}`) : '' }),
        el('div', { class: 'tfacts', text: !next.stack ? ''
          : RU ? `${next.mystery ? 'стеки жребием' : `по ${chips(next.stack)} ${Ru.plural(next.stack, 'фишке', 'фишки', 'фишек')}`} · блайнды растут ${next.handsPerLevel === 1 ? 'каждую раздачу'
            : `каждые ${Ru.count(next.handsPerLevel, 'раздачу', 'раздачи', 'раздач')}`} · фризаут, без докупок`
            : `${next.mystery ? 'stacks drawn at random' : `${chips(next.stack)} chips each`} · blinds up every ${next.handsPerLevel} hands · freezeout, no rebuys` }),
        next.format && next.format !== 'classic' ? el('div', { class: 'tmech', text: duel || blurbOf(next) }) : '',
        el('div', { class: `tfield${fields.length === 2 ? ' duel' : ''}` }, ...fields.map((k, i) => (fields.length === 2 && i === 1
          ? [el('span', { class: 'tvs', text: RU ? 'против' : 'vs' }), face(k)] : face(k))).flat()),
        el('div', { class: 'tfoot' },
          last ? el('div', {}, el('span', { class: 'muted', text: RU ? 'Прошлый чемпион ' : 'Last winner ' }), face(last.winner, last.winnerName),
            el('span', { class: 'muted', text: ` · ${T(last.title)}` })) : '',
          leader ? el('div', {}, el('span', { class: 'muted', text: RU ? 'Лидер серии ' : 'Series leader ' }), face(leader.key, leader.name),
            el('span', { class: 'muted', text: RU ? ` · ${Ru.count(leader.points, 'очко', 'очка', 'очков')}, ${Ru.count(leader.wins, 'победа', 'победы', 'побед')}`
              : ` · ${leader.points} pts, ${leader.wins} win${leader.wins === 1 ? '' : 's'}` })) : '')),
      el('div', { class: 'tcol' },
        el('section', { class: 'tcard' },
          el('h3', { text: RU ? 'Расписание' : 'Schedule' }),
          ...(tour.schedule || []).map((s, i) => el('div', { class: `trow${i === 0 ? ' first' : ''}` },
            el('div', { class: 'time', text: `${s.approx ? '~' : ''}${utc(s.at).replace(' UTC', '')}` }),
            RU ? el('div', { class: 'what' }, el('b', { text: `Турнир №${s.no}` }), ` · ${Ru.format(s.formatTitle)}`)
              : el('div', { class: 'what' }, el('b', { text: `Event #${s.no}` }), ` · ${s.formatTitle}`),
            el('div', { class: 'info', text: `${players(s.field)} · ${chips(s.stack)}` })))),
        el('section', { class: 'tcard' },
          el('h3', {}, RU ? 'Структура ' : 'Structure ', el('span', { class: 'hint', text: T(next.title || '') })),
          el('div', { class: 'tstruct' }, ...(tour.structure || []).slice(0, 10).map((l) => el('div', { class: 'lv' },
            el('span', { class: 'n', text: RU ? `${l.n}.` : `L${l.n}` }), el('span', { text: blinds(l) })))))));
  }

  function resultsScene() {
    const r = tour.last;
    if (!r) return scheduleScene();
    const [first, ...rest] = r.places || [];
    const p = who(first.key);
    const byName = (key) => (r.places.find((x) => x.key === key) || {}).name || key;
    return el('div', { class: 'tresults' },
      el('div', { class: 'twin' },
        el('div', { class: 'tlabel', text: RU ? `${T(r.title)} · Итоги` : `${r.title} · Final results` }),
        el('div', { class: 'trophy', text: '🏆' }),
        el('div', { class: 'wemo', style: { background: p.color }, text: p.emoji }),
        el('div', { class: 'wname', text: RU ? Ru.full(first.key, first.name) : first.name }),
        p.nickname ? el('div', { class: 'wnick', text: RU ? `«${p.nickname}»` : `“${p.nickname}”` }) : '',
        el('div', { class: 'wfacts', text: RU
          ? `Чемпион за ${Ru.count(r.hands, 'раздачу', 'раздачи', 'раздач')} · ${minutes(r.endedAt - r.startedAt)} · +${Ru.count(first.points, 'очко', 'очка', 'очков')} в серию${first.kos ? ` · 🎯${first.kos}` : ''}`
          : `Champion after ${r.hands} hands · ${minutes(r.endedAt - r.startedAt)} · +${first.points} series points${first.kos ? ` · 🎯${first.kos}` : ''}` })),
      el('div', { class: 'tplaces' },
        ...rest.map((x) => el('div', { class: 'prow' },
          el('div', { class: 'pp', text: ordinal(x.place) }),
          face(x.key, x.name),
          el('div', { class: 'pby', text: (RU ? `раздача ${x.hand}${x.by ? ` · ${Ru.g(x.by, 'выбил', 'выбила')} ${shortName(x.by, byName(x.by))}` : ''}`
            : x.by ? `hand ${x.hand} · by ${shortName(x.by, byName(x.by))}` : `hand ${x.hand}`) + (x.kos ? ` · 🎯${x.kos}` : '') }),
          el('div', { class: 'ppts', text: `+${x.points}` })))));
  }

  function highlightScene(i) {
    const list = (tour.last && tour.last.highlights) || [];
    const h = list[i];
    if (!h) return scheduleScene();
    const shown = h.players.filter((p) => !p.folded || p.key === h.winner || p.key === h.loser);
    const board = [...h.board];
    while (board.length < 5) board.push('');
    const boardBox = el('div', { class: 'hboard' });
    boardBox.replaceChildren(...board.map((c) => cardNode(c)));
    return el('div', { class: 'thl' },
      el('div', { class: 'thead' },
        el('div', { class: 'tlabel', text: RU ? `${T(tour.last.title)} · момент ${i + 1} из ${list.length}` : `${tour.last.title} · Highlight ${i + 1} of ${list.length}` }),
        el('div', { class: 'ttitle', text: KINDS[h.kind] || (RU ? 'Большая раздача' : 'Big Hand') }),
        el('div', { class: 'tsub', text: RU ? `Раздача ${h.hand} · уровень ${h.level} · блайнды ${blinds(h)} · банк ${chips(h.pot)} (${Math.round(h.potBb)} ББ)`
          : `Hand ${h.hand} · Level ${h.level} · Blinds ${blinds(h)} · Pot ${chips(h.pot)} (${Math.round(h.potBb)} BB)` })),
      boardBox,
      el('div', { class: 'hplayers' }, ...shown.map((p) => {
        const delta = p.end - p.start;
        const box = el('div', { class: 'hcards' });
        box.replaceChildren(...p.cards.map((c) => cardNode(c, p.folded || p.mucked ? 'dim' : '')));
        return el('div', { class: `hp${p.key === h.winner ? ' win' : ''}${p.end === 0 ? ' bust' : ''}` },
          face(p.key, p.name), box,
          el('div', { class: 'hh', text: RU ? (p.handName ? Ru.hand(p.handName) : p.folded ? Ru.g(p.key, 'сбросил', 'сбросила')
            : p.mucked ? Ru.g(p.key, 'не показал', 'не показала') : '')
            : p.handName || (p.folded ? 'folded' : p.mucked ? 'mucked' : '') }),
          typeof p.equity === 'number' ? el('div', { class: 'heq', text: `${Math.round(p.equity * 100)}% ${RU ? 'в момент олл-ина' : 'when the money went in'}` }) : '',
          el('div', { class: `hd ${delta > 0 ? 'up' : delta < 0 ? 'down' : ''}`, text: `${delta > 0 ? '+' : delta < 0 ? '−' : ''}${chips(Math.abs(delta))}${p.end === 0
            ? (RU ? ` · ${Ru.g(p.key, 'выбыл', 'выбыла')}` : ' · eliminated') : ''}` }));
      })),
      el('div', { class: 'hacts' }, ...(h.actions || []).filter((a) => !a.startsWith('Hand #')).slice(-5).map((a) => el('div', { text: RU ? Ru.logLine(a) : a }))));
  }

  function standingsScene() {
    const rows = tour.standings || [];
    return el('div', { class: 'tstand' },
      el('section', { class: 'tcard wide' },
        RU ? el('h3', {}, `${series(tour.series)} · Таблица серии `, el('span', { class: 'hint',
          text: `${Ru.plural(tour.played, 'сыгран', 'сыграно', 'сыграно')} ${Ru.count(tour.played, 'турнир', 'турнира', 'турниров')}` }))
          : el('h3', {}, `${tour.series} · Series standings `, el('span', { class: 'hint', text: `${tour.played} event${tour.played === 1 ? '' : 's'} played` })),
        el('div', { class: 'srow shead' }, ...(RU ? ['#', 'игрок', 'турниры', 'победы', 'топ-2', 'ср.', 'очки']
          : ['#', 'player', 'events', 'wins', 'top 2', 'avg', 'points']).map((h) => el('div', { text: h }))),
        ...rows.slice(0, 10).map((r, k) => el('div', { class: `srow${rows.length > 8 ? ' tight' : ''}` },
          el('div', { class: 'pl', text: String(k + 1) }), face(r.key, r.name),
          el('div', { text: String(r.events) }), el('div', { class: 'wins', text: r.wins ? '🏆'.repeat(Math.min(r.wins, 4)) + (r.wins > 4 ? `×${r.wins}` : '') : '—' }),
          el('div', { text: String(r.top2) }), el('div', { text: r.avgPlace.toFixed(1) }), el('div', { class: 'pts', text: String(r.points) })))),
      el('section', { class: 'tcard' },
        el('h3', { text: RU ? 'Чемпионы' : 'Champions' }),
        ...(tour.history || []).slice(0, 7).map((r) => el('div', { class: 'crow' },
          el('div', { class: 'no', text: `${RU ? '№' : '#'}${r.no}` }), face(r.winner, RU ? '' : r.winnerName),
          el('div', { class: 'info', text: `${RU ? Ru.count(r.hands, 'раздача', 'раздачи', 'раздач') : `${r.hands} hands`} · ${utc(r.endedAt).replace(' UTC', '')}` })))));
  }

  // Гонка серии: очки лидеров нарастающим итогом после каждого из последних
  // турниров (tour.race с сервера). Цвет линии — цвет персонажа, а кто есть
  // кто — по лицу и имени у конца линии: цвета персонажей на графике не
  // различить одними глазами (проверено валидатором палитры), подпись — главная.
  function raceScene() {
    const race = tour.race || {};
    const lines = race.lines || [];
    const nos = race.events || [];
    if (lines.length < 2 || nos.length < 2) return standingsScene();
    const W = 1200;
    const H = 430;
    const L = 46;
    const R = 250;
    const TOP = 14;
    const BOT = 30;
    const all = lines.flatMap((x) => x.points);
    let lo = Math.floor(Math.min(...all) / 10) * 10;
    let hi = Math.ceil(Math.max(...all) / 10) * 10;
    if (hi - lo < 20) hi = lo + 20;
    const step = [10, 20, 25, 50, 100].find((v) => (hi - lo) / v <= 5) || 100;
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    const x = (i) => L + (i / (nos.length - 1)) * (W - L - R);
    const y = (v) => TOP + (1 - (v - lo) / (hi - lo)) * (H - TOP - BOT);
    const plot = svg('svg', { class: 'rchart', width: W, height: H, viewBox: `0 0 ${W} ${H}` });
    for (let v = lo; v <= hi; v += step) {
      plot.append(svg('line', { x1: L, x2: W - R + 8, y1: y(v), y2: y(v), class: 'grid' }));
      const t = svg('text', { x: L - 10, y: y(v) + 4, class: 'ytick', 'text-anchor': 'end' });
      t.textContent = String(v);
      plot.append(t);
    }
    nos.forEach((no, i) => {
      if (nos.length > 8 && i % 2 && i !== nos.length - 1) return;
      const t = svg('text', { x: x(i), y: H - 8, class: 'xtick', 'text-anchor': 'middle' });
      t.textContent = `${RU ? '№' : '#'}${no}`;
      plot.append(t);
    });
    // Снизу вверх: лидер рисуется последним и лежит поверх.
    [...lines].reverse().forEach((ln) => {
      const color = who(ln.key).color;
      const d = ln.points.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(' ');
      plot.append(svg('path', { d, class: 'rline', stroke: color }));
      const last = ln.points.length - 1;
      plot.append(svg('circle', { cx: x(last), cy: y(ln.points[last]), r: 6, fill: color, class: 'rdot' }));
    });
    // Подписи у концов линий: разводим по высоте, чтобы не налезали.
    const GAP = 36;
    const tags = lines.map((ln) => ({ ln, want: y(ln.points[ln.points.length - 1]) })).sort((a, b) => a.want - b.want);
    tags.forEach((t, i) => { t.at = Math.max(t.want, i ? tags[i - 1].at + GAP : TOP); });
    for (let i = tags.length - 1; i >= 0; i--) {
      const limit = i === tags.length - 1 ? H - BOT : tags[i + 1].at - GAP;
      tags[i].at = Math.min(tags[i].at, limit);
    }
    const labels = tags.map((t) => {
      const ln = t.ln;
      const gain = ln.points[ln.points.length - 1] - ln.points[0];
      return el('div', { class: 'rlab', style: { left: `${W - R + 22}px`, top: `${t.at}px` } },
        miniFace(ln.key, 30), el('span', { class: 'nm', text: shortName(ln.key, ln.name) }),
        el('b', { text: String(ln.points[ln.points.length - 1]) }),
        el('span', { class: 'gain', text: `+${gain}` }));
    });
    return el('div', { class: 'trace' },
      el('div', { class: 'thead' },
        el('div', { class: 'tlabel', text: RU ? `${series(tour.series)} · очки нарастающим итогом` : `${tour.series} · points, running total` }),
        el('div', { class: 'ttitle', text: RU ? 'Гонка серии' : 'The series race' }),
        el('div', { class: 'tsub', text: RU ? `После каждого из последних ${Ru.count(nos.length, 'турнира', 'турниров', 'турниров')}; справа — прибавка за это время`
          : `After each of the last ${nos.length} events; on the right, points gained over that stretch` })),
      el('div', { class: 'rbox' }, plot, ...labels));
  }

  function drawBreak(force) {
    pickScene();
    const key = `${scene}|${tour.event.no}|${tour.last ? tour.last.no : 0}|${(tour.standings || []).length}|${tour.startsAt}`;
    if (!force && key === drawnKey) return;
    drawnKey = key;
    let body;
    if (scene === 'results') body = resultsScene();
    else if (scene.startsWith('highlight:')) body = highlightScene(Number(scene.split(':')[1]));
    else if (scene === 'standings') body = standingsScene();
    else if (scene === 'race') body = raceScene();
    else body = scheduleScene();
    root.replaceChildren(
      el('div', { class: 'tbar' }, el('span', { class: 'tseries', text: `${series(tour.series)} · ${RU ? 'Перерыв' : 'Break'}` }),
        el('span', { class: 'tnextmini', id: 'tour-mini', text: '' })),
      el('div', { class: `tscene ${scene.split(':')[0]}` }, body));
    tickClock();
  }

  function tickClock() {
    if (!tour || tour.phase !== 'break') return;
    const left = (tour.startsAt || 0) - now();
    const count = document.getElementById('tour-count');
    if (count) count.textContent = left > 1000 ? mmss(left) : SOON;
    const mini = document.getElementById('tour-mini');
    const next = (tour.schedule || [])[0];
    if (mini && next) {
      mini.textContent = RU ? `${T(next.title)} — старт ${left > 1000 ? `через ${mmss(left)}` : 'вот-вот'}`
        : `${next.title} starts ${left > 1000 ? `in ${mmss(left)}` : 'any moment'}`;
    }
  }

  setInterval(() => {
    if (!tour || tour.phase !== 'break') return;
    tickClock();
    drawBreak(false);
  }, 500);

  // ------------------------------------------------------------------- снаружи

  function render(t) {
    tour = t.tournament || null;
    if (!tour) {
      root.classList.remove('on');
      document.body.classList.remove('tbreak');
      return;
    }
    skew = tour.now - Date.now();
    showEvents();
    document.body.classList.toggle('tbreak', tour.phase !== 'running');
    if (tour.phase === 'running') {
      root.classList.remove('on');
      renderRunning();
    } else {
      if (prevPhase === 'running') {
        // Турнир только что кончился — первым делом итоги.
        scene = 'results';
        sceneAt = performance.now();
        sceneByCaster = true;
      }
      root.classList.add('on');
      drawBreak(false);
    }
    renderTicker();
    prevPhase = tour.phase;
  }

  // Реплика комментатора начала звучать: её сцена — на экран.
  function onSpeech(line) {
    if (!line || !line.scene || !tour || tour.phase !== 'break' || FORCED) return;
    sceneAt = performance.now();
    sceneByCaster = true;
    if (line.scene === scene) return;
    scene = line.scene;
    drawBreak(true);
  }

  return { render, onSpeech, side };
})();
