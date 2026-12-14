'use strict';

// Лица персонажей на трансляции: мультяшные звери в SVG, по одному на
// персонажа, с эмоциями, морганием, взглядом и губами под голос.
// Звери нарочно не похожи на настоящих людей — шарж держится на характере.
//
//   Faces.create(key, size) → узел .face (div с SVG)
//   Faces.emote(node, emo)  — neutral, think, smug, happy, joy, nervous,
//                             angry, furious, sad, shock, bored, sleepy, busted
//   Faces.tilt(node, level) — 0…3: румянец злости, пар, венка
//   Faces.look(node, dx, dy) — куда смотрят зрачки, −1…1
//   Faces.talk(node, level) — открытость рта 0…1 (0 — рот по эмоции)

const Faces = (() => {
  const NS = 'http://www.w3.org/2000/svg';
  let uid = 0;

  // ------------------------------------------------------------ звери
  // eyes: [x, y] левого глаза (правый зеркально), r — радиус белка;
  // fur — цвет век; iris — радужка (null — просто зрачок); mouth — где рот;
  // beak — клюв вместо рта (true — совиный, {jaw, top} — свой, см. OWL_BEAK);
  // eyeLine — цвет закрытых и счастливых глаз, если вокруг глаз тёмная маска.
  // Детали рисуются строками SVG в своих слоях.
  const SPECIES = {
    // Phil Hellmouth — лев в короне: король стола по собственному мнению.
    lion: {
      bg: '#3a2a08', ring: '#d4a017', fur: '#f0c060', brow: '#8a4b17', mouth: [60, 80], eyes: [49, 57], r: 5.4,
      iris: '#7a4a12',
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#1f2533"/>
             <path d="M46 94 L60 110 L74 94 Z" fill="#e9ecef"/>
             <path d="M44 96 Q60 116 76 96" fill="none" stroke="#f4c542" stroke-width="2.4"/>`,
      back: `${mane(60, 60, 41, 34, 18, '#b8651e')}${mane(60, 61, 34, 29, 18, '#cf7a2a')}
             <circle cx="36" cy="37" r="8" fill="#e0a54b"/><circle cx="36" cy="37" r="4.2" fill="#b86e2c"/>
             <circle cx="84" cy="37" r="8" fill="#e0a54b"/><circle cx="84" cy="37" r="4.2" fill="#b86e2c"/>`,
      head: `<ellipse cx="60" cy="62" rx="26" ry="25" fill="#f0c060"/>
             <ellipse cx="60" cy="77" rx="14.5" ry="10.5" fill="#fbe6b8"/>
             <path d="M53.5 67 Q60 64 66.5 67 Q63.5 72.5 60 73.5 Q56.5 72.5 53.5 67 Z" fill="#6b3a1f"/>`,
      top: `<g transform="rotate(-11 60 26)">
               <path d="M41 30 L39 12 L48.5 21 L60 8 L71.5 21 L81 12 L79 30 Z" fill="#f4c542" stroke="#a87a06" stroke-width="1.6" stroke-linejoin="round"/>
               <rect x="40" y="27" width="40" height="5.5" rx="2" fill="#e0ad1f" stroke="#a87a06" stroke-width="1.4"/>
               <circle cx="60" cy="19.5" r="2.6" fill="#e03131"/><circle cx="49" cy="23.5" r="1.8" fill="#4dabf7"/><circle cx="71" cy="23.5" r="1.8" fill="#4dabf7"/>
             </g>`,
    },
    // Daniel Negreanoo — бобёр в красной кепке с кленовым листом.
    beaver: {
      bg: '#3b1010', ring: '#e03131', fur: '#9a6233', brow: '#4a2a12', mouth: [60, 80], eyes: [49, 57], r: 5.2,
      iris: '#3b2314', teeth: true,
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#e03131"/>
             <path d="M14 110 Q60 100 106 110 L108 118 Q60 108 12 118 Z" fill="#fff" opacity=".9"/>`,
      back: `<circle cx="35" cy="42" r="7.5" fill="#7a4a24"/><circle cx="35" cy="42" r="3.8" fill="#5c361a"/>
             <circle cx="85" cy="42" r="7.5" fill="#7a4a24"/><circle cx="85" cy="42" r="3.8" fill="#5c361a"/>`,
      head: `<ellipse cx="60" cy="63" rx="28" ry="27" fill="#9a6233"/>
             <ellipse cx="52.5" cy="76" rx="10" ry="7.8" fill="#d8b48a"/><ellipse cx="67.5" cy="76" rx="10" ry="7.8" fill="#d8b48a"/>
             <ellipse cx="60" cy="70" rx="6" ry="4.2" fill="#3b2314"/><ellipse cx="58" cy="68.8" rx="1.8" ry="1" fill="#fff" opacity=".45"/>`,
      top: `<path d="M31 42 Q31 16 60 15 Q89 16 89 42 Z" fill="#e03131"/>
            <path d="M31 42 Q60 35 89 42 Q92 46 88 47 Q60 41 32 47 Q28 46 31 42 Z" fill="#b02525"/>
            <path d="M60 20 L61.8 25.5 L66 23.6 L64.8 28.6 L69.2 29.2 L65.4 32.4 L66.4 34.2 L61.2 33.4 L61.2 37.8 L58.8 37.8 L58.8 33.4 L53.6 34.2 L54.6 32.4 L50.8 29.2 L55.2 28.6 L54 23.6 L58.2 25.5 Z" fill="#fff"/>`,
    },
    // Phil Ivory — тигр: ни слова, только взгляд.
    tiger: {
      bg: '#1f1636', ring: '#7048e8', fur: '#f08c2e', brow: '#2b1a0e', mouth: [60, 81], eyes: [48, 57], r: 5.4,
      iris: '#f59f00', lid: 0.3,
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#141414"/>
             <path d="M44 95 Q60 112 76 95" fill="none" stroke="#f4c542" stroke-width="2"/>`,
      back: `<circle cx="36" cy="38" r="9" fill="#f08c2e"/><circle cx="36" cy="38" r="5" fill="#fff1e0"/>
             <circle cx="84" cy="38" r="9" fill="#f08c2e"/><circle cx="84" cy="38" r="5" fill="#fff1e0"/>`,
      head: `<ellipse cx="60" cy="62" rx="29" ry="27" fill="#f08c2e"/>
             <path d="M60 36 L56.5 45 L60 43 L63.5 45 Z M51 38 L50 45 L53 42 Z M69 38 L70 45 L67 42 Z" fill="#2b1a0e"/>
             <path d="M31.5 56 Q38 58 41 55 M31 64 Q38 66 41 63 M88.5 56 Q82 58 79 55 M89 64 Q82 66 79 63" stroke="#2b1a0e" stroke-width="2.6" fill="none" stroke-linecap="round"/>
             <ellipse cx="51.5" cy="76" rx="11" ry="8.5" fill="#fff4e6"/><ellipse cx="68.5" cy="76" rx="11" ry="8.5" fill="#fff4e6"/>
             <ellipse cx="60" cy="84" rx="8" ry="4.5" fill="#fff4e6"/>
             <path d="M54.5 68.5 Q60 66.5 65.5 68.5 Q62.5 73 60 73.8 Q57.5 73 54.5 68.5 Z" fill="#7a2e2e"/>`,
      top: '',
    },
    // Tom Dwarn — лис в худи: играет каждую раздачу.
    fox: {
      bg: '#3a1a06', ring: '#f76707', fur: '#e8590c', brow: '#3b1a08', mouth: [60, 83], eyes: [48, 58], r: 5.2,
      iris: '#5c3a12', small: true,
      body: `<path d="M6 124 Q10 96 38 92 L82 92 Q110 96 114 124 Z" fill="#343a40"/>
             <path d="M30 96 Q60 112 90 96 Q88 90 80 88 Q60 100 40 88 Q32 90 30 96 Z" fill="#495057"/>
             <path d="M52 100 L50 116 M68 100 L70 116" stroke="#f1f3f5" stroke-width="1.8" stroke-linecap="round"/>
             <path d="M60 104 Q55 110 58 115 Q60 112 61 115 Q65 110 60 104 Z" fill="#ff922b"/>`,
      back: `<path d="M36 48 L28 12 L54 36 Z" fill="#e8590c"/><path d="M38 42 L33 20 L49 36 Z" fill="#fff1e6"/>
             <path d="M84 48 L92 12 L66 36 Z" fill="#e8590c"/><path d="M82 42 L87 20 L71 36 Z" fill="#fff1e6"/>
             <path d="M28 12 L31.5 27 L37 22 Z M92 12 L88.5 27 L83 22 Z" fill="#3b1a08"/>`,
      head: `<path d="M32 52 Q34 33 60 33 Q86 33 88 52 Q90 68 74 81 Q66 89 60 89 Q54 89 46 81 Q30 68 32 52 Z" fill="#e8590c"/>
             <path d="M33 60 Q46 64 55 76 L60 88 L65 76 Q74 64 87 60 Q85 76 73 84 Q60 93 47 84 Q35 76 33 60 Z" fill="#fff4ea"/>
             <ellipse cx="60" cy="77.5" rx="4.4" ry="3.2" fill="#1f1410"/>`,
      top: '',
    },
    // Chris Moneytaker — сова-бухгалтер: козырёк и очки.
    owl: {
      bg: '#0f2a17', ring: '#2f9e44', fur: '#8d6e63', brow: '#4e342e', mouth: null, eyes: [47, 59], r: 8.6,
      iris: '#ffd43b', beak: true, eyeFill: '#fff8e1', lidFill: '#cdb89a',
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#f1f3f5"/>
             <path d="M52 94 L60 102 L68 94 Z" fill="#dee2e6"/>
             <path d="M57 100 L63 100 L64.5 122 L60 126 L55.5 122 Z" fill="#2b8a3e"/>
             <path d="M10 124 Q14 104 34 97 L40 124 Z M110 124 Q106 104 86 97 L80 124 Z" fill="#6d4c41"/>`,
      back: `<path d="M36 38 L30 14 L50 32 Z M84 38 L90 14 L70 32 Z" fill="#6d4c41"/>`,
      head: `<ellipse cx="60" cy="61" rx="31" ry="30" fill="#8d6e63"/>
             <circle cx="47" cy="59" r="14" fill="#efe0c9"/><circle cx="73" cy="59" r="14" fill="#efe0c9"/>
             <path d="M44 80 Q60 90 76 80" stroke="#6d4c41" stroke-width="1.6" fill="none" opacity=".6"/>`,
      top: `<circle cx="47" cy="59" r="11.2" fill="none" stroke="#212529" stroke-width="2.2"/>
            <circle cx="73" cy="59" r="11.2" fill="none" stroke="#212529" stroke-width="2.2"/>
            <path d="M58.2 58 Q60 55.5 61.8 58" fill="none" stroke="#212529" stroke-width="2.2"/>
            <path d="M29 25 Q60 13 91 25 L89.5 31 Q60 20 30.5 31 Z" fill="#2f9e44"/>
            <path d="M30.5 31 Q60 20 89.5 31 Q86 38.5 60 37 Q34 38.5 30.5 31 Z" fill="#40c057" opacity=".6"/>`,
    },
    // Jennifer Harmless — кошка с розой: мягкие лапки, острые когти.
    cat: {
      bg: '#3a0f22', ring: '#d6336c', fur: '#cfc8e0', brow: '#6c6384', mouth: [60, 79], eyes: [48, 59], r: 5.8,
      iris: '#40c057', slit: true, lashes: true,
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#862e4f"/>
             <path d="M40 95 Q60 106 80 95" fill="none" stroke="#fff" stroke-width="3.2" stroke-dasharray="0.1 5" stroke-linecap="round"/>`,
      back: `<path d="M35 50 L33 16 L56 36 Z" fill="#b9b2cc"/><path d="M37 44 L36 24 L50 36 Z" fill="#f3b6c8"/>
             <path d="M85 50 L87 16 L64 36 Z" fill="#b9b2cc"/><path d="M83 44 L84 24 L70 36 Z" fill="#f3b6c8"/>`,
      head: `<ellipse cx="60" cy="63" rx="29" ry="26" fill="#cfc8e0"/>
             <path d="M52 40 Q54 46 52 50 M60 38 L60 47 M68 40 Q66 46 68 50" stroke="#b1a8c8" stroke-width="2.2" fill="none" stroke-linecap="round"/>
             <ellipse cx="54.5" cy="75" rx="7.5" ry="5.8" fill="#f4f0fa"/><ellipse cx="65.5" cy="75" rx="7.5" ry="5.8" fill="#f4f0fa"/>
             <path d="M56.5 70 L63.5 70 L60 74 Z" fill="#e8799b" stroke="#e8799b" stroke-width="1.4" stroke-linejoin="round"/>
             <path d="M46 74 L30 71 M46 77 L31 78 M74 74 L90 71 M74 77 L89 78" stroke="#8a829e" stroke-width="1.1" stroke-linecap="round"/>`,
      top: `<g transform="translate(83 37)">
              <path d="M-9 6 Q-12 -2 -4 -3 Q-7 4 -9 6 Z M6 9 Q13 5 9 -1 Q6 6 6 9 Z" fill="#2f9e44"/>
              <circle r="7.5" fill="#c2255c"/><path d="M-4 -1 Q0 -6 4 -1 Q2 3 -2 2 Q-3 0 0 -1" fill="none" stroke="#8c1941" stroke-width="1.4"/>
              <path d="M-6 3 Q0 8 6 3" fill="none" stroke="#8c1941" stroke-width="1.3"/>
            </g>`,
    },
    // Gus Handsome — дог: любые две карты; очки на макушке, гавайка и цепь с кубиком.
    dane: {
      bg: '#0a2242', ring: '#1c7ed6', fur: '#d9a35f', brow: '#4a2c14', mouth: [60, 87], eyes: [48, 54], r: 5.3,
      iris: '#6b3f16',
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#fab005"/>
             <path d="M45 94 L60 118 L75 94 Z" fill="#d9a35f"/>
             <path d="M40 94 L60 119 L50 124 L29 100 Z M80 94 L60 119 L70 124 L91 100 Z" fill="#f08c00"/>
             <g fill="#e03131"><circle cx="21" cy="113" r="3.4"/><circle cx="99" cy="112" r="3.4"/><circle cx="39" cy="121" r="2.8"/><circle cx="83" cy="121" r="2.8"/></g>
             <g fill="#fff3bf"><circle cx="21" cy="113" r="1.2"/><circle cx="99" cy="112" r="1.2"/></g>
             <path d="M47 96 Q60 112 73 96" fill="none" stroke="#ffe066" stroke-width="1.8"/>
             <rect x="55" y="103.5" width="10" height="10" rx="2" fill="#fff" stroke="#868e96" stroke-width=".8"/>
             <g fill="#212529"><circle cx="57.8" cy="106.3" r="1.1"/><circle cx="60" cy="108.5" r="1.1"/><circle cx="62.2" cy="110.7" r="1.1"/></g>`,
      back: `<path d="M41 36 Q24 30 19 48 Q16 66 27 74 Q34 72 36 61 Q38 49 45 43 Z" fill="#8a5a2e"/>
             <path d="M79 36 Q96 30 101 48 Q104 66 93 74 Q86 72 84 61 Q82 49 75 43 Z" fill="#8a5a2e"/>`,
      head: `<path d="M35 50 Q35 31 60 31 Q85 31 85 50 L85 67 Q85 84 77 91 Q70 97 60 97 Q50 97 43 91 Q35 84 35 67 Z" fill="#d9a35f"/>
             <path d="M60 33 Q57 40 58 47 M60 33 Q63 40 62 47" fill="none" stroke="#b9844a" stroke-width="1.4" stroke-linecap="round"/>
             <path d="M42 80 Q42 62.5 60 62 Q78 62.5 78 80 Q78 96 60 97 Q42 96 42 80 Z" fill="#f0cf9e"/>
             <path d="M45 72 Q45 62 60 61.5 Q75 62 75 72 Q68 67 60 67 Q52 67 45 72 Z" fill="#9a6a3c"/>
             <ellipse cx="60" cy="70" rx="8.8" ry="5.4" fill="#1a1210"/><ellipse cx="57.2" cy="68.3" rx="2.6" ry="1.1" fill="#fff" opacity=".4"/>
             <path d="M60 75 L60 80.5 M50 80 Q55 84 60 80.5 Q65 84 70 80" fill="none" stroke="#9a6a3c" stroke-width="1.6" stroke-linecap="round"/>`,
      top: `<g transform="rotate(-7 60 27)">
               <path d="M38 27 Q60 22 82 27" fill="none" stroke="#f4c542" stroke-width="1.6"/>
               <path d="M38.5 26 Q37.5 35 46.5 35.5 Q55.5 35.5 56.5 27 Z" fill="#1c2833" stroke="#f4c542" stroke-width="1.5" stroke-linejoin="round"/>
               <path d="M63.5 27 Q64.5 35.5 73.5 35.5 Q82.5 35 81.5 26 Z" fill="#1c2833" stroke="#f4c542" stroke-width="1.5" stroke-linejoin="round"/>
               <path d="M56.5 27.5 Q60 25.5 63.5 27.5" fill="none" stroke="#f4c542" stroke-width="1.5"/>
               <path d="M41.5 28.5 L45.5 32.5 M66.5 28.5 L70.5 32.5" stroke="#74c0fc" stroke-width="1.3" stroke-linecap="round" opacity=".7"/>
             </g>`,
    },
    // Liv Boree — енот-профессор: маска, которую не прочесть, шапочка магистра, халат с ручками.
    raccoon: {
      bg: '#052e2c', ring: '#0ca5a0', fur: '#9aa3ab', brow: '#212529', mouth: [60, 82.5], eyes: [47.5, 58.5], r: 5.4,
      iris: '#7a4a22', lashes: true, lidFill: '#2b2f33', eyeLine: '#e9ecef',
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#f8f9fa"/>
             <path d="M46 94 L60 113 L74 94 Z" fill="#0ca5a0"/>
             <path d="M40 94 L60 120 L54 124 L31 99 Z M80 94 L60 120 L66 124 L89 99 Z" fill="#dee2e6"/>
             <rect x="81" y="105" width="13" height="10" rx="1.5" fill="#f1f3f5" stroke="#adb5bd" stroke-width=".8"/>
             <path d="M84.5 107 L84.5 101" stroke="#1c7ed6" stroke-width="2" stroke-linecap="round"/>
             <path d="M88 107 L88 100" stroke="#e03131" stroke-width="2" stroke-linecap="round"/>
             <path d="M91.5 107 L91.5 102" stroke="#212529" stroke-width="2" stroke-linecap="round"/>`,
      back: `<path d="M29 52 Q22 29 42 30 Q49 36 47 45 Z" fill="#7d868f" stroke="#f1f3f5" stroke-width="2" stroke-linejoin="round"/>
             <path d="M32 47 Q28 34 40 34 Q43 38 42 43 Z" fill="#2b2f33"/>
             <path d="M91 52 Q98 29 78 30 Q71 36 73 45 Z" fill="#7d868f" stroke="#f1f3f5" stroke-width="2" stroke-linejoin="round"/>
             <path d="M88 47 Q92 34 80 34 Q77 38 78 43 Z" fill="#2b2f33"/>`,
      head: `<path d="M31 60 Q31 36 60 35 Q89 36 89 60 Q90 68 97 75 Q89 77 85 76 Q78 90 60 90 Q42 90 35 76 Q31 77 23 75 Q30 68 31 60 Z" fill="#9aa3ab"/>
             <path d="M33 69 Q40 84 60 88 Q80 84 87 69 Q76 77 60 77 Q44 77 33 69 Z" fill="#e9ecef"/>
             <path d="M60 36 Q56 44 58 53 L62 53 Q64 44 60 36 Z" fill="#495057"/>
             <ellipse cx="45" cy="47.5" rx="10" ry="4.2" fill="#f1f3f5"/><ellipse cx="75" cy="47.5" rx="10" ry="4.2" fill="#f1f3f5"/>
             <path d="M26 60 Q27 51 40 51.5 Q52 52 60 57.5 Q68 52 80 51.5 Q93 51 94 60 Q93 70 80 68.5 Q68 67.5 60 63 Q52 67.5 40 68.5 Q27 70 26 60 Z" fill="#2b2f33"/>
             <ellipse cx="60" cy="77" rx="11.5" ry="8.8" fill="#f8f9fa"/>
             <ellipse cx="60" cy="71.5" rx="4.8" ry="3.4" fill="#1b1b1b"/><ellipse cx="58.6" cy="70.6" rx="1.5" ry=".8" fill="#fff" opacity=".45"/>`,
      top: `<g transform="rotate(-6 60 28)">
              <path d="M42 29 L42 37 Q60 44 78 37 L78 29 Z" fill="#212529"/>
              <path d="M28 28 L60 16.5 L92 28 L60 39.5 Z" fill="#343a40" stroke="#5c646c" stroke-width="1.3" stroke-linejoin="round"/>
              <circle cx="60" cy="28" r="2" fill="#fcc419"/>
              <path d="M60 28 Q77 29.5 86 33 L86 45" fill="none" stroke="#fcc419" stroke-width="1.7"/>
              <path d="M83.5 44 L88.5 44 L89.5 52 L82.5 52 Z" fill="#fcc419"/>
            </g>`,
    },
    // Erik Sidle — цапля: стоит неподвижно и ждёт своей рыбы; хохолок, длинный клюв, свитер с горлом.
    heron: {
      bg: '#18270a', ring: '#74b816', fur: '#eef1f4', brow: '#343a40', mouth: null, eyes: [48, 52.5], r: 5.3,
      iris: '#fcc419', lidFill: '#dde2e7',
      // Клюв вполоборота, вниз-влево: подклювье опускается — между створками тёмная щель.
      beak: {
        jaw: `<path d="M62.5 64.5 L64.8 69 L39 99 L36 97.5 Z" fill="#5c1a08"/>
              <path class="f-jaw" d="M62.5 64.5 L64.8 69 L39 99 L36 97.5 Z" fill="#e67700"/>`,
        top: '<path d="M55 59.5 Q60.5 56.5 66 59 L62.5 64.5 L36 97.5 Z" fill="#fab005" stroke="#d9480f" stroke-width=".9" stroke-linejoin="round"/>',
      },
      body: `<path d="M46 60 Q45 88 41 106 L79 106 Q75 88 74 60 Z" fill="#dee2e6"/>
             <path d="M62 78 l.4 5 M62.8 88 l.4 5 M63.6 98 l.3 4" stroke="#343a40" stroke-width="2" stroke-linecap="round"/>
             <path d="M8 124 Q12 106 34 103 L86 103 Q108 106 112 124 Z" fill="#5f7fa8"/>
             <path d="M40 106 Q60 96 80 106 L80 113 Q60 104 40 113 Z" fill="#7b99c2"/>
             <path d="M46 102 L46 110 M53 99.5 L53 107.5 M60 99 L60 107 M67 99.5 L67 107.5 M74 102 L74 110" stroke="#5f7fa8" stroke-width="1.3"/>`,
      back: `<path d="M63 33 Q84 13 112 20 Q89 22 67 40 Z" fill="#212529"/>
             <path d="M65 39 Q88 27 110 34 Q87 33 68 45 Z" fill="#212529"/>`,
      head: `<path d="M60 29 Q84 29 86 51 Q87 67 73 72.5 Q60 76 47 72.5 Q33 67 34 51 Q36 29 60 29 Z" fill="#eef1f4"/>
             <path d="M38.5 57 Q35.5 39 49 30.5 L53 33 Q43.5 40 44 56 Z" fill="#212529"/>
             <path d="M81.5 57 Q84.5 39 71 30.5 L67 33 Q76.5 40 76 56 Z" fill="#212529"/>
             <path d="M42 70 Q60 78 78 70" fill="none" stroke="#ced4da" stroke-width="1.2" opacity=".8"/>`,
      top: '',
    },
    // Vanessa Selfbest — медоед: не боится ничего; серебряная «шапка», косуха с заклёпками, молоток на цепочке.
    badger: {
      bg: '#290a33', ring: '#ae3ec9', fur: '#36363a', brow: '#e9ecef', mouth: [60, 83.5], eyes: [48, 60], r: 5.3,
      iris: '#9c6b30', lashes: true, lidFill: '#303033', eyeLine: '#e9ecef',
      body: `<path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#26262b"/>
             <path d="M46 94 L60 112 L74 94 Z" fill="#ae3ec9"/>
             <path d="M40 94 L60 119 L50 124 L29 100 Z M80 94 L60 119 L70 124 L91 100 Z" fill="#3b3b42"/>
             <g fill="#dee2e6"><circle cx="34" cy="102" r="1.4"/><circle cx="39" cy="108" r="1.4"/><circle cx="44" cy="114" r="1.4"/>
               <circle cx="86" cy="102" r="1.4"/><circle cx="81" cy="108" r="1.4"/><circle cx="76" cy="114" r="1.4"/></g>
             <path d="M52 95 Q60 103 68 95" fill="none" stroke="#fcc419" stroke-width="1.2"/>
             <rect x="54.5" y="102" width="11" height="4.4" rx="1" fill="#fcc419"/><rect x="59" y="105.5" width="2" height="8" rx=".8" fill="#e8a100"/>`,
      back: `<ellipse cx="29" cy="60" rx="4.2" ry="4.6" fill="#26262a"/><ellipse cx="91" cy="60" rx="4.2" ry="4.6" fill="#26262a"/>`,
      head: `<ellipse cx="60" cy="64" rx="30" ry="25.5" fill="#36363a"/>
             <path d="M30.6 60 Q29 39 60 37.5 Q91 39 89.4 60 Q86.5 55.5 84 53 L82 55.5 Q78 49 71 48 L68.5 50.2 L65 47.6 L62 49.8 L58 47.6 L55 49.8 L51.5 47.6 L49 50.2 Q42 49 38 55.5 L36 53 Q33.5 55.5 30.6 60 Z" fill="#e3e7eb"/>
             <path d="M38 45 Q60 36 82 45" fill="none" stroke="#f8f9fa" stroke-width="3" stroke-linecap="round" opacity=".8"/>
             <ellipse cx="60" cy="78.5" rx="13" ry="9.5" fill="#5c5c62"/>
             <ellipse cx="60" cy="72.5" rx="5.4" ry="3.7" fill="#111"/><ellipse cx="58.4" cy="71.5" rx="1.6" ry=".8" fill="#fff" opacity=".4"/>`,
      top: `<circle cx="31.5" cy="69" r="2.6" fill="none" stroke="#fcc419" stroke-width="1.5"/>`,
    },
    // Norman Chatt — морж: старая школа спортивного радио, усы щёткой, клыки, бабочка.
    walrus: {
      bg: '#1e140d', ring: '#e8a86b', fur: '#9f7058', brow: '#5a3a28', mouth: [60, 90], eyes: [48.5, 49], r: 4.3,
      iris: '#2b1a0e', lidFill: '#8c5f48',
      body: `<ellipse cx="60" cy="90" rx="15" ry="9" fill="#6e4636"/>
             <path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#7a1f2b"/>
             <path d="M46 94 L60 117 L74 94 Z" fill="#f8f9fa"/>
             <path d="M40 94 L47 94 L58 124 L50 124 Z M80 94 L73 94 L62 124 L70 124 Z" fill="#000" opacity=".22"/>
             <path d="M50 99 L60 103 L50 107 Z M70 99 L60 103 L70 107 Z" fill="#212529"/><circle cx="60" cy="103" r="2.3" fill="#000"/>`,
      back: '',
      head: `<path d="M38 48 Q38 29 60 29 Q82 29 82 48 Q92 60 91 76 Q88 94 60 95 Q32 94 29 76 Q28 60 38 48 Z" fill="#9f7058"/>
             <path d="M50 35 Q60 32.5 70 35 M52 39.5 Q60 37.5 68 39.5" fill="none" stroke="#86594a" stroke-width="1.5" stroke-linecap="round"/>
             <ellipse cx="60" cy="90" rx="14" ry="6.5" fill="#6e4636"/>
             <ellipse cx="46" cy="74" rx="16.5" ry="13" fill="#d8a788"/><ellipse cx="74" cy="74" rx="16.5" ry="13" fill="#d8a788"/>
             <path d="M60 62 L60 84" stroke="#b8876a" stroke-width="1.4"/>
             <g fill="#8a5a44"><circle cx="38" cy="71" r="1.1"/><circle cx="43" cy="75" r="1.1"/><circle cx="37" cy="78" r="1.1"/><circle cx="49" cy="80" r="1.1"/><circle cx="44" cy="82" r="1.1"/><circle cx="51" cy="73" r="1.1"/>
               <circle cx="82" cy="71" r="1.1"/><circle cx="77" cy="75" r="1.1"/><circle cx="83" cy="78" r="1.1"/><circle cx="71" cy="80" r="1.1"/><circle cx="76" cy="82" r="1.1"/><circle cx="69" cy="73" r="1.1"/></g>
             <path d="M31 80 l-4.5 3 M33 84 l-4 4.5 M37 87 l-2.5 5 M89 80 l4.5 3 M87 84 l4 4.5 M83 87 l2.5 5" stroke="#efe3d0" stroke-width="1.6" stroke-linecap="round"/>
             <ellipse cx="60" cy="62.5" rx="6.5" ry="3.8" fill="#3b2314"/><ellipse cx="58" cy="61.4" rx="2" ry="1" fill="#fff" opacity=".35"/>`,
      top: `<path d="M50 86 Q48.5 100 53 113 Q57.5 100 56 87 Z M70 86 Q71.5 100 67 113 Q62.5 100 64 87 Z" fill="#fffbef" stroke="#cbbf9f" stroke-width="1.1"/>
            ${headset('#212529', '#343a40', '#495057', -1)}`,
    },
    // Kara Spott — снежный барс (пятна — её фамилия): очки аналитика, ледяные глаза.
    snowleo: {
      bg: '#0d1c2b', ring: '#74c0fc', fur: '#e1e6ec', brow: '#343a40', mouth: [60, 80], eyes: [48, 58], r: 5.4,
      iris: '#3fb0c9', lashes: true, lidFill: '#d5dbe2',
      body: `<ellipse cx="60" cy="90" rx="15" ry="9" fill="#e1e6ec"/>
             <path d="M8 124 Q12 98 40 94 L80 94 Q108 98 112 124 Z" fill="#0b7285"/>
             <path d="M46 94 L60 117 L74 94 Z" fill="#f8f9fa"/>
             <path d="M40 94 L47 94 L58 124 L50 124 Z M80 94 L73 94 L62 124 L70 124 Z" fill="#000" opacity=".22"/>
             <circle cx="60" cy="104" r="2.6" fill="#e3fafc"/>`,
      back: `<circle cx="35" cy="41" r="9" fill="#d5dbe2" stroke="#495057" stroke-width="2"/><circle cx="35" cy="41" r="4.6" fill="#f3d9e0"/>
             <circle cx="85" cy="41" r="9" fill="#d5dbe2" stroke="#495057" stroke-width="2"/><circle cx="85" cy="41" r="4.6" fill="#f3d9e0"/>`,
      head: `<ellipse cx="60" cy="62" rx="29" ry="27" fill="#e9edf1"/>
             <g fill="#5c646c">${rosette(45, 41, 1)}${rosette(75, 41, 1)}${rosette(36.5, 64, 0.85)}${rosette(83.5, 64, 0.85)}${rosette(40, 76, 0.7)}${rosette(80, 76, 0.7)}
               <circle cx="60" cy="38.5" r="2"/><circle cx="54.5" cy="42" r="1.5"/><circle cx="65.5" cy="42" r="1.5"/><circle cx="57" cy="46" r="1.1"/><circle cx="63" cy="46" r="1.1"/></g>
             <ellipse cx="54.5" cy="76" rx="8" ry="6" fill="#fff"/><ellipse cx="65.5" cy="76" rx="8" ry="6" fill="#fff"/>
             <path d="M56 70 L64 70 L60 74.5 Z" fill="#c9a0ac" stroke="#c9a0ac" stroke-width="1.6" stroke-linejoin="round"/>
             <g fill="#868e96"><circle cx="51" cy="76" r=".9"/><circle cx="54" cy="78.5" r=".9"/><circle cx="69" cy="76" r=".9"/><circle cx="66" cy="78.5" r=".9"/></g>`,
      top: `<g fill="none" stroke="#1d2b36" stroke-width="2.2"><rect x="39" y="50.5" width="18" height="14" rx="5"/><rect x="63" y="50.5" width="18" height="14" rx="5"/>
              <path d="M57 55 Q60 53 63 55"/></g>
            ${headset('#e7f5ff', '#74c0fc', '#1c7ed6', 1)}`,
    },
  };

  // Кто каким зверем. Незнакомый ключ — лис: по характеру подходит любому.
  const CAST = {
    hellmouth: 'lion', negreanoo: 'beaver', ivory: 'tiger', dwarn: 'fox',
    moneytaker: 'owl', harmless: 'cat', handsome: 'dane', boree: 'raccoon', sidle: 'heron', selfbest: 'badger',
    caster: 'walrus', cohost: 'snowleo',
  };

  // Грива: звезда с закруглёнными лучами вокруг (cx, cy).
  function mane(cx, cy, r1, r2, n, fill) {
    let d = '';
    for (let i = 0; i < n; i++) {
      const a0 = (i / n) * Math.PI * 2;
      const a1 = ((i + 0.5) / n) * Math.PI * 2;
      const a2 = ((i + 1) / n) * Math.PI * 2;
      const p = (a, r) => `${(cx + Math.cos(a) * r).toFixed(1)} ${(cy + Math.sin(a) * r).toFixed(1)}`;
      if (i === 0) d += `M${p(a0, r2)} `;
      d += `Q${p(a1, r1 * 1.08)} ${p(a2, r2)} `;
    }
    return `<path d="${d}Z" fill="${fill}"/>`;
  }

  // Гарнитура комментатора: дужка, чашки, микрофон у рта со стороны side (−1 слева).
  function headset(band, cup, mic, side) {
    const mx = side < 0 ? 29 : 91, ex = side < 0 ? 46 : 74;
    return `<path d="M31 58 Q30 22 60 20 Q90 22 89 58" fill="none" stroke="${band}" stroke-width="4.5" stroke-linecap="round"/>
      <rect x="25" y="50" width="10" height="17" rx="4" fill="${cup}"/><rect x="85" y="50" width="10" height="17" rx="4" fill="${cup}"/>
      <path d="M${mx} 66 Q${side < 0 ? 30 : 90} 82 ${ex} 85" fill="none" stroke="${band}" stroke-width="2.4" stroke-linecap="round"/>
      <ellipse cx="${ex}" cy="85" rx="3.6" ry="3" fill="${mic}"/>`;
  }

  // Розетка барса: четыре пятна кольцом вокруг (x, y), k — масштаб.
  function rosette(x, y, k) {
    return `<g transform="translate(${x} ${y}) scale(${k})"><ellipse cx="-3.4" cy="-.6" rx="1.7" ry="2.7" transform="rotate(-25 -3.4 -.6)"/>
      <ellipse cx=".4" cy="-3.6" rx="2.6" ry="1.6"/><ellipse cx="3.6" cy=".2" rx="1.6" ry="2.5" transform="rotate(20 3.6 .2)"/>
      <ellipse cx="-.2" cy="3.4" rx="2.3" ry="1.4"/></g>`;
  }

  // ------------------------------------------------------------ эмоции
  // lid — насколько прикрыты веки (0…1), brows — [подъём, наклон левой,
  // подъём правой, наклон правой] (плюс — внутренний край вниз, злость),
  // mouth — форма рта, look — куда смотрят, ps — размер зрачков, head — наклон
  // головы в градусах, eyes — open | happy | x.
  const EMO = {
    neutral: { lid: 0.12, brows: [0, 0, 0, 0], mouth: 'rest' },
    think:   { lid: 0.3, brows: [-4, -8, 0, 7], mouth: 'hmm', look: [-0.6, -0.7], head: -5 },
    smug:    { lid: 0.5, brows: [-3, -6, 1, 6], mouth: 'smirk', head: 4 },
    happy:   { eyes: 'happy', brows: [-2, -4, -2, -4], mouth: 'smile', head: 3 },
    joy:     { eyes: 'happy', brows: [-4, -6, -4, -6], mouth: 'grin', head: -3 },
    nervous: { lid: 0, brows: [-3, -14, -3, -14], mouth: 'wobble', ps: 0.72, look: [0.5, 0.2] },
    angry:   { lid: 0.34, brows: [2, 20, 2, 20], mouth: 'grit' },
    furious: { lid: 0.3, brows: [3, 26, 3, 26], mouth: 'shout', head: 2 },
    sad:     { lid: 0.46, brows: [-1, -16, -1, -16], mouth: 'frown', look: [0, 0.8], head: 6 },
    shock:   { lid: 0, brows: [-7, -4, -7, -4], mouth: 'o', ps: 0.58, head: -2 },
    bored:   { lid: 0.58, brows: [1, 0, 1, 0], mouth: 'flat', look: [0.8, 0.4] },
    sleepy:  { lid: 0.86, brows: [2, -4, 2, -4], mouth: 'flat', head: 7 },
    busted:  { eyes: 'x', brows: [-5, -8, -5, -8], mouth: 'o', head: 8 },
  };

  // Рот: два кубических изгиба с общими углами — у всех форм одинаковый
  // набор команд, поэтому CSS плавно перетекает одну в другую.
  // [полуширина, угол слева, угол справа, верхняя губа, нижняя губа, округлость]
  const MOUTHS = {
    rest:   [7, -0.5, -0.5, 1.6, 2.4],
    smile:  [8, -2.2, -2.2, 1.4, 5.5],
    grin:   [9, -2.6, -2.6, 0.2, 11],
    smirk:  [7, 1, -2.6, 0.2, 1.8],
    hmm:    [5, 0.6, -0.4, 0.4, 0.9],
    flat:   [6, 0.4, 0.4, 0.4, 0.8],
    frown:  [7, 2.6, 2.6, -2.2, -1.2],
    wobble: [6.5, 1.6, 1.2, -1, 2.6],
    grit:   [8, 1.6, 1.6, -1.4, 4.6],
    shout:  [8.5, 2, 2, -3.5, 9],
    o:      [4.4, 0.6, 0.6, -4.6, 6.6, 1],
  };
  const f1 = (v) => (Math.round(v * 100) / 100).toString();
  const mouthPath = ([w, cl, cr, a, b, k = 0.5]) => {
    const m = (cl + cr) / 2;
    const ya = f1(m + (a - m) * 4 / 3);
    const yb = f1(m + (b - m) * 4 / 3);
    const kx = f1(w * k);
    return `M${-w} ${cl} C${-kx} ${ya} ${kx} ${ya} ${w} ${cr} C${kx} ${yb} ${-kx} ${yb} ${-w} ${cl} Z`;
  };

  // ------------------------------------------------------------ сборка
  function eye(id, sp, side) {
    const [lx, y] = sp.eyes;
    const x = side < 0 ? lx : 120 - lx;
    const r = sp.r;
    const ry = r * (sp.beak === true ? 1 : 1.12);
    const clip = `${id}-e${side < 0 ? 'l' : 'r'}`;
    const line = sp.eyeLine || '#2a1c14';  // закрытый, счастливый и крестиком глаз; на тёмной маске — светлый
    const iris = sp.iris ? `<circle r="${(r * 0.66).toFixed(2)}" fill="${sp.iris}"/>` : '';
    const pupil = sp.slit
      ? `<ellipse rx="${(r * 0.2).toFixed(2)}" ry="${(r * 0.56).toFixed(2)}" fill="#111"/>`
      : `<circle r="${(r * (sp.iris ? 0.36 : 0.56)).toFixed(2)}" fill="#111"/>`;
    const lashes = sp.lashes
      ? `<path d="M${side * r * 0.8} ${-ry * 0.7} l${side * 3.2} -2.6 M${side * r * 0.95} ${-ry * 0.35} l${side * 3.6} -1" stroke="#3a3350" stroke-width="1.4" stroke-linecap="round"/>`
      : '';
    return `<g class="f-eye" transform="translate(${x} ${y})">
      <clipPath id="${clip}"><ellipse rx="${r}" ry="${ry.toFixed(2)}"/></clipPath>
      <g class="f-open">
        <ellipse rx="${r}" ry="${ry.toFixed(2)}" fill="${sp.eyeFill || '#fff'}"/>
        <g clip-path="url(#${clip})">
          <g class="f-pupil">${iris}${pupil}<circle cx="${(-r * 0.24).toFixed(2)}" cy="${(-r * 0.3).toFixed(2)}" r="${(r * 0.2).toFixed(2)}" fill="#fff"/></g>
          <ellipse rx="${r}" ry="${ry.toFixed(2)}" fill="none" stroke="rgba(0,0,0,.4)" stroke-width="1.8"/>
          <g class="f-lid" style="--lh: ${(ry * 2 + 2).toFixed(2)}px"><rect x="${-r - 1}" y="${(-3 * ry - 3).toFixed(2)}" width="${r * 2 + 2}" height="${(ry * 2 + 2).toFixed(2)}" fill="${sp.lidFill || sp.fur}"/>
            <line x1="${-r - 1}" x2="${r + 1}" y1="${(-ry - 1).toFixed(2)}" y2="${(-ry - 1).toFixed(2)}" stroke="#2a1c14" stroke-width="1.6"/></g>
        </g>
        ${lashes}
      </g>
      <path class="f-closed" d="M${-r} ${-r * 0.1} Q0 ${r * 0.75} ${r} ${-r * 0.1}" fill="none" stroke="${line}" stroke-width="2.2" stroke-linecap="round"/>
      <path class="f-happy" d="M${-r} ${r * 0.35} Q0 ${-r * 1.15} ${r} ${r * 0.35}" fill="none" stroke="${line}" stroke-width="2.6" stroke-linecap="round"/>
      <path class="f-x" d="M${-r * 0.8} ${-r * 0.8} L${r * 0.8} ${r * 0.8} M${r * 0.8} ${-r * 0.8} L${-r * 0.8} ${r * 0.8}" stroke="${line}" stroke-width="2.6" stroke-linecap="round"/>
    </g>`;
  }

  function brow(sp, side) {
    const [lx, y] = sp.eyes;
    const x = side < 0 ? lx : 120 - lx;
    const top = y - sp.r * (sp.beak === true ? 1.45 : 1.75) - 1.5;
    const w = sp.r * 1.25 + 1.5;
    return `<g transform="translate(${x} ${top.toFixed(2)})"><path class="f-brow f-brow-${side < 0 ? 'l' : 'r'}"
      d="M${-w} 1.2 Q0 -2.2 ${w} 1.2" fill="none" stroke="${sp.brow}" stroke-width="${sp.small ? 2.6 : 3}" stroke-linecap="round"/></g>`;
  }

  // Клюв по умолчанию — короткий совиный; у вида может быть свой: beak: {jaw, top} —
  // строки SVG, у подклювья (jaw) обязателен class="f-jaw": его двигают голос и эмоции.
  const OWL_BEAK = {
    jaw: '<path class="f-jaw" d="M55.5 70 L64.5 70 L60 77.5 Z" fill="#d9480f"/>',
    top: '<path d="M54 66.5 Q60 63.5 66 66.5 L60 76 Z" fill="#f59f00"/>',
  };

  function mouth(sp) {
    if (sp.beak) {
      const b = sp.beak === true ? OWL_BEAK : sp.beak;
      return `<g class="f-beak">${b.jaw}${b.top}</g>`;
    }
    const [x, y] = sp.mouth;
    const teeth = sp.teeth
      ? `<g class="f-teeth"><rect x="-3.6" y="0.4" width="3.4" height="6" rx="1" fill="#fffdf2" stroke="#c9b98f" stroke-width=".6"/>
           <rect x="0.2" y="0.4" width="3.4" height="6" rx="1" fill="#fffdf2" stroke="#c9b98f" stroke-width=".6"/></g>`
      : '';
    return `<g transform="translate(${x} ${y})"><path class="f-mouth" d="${mouthPath(MOUTHS.rest)}" fill="#4a1f1f"
      stroke="#2b1010" stroke-width="2" stroke-linejoin="round"/>${teeth}</g>`;
  }

  // Слой настроений: пот, пар, злой румянец, венка, искры, слеза, сон, звёзды.
  function extras(sp) {
    const [lx, ey] = sp.eyes;
    return `<g class="f-fx">
      <g class="f-blush"><ellipse cx="${lx - 5}" cy="${ey + 12}" rx="6" ry="3.4" fill="#ff8fab" opacity=".55"/>
        <ellipse cx="${125 - lx}" cy="${ey + 12}" rx="6" ry="3.4" fill="#ff8fab" opacity=".55"/></g>
      <g class="f-flush"><ellipse cx="60" cy="${ey - 14}" rx="17" ry="8" fill="#ff2a2a" opacity=".22"/>
        <ellipse cx="${lx - 5}" cy="${ey + 11}" rx="7.5" ry="4.5" fill="#ff3b3b" opacity=".55"/>
        <ellipse cx="${125 - lx}" cy="${ey + 11}" rx="7.5" ry="4.5" fill="#ff3b3b" opacity=".55"/></g>
      <path class="f-sweat" d="M92 34 Q86 43 89 47 Q92 50 95 47 Q98 43 92 34 Z" fill="#74c0fc" stroke="#1c7ed6" stroke-width="1"/>
      <path class="f-tear" d="M${lx - 2} ${ey + 7} Q${lx - 6} ${ey + 14} ${lx - 3} ${ey + 16} Q${lx} ${ey + 17} ${lx + 0.5} ${ey + 13} Z" fill="#74c0fc"/>
      <path class="f-vein" d="M86 27 l4 4 m0 -4 l-4 4 M83 29 q3 -1 3 -4 M93 29 q-3 -1 -3 -4 M83 29 q3 1 3 4 M93 29 q-3 1 -3 4"
        stroke="#e03131" stroke-width="2.4" fill="none" stroke-linecap="round"/>
      <g class="f-steam" fill="#f8f9fa" stroke="#ced4da" stroke-width="1"><circle cx="27" cy="30" r="7.5"/><circle cx="93" cy="30" r="7.5"/>
        <circle cx="20" cy="19" r="5.5"/><circle cx="100" cy="19" r="5.5"/><circle cx="33" cy="16" r="4"/><circle cx="87" cy="16" r="4"/></g>
      <g class="f-sparkle"><path d="M18 30 l2 -6 l2 6 l6 2 l-6 2 l-2 6 l-2 -6 l-6 -2 Z" fill="#ffe066"/>
        <path d="M98 22 l1.5 -4.5 l1.5 4.5 l4.5 1.5 l-4.5 1.5 l-1.5 4.5 l-1.5 -4.5 l-4.5 -1.5 Z" fill="#ffe066"/>
        <path d="M100 70 l1.2 -3.6 l1.2 3.6 l3.6 1.2 l-3.6 1.2 l-1.2 3.6 l-1.2 -3.6 l-3.6 -1.2 Z" fill="#fff3bf"/></g>
      <g class="f-zzz" fill="#dee2e6" font-weight="900" font-family="Inter, DejaVu Sans, sans-serif">
        <text x="84" y="34" font-size="12">z</text><text x="93" y="24" font-size="15">Z</text></g>
      <g class="f-dizzy" fill="#ffe066"><path d="M30 26 l1.5 -4 l1.5 4 l4 1.5 l-4 1.5 l-1.5 4 l-1.5 -4 l-4 -1.5 Z"/>
        <path d="M60 14 l1.5 -4 l1.5 4 l4 1.5 l-4 1.5 l-1.5 4 l-1.5 -4 l-4 -1.5 Z"/>
        <path d="M90 26 l1.5 -4 l1.5 4 l4 1.5 l-4 1.5 l-1.5 4 l-1.5 -4 l-4 -1.5 Z"/></g>
    </g>`;
  }

  function create(key, size = 64) {
    const kind = CAST[key] || 'fox';
    const sp = SPECIES[kind];
    const id = `fc${++uid}`;
    const node = document.createElement('div');
    node.className = 'face';
    node.dataset.species = kind;
    node.dataset.key = key;
    node.style.width = node.style.height = `${size}px`;
    node.innerHTML = `<svg viewBox="0 0 120 120" xmlns="${NS}">
      <defs><clipPath id="${id}"><circle cx="60" cy="60" r="57"/></clipPath>
        <radialGradient id="${id}-bg" cx="50%" cy="38%" r="70%"><stop offset="0" stop-color="${sp.ring}" stop-opacity=".55"/>
          <stop offset="1" stop-color="${sp.bg}"/></radialGradient></defs>
      <circle cx="60" cy="60" r="58" fill="url(#${id}-bg)"/>
      <g clip-path="url(#${id})"><g class="f-bob">
        <g class="f-body">${sp.body}</g>
        <g class="f-head">${sp.back}${sp.head}${eye(id, sp, -1)}${eye(id, sp, 1)}${brow(sp, -1)}${brow(sp, 1)}${mouth(sp)}${sp.top}</g>
      </g>${extras(sp)}</g>
      <circle cx="60" cy="60" r="57.5" fill="none" stroke="${sp.ring}" stroke-width="3"/>
    </svg>`;
    node._mouth = node.querySelector('.f-mouth');
    node._jaw = node.querySelector('.f-jaw');
    node._base = sp.lid || 0;
    node._look = [0, 0];
    node._talk = 0;
    node.querySelector('.f-bob').style.animationDelay = `${(-Math.random() * 4).toFixed(2)}s`;
    emote(node, 'neutral');
    blinkLoop(node);
    return node;
  }

  // ------------------------------------------------------------ управление
  function emote(node, emo) {
    if (!node || node.dataset.emo === emo) return;
    const e = EMO[emo] || EMO.neutral;
    node.dataset.emo = emo;
    node.dataset.eyes = e.eyes || 'open';
    const st = node.style;
    st.setProperty('--lid', String(Math.max(node._base, e.lid ?? 0.12)));
    const [bl, al, br, ar] = e.brows;
    st.setProperty('--byl', `${bl}px`);
    st.setProperty('--bal', `${al}deg`);
    st.setProperty('--byr', `${br}px`);
    st.setProperty('--bar', `${-ar}deg`);
    st.setProperty('--ps', String(e.ps || 1));
    st.setProperty('--head', `${e.head || 0}deg`);
    node._emoLook = e.look || null;
    applyLook(node);
    if (!node._talk) setMouth(node, e.mouth);
  }

  function setMouth(node, name) {
    if (node._mouth) node._mouth.style.d = `path("${mouthPath(MOUTHS[name] || MOUTHS.rest)}")`;
    if (node._jaw) {
      const open = { grin: 0.8, o: 1, shout: 1, smile: 0.25, wobble: 0.3 }[name] || 0;
      node._jaw.style.transform = `translateY(${(open * 4).toFixed(2)}px)`;
    }
  }

  function applyLook(node) {
    const [dx, dy] = node._emoLook || node._look;
    node.style.setProperty('--px', `${(dx * 1.9).toFixed(2)}px`);
    node.style.setProperty('--py', `${(dy * 1.6).toFixed(2)}px`);
  }

  function look(node, dx, dy) {
    if (!node) return;
    node._look = [Math.max(-1, Math.min(1, dx)), Math.max(-1, Math.min(1, dy))];
    applyLook(node);
  }

  function tilt(node, level) {
    if (node) node.dataset.tilt = String(Math.max(0, Math.min(3, level | 0)));
  }

  // Губы под голос: уровень громкости 0…1 на каждый кадр.
  function talk(node, level) {
    if (!node) return;
    const was = node._talk > 0;
    node._talk = level;
    node.classList.toggle('talking', level > 0);
    if (level > 0) {
      const k = Math.min(1, level);
      if (node._mouth) node._mouth.style.d = `path("${mouthPath([6 + k * 1.5, -0.6, -0.6, -0.6 - k * 2.4, 1.6 + k * 9, 0.5 + k * 0.4])}")`;
      if (node._jaw) node._jaw.style.transform = `translateY(${(k * 5).toFixed(2)}px)`;
    } else if (was) {
      setMouth(node, (EMO[node.dataset.emo] || EMO.neutral).mouth);
    }
  }

  function blinkLoop(node) {
    const next = 2200 + Math.random() * 4200;
    setTimeout(() => {
      if (!node.isConnected && node._born) return;  // узел выкинули — моргать некому
      node._born = true;
      node.classList.add('blink');
      setTimeout(() => node.classList.remove('blink'), 130);
      if (Math.random() < 0.18) setTimeout(() => {  // иногда — дважды подряд
        node.classList.add('blink');
        setTimeout(() => node.classList.remove('blink'), 110);
      }, 260);
      blinkLoop(node);
    }, next);
  }

  return { create, emote, tilt, look, talk, species: (key) => CAST[key] || 'fox', EMOTIONS: Object.keys(EMO) };
})();
