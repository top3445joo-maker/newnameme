// любая ошибка видна прямо на экране, без консоли разработчика
window.addEventListener('error', e => showError(`${e.message} (строка ${e.lineno})`));
window.addEventListener('unhandledrejection', e => showError(String(e.reason)));
function showError(text) {
  const box = document.getElementById('error-box');
  if (box) { box.textContent = 'Ошибка: ' + text; box.classList.remove('hidden'); }
}

// если скрипт Telegram не загрузился, приложение всё равно должно открываться
const tg = window.Telegram?.WebApp ?? {
  initData: '', initDataUnsafe: {}, expand() {}, ready() {}, sendData() {}, close() {},
  showAlert: (t, cb) => { alert(t); cb?.(); }, showConfirm: (t, cb) => cb(confirm(t)),
  HapticFeedback: { notificationOccurred() {}, impactOccurred() {} },
};
if (!window.Telegram) showError('не загрузился telegram-web-app.js');
tg.ready();
tg.expand();

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const params = new URLSearchParams(location.search);
// адрес api.py бот передаёт в ?api=, так его не надо вписывать в app.js после каждого запуска ngrok
const API_URL = params.get('api') || '';
const PET_HINT_AFTER_SEC = 120;
const ROUND_SEC = 60;

// точки на картинках питомцев (viewBox 122x122), куда надевать шапку, шарф и очки
const ANCHORS = {
  dachshund: { head: [97, 33, 26], neck: [91, 66, 20], eyes: [94, 106, 47, 3.6] },
  turtle: { head: [96, 43, 26], neck: [96, 73, 18], eyes: [90, 103, 56, 3.8] },
  kitten: { head: [60, 27, 34], neck: [60, 80, 36], eyes: [49, 71, 53, 5] },
  penguin: { head: [60, 27, 32], neck: [60, 66, 34], eyes: [51, 69, 47, 4.4] },
  owl: { head: [60, 22, 40], neck: [60, 74, 32], eyes: [46, 74, 50, 6.5] },
  dragon: { head: [60, 24, 30], neck: [60, 74, 34], eyes: [48, 72, 46, 5.2] },
};
const RARITY = { common: ['обычный', '#94a3b8'], rare: ['редкий', '#38bdf8'], epic: ['эпический', '#c084fc'], legendary: ['легендарный', '#f59e0b'] };
const MODES = { duel: '1 на 1', team: '2 на 2', race: 'Гонка', host: 'С ведущим' };
const PET_PHRASES = ['Решим ещё пару задач?', 'Я в тебя верю!', 'Ошибки — это тоже опыт', 'Серию не теряем!', 'Сегодня отличный день для комбинаторики'];


// ---------- значки: один набор, одна толщина линии ----------

const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8"/><path d="M18 14.8c1.8.7 3 2.4 3.5 5.2"/>',
  play: '<path d="M7.5 4.8v14.4L19 12z"/>',
  bag: '<path d="M5 8h14l-1 13H6z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4.2-6 8-6s7 2 8 6"/>',
  flame: '<path d="M12 21c-3.9 0-6.5-2.6-6.5-6 0-3.4 2.6-5.2 3.6-8.6.3 1.9 1.4 3 2.4 3.6.3-2.8 1.7-5.2 4-7 .1 3.4 3 5.6 3 10 0 4.6-2.8 8-6.5 8z"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.8l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="3"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  bell: '<path d="M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 21h4"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
};
const ic = name => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
document.querySelectorAll('[data-icon]').forEach(el => el.innerHTML = ic(el.dataset.icon));

// ---------- пружины ----------

// переходная функция пружины в замкнутом виде: значение зависит только от времени
function springStep(t, w = 14, z = 0.82) {
  if (t <= 0) return 0;
  const wd = w * Math.sqrt(1 - z * z);
  return 1 - Math.exp(-z * w * t) * (Math.cos(wd * t) + (z * w / wd) * Math.sin(wd * t));
}

// величина, у которой цель меняется много раз: сумма пружин, по одной на каждую смену цели,
// поэтому смена цели посреди движения не даёт рывка ни в положении, ни в скорости
class Spring {
  constructor(v) { this.base = v; this.steps = []; }
  target() { return this.steps.reduce((a, s) => a + s.d, this.base); }
  set(v, w) {
    const d = v - this.target();
    if (Math.abs(d) > 0.01) this.steps.push({ t0: performance.now(), d, w });
  }
  jump(v) { this.base = v; this.steps = []; }
  value(now) {
    let v = this.base;
    this.steps = this.steps.filter(s => {
      const t = (now - s.t0) / 1000;
      if (t > 2) { this.base += s.d; return false; }      // пружина давно успокоилась, переносим в основу
      v += s.d * springStep(t, s.w);
      return true;
    });
    return v;
  }
  busy() { return this.steps.length > 0; }
}

// индикатор вкладок: передний край бежит на быстрой пружине, задний догоняет на медленной,
// поэтому в движении индикатор вытягивается, а на месте снова становится ровной таблеткой
const liquids = [];
function liquid(bar) {
  if (bar.querySelector(':scope > .ind')) return;
  const ind = document.createElement('i');
  ind.className = 'ind';
  bar.prepend(ind);
  const item = { bar, ind, L: new Spring(0), R: new Spring(0), ready: false };
  liquids.push(item);
  placeLiquid(item, true);
}

function placeLiquid(item, instant) {
  const on = item.bar.querySelector(':scope > button.on');
  item.ind.style.opacity = on ? 1 : 0;
  // у закреплённой панели offsetParent пустой, поэтому видимость проверяем по размерам
  if (!on || !item.bar.getClientRects().length || !on.offsetWidth) return;
  const l = on.offsetLeft, r = l + on.offsetWidth;
  if (instant || !item.ready) { item.L.jump(l); item.R.jump(r); item.ready = true; }
  else {
    const right = l > item.L.target();
    item.L.set(l, right ? 13 : 24);
    item.R.set(r, right ? 24 : 13);
  }
  tick();
}

let ticking = false;
function tick() {
  if (ticking) return;
  ticking = true;
  requestAnimationFrame(function frame() {
    const now = performance.now();
    let busy = false;
    for (const it of liquids) {
      const l = it.L.value(now), r = it.R.value(now);
      it.ind.style.transform = `translateX(${l}px)`;
      it.ind.style.width = `${Math.max(8, r - l)}px`;
      busy ||= it.L.busy() || it.R.busy();
    }
    if (busy) requestAnimationFrame(frame); else ticking = false;
  });
}

// класс .on у кнопок меняет остальной код, индикатор просто следит за ним
new MutationObserver(muts => {
  const bars = new Set(muts.map(m => m.target.parentElement).filter(b => b?.classList.contains('seg') || b?.classList.contains('nav')));
  bars.forEach(b => { const it = liquids.find(x => x.bar === b); if (it) placeLiquid(it); });
}).observe(document.body, { attributes: true, attributeFilter: ['class'], subtree: true });

document.querySelectorAll('.seg, .nav').forEach(liquid);
addEventListener('resize', () => liquids.forEach(it => placeLiquid(it, true)));

// появление: размытие уходит, элемент поднимается на место; кривая та же пружина
const SPRING = 'linear(0, .07, .222, .396, .559, .697, .804, .882, .936, .972, .993, 1.004, 1.010, 1.011, 1.009, 1.006, 1.003, 1.001, 1)';
function enter(el, delay = 0, dy = 10) {
  el.animate([
    { opacity: 0, transform: `translateY(${dy}px) scale(.985)`, filter: 'blur(6px)' },
    { opacity: 1, transform: 'none', filter: 'blur(0)' },
  ], { duration: 560, delay, easing: SPRING, fill: 'backwards' });
}

// списки, которые приходят с сервера, появляются по одному элементу
const STAGGER = ['shop-grid', 'friend-list', 'friend-requests', 'events', 'p-items', 'p-cards', 'pet-wardrobe', 'pet-list',
  'stats-top', 'stats-days', 'stats-topics', 'room-players', 'p-stats', 'pet-stats', 'game-cards', 'game-places', 'task-body'];
const staggerObs = new MutationObserver(muts => {
  for (const box of new Set(muts.map(m => m.target))) {
    if (!box.offsetParent) continue;
    [...box.children].slice(0, 14).forEach((c, i) => enter(c, i * 35, 8));
  }
});
STAGGER.forEach(id => $(id) && staggerObs.observe($(id), { childList: true }));

// ---------- данные от бота ----------

function readDay() {
  const d = params.get('d');
  if (!d) return { mode: 'day', tasks: [], cards: [], me: null };
  try {
    const b64 = d.replace(/-/g, '+').replace(/_/g, '/');
    const bytes = Uint8Array.from(atob(b64 + '='.repeat((4 - b64.length % 4) % 4)), c => c.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch (e) {
    // кривые данные не должны ломать всё приложение: вкладки работают и без задач
    console.error('задачи не прочитались', e);
    return { mode: 'day', tasks: [], cards: [], me: null };
  }
}

const day = readDay();
let me = day.me || { name: tg.initDataUnsafe.user?.first_name || '', xp: 0, streak: 0, hints: 0, pet: null, wear: [] };
let profileData = null;
let current = 0;
let started = 0;
let hintsLeft = me.hints || 0;
const answers = [];
const caughtCards = [];
let locked = false;          // ответ на текущую задачу уже дан

// ---------- общие куски ----------

function toast(text, ms = 2200) {
  const t = $('toast');
  t.textContent = text;
  t.classList.remove('hidden');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add('hidden'), ms);
}

function petKind(image) {
  return (image || '').split('/').pop().split('.')[0];
}

// питомец с надетыми вещами: картинки вещей ставятся по точкам из ANCHORS
function petHtml(image, wear = [], size = 100) {
  if (!image) return '';
  const kind = petKind(image);
  const a = ANCHORS[kind];
  const k = size / 122;
  let html = `<div class="pet-box" style="width:${size}px;height:${size}px"><img src="${esc(image)}" style="width:${size}px">`;
  for (const w of wear || []) {
    const name = petKind(w);
    if (!a) break;
    let st = '';
    if (name === 'cap') { const [x, y, wd] = a.head; st = `left:${(x - wd / 2) * k}px;top:${(y - wd * 0.42) * k}px;width:${wd * k}px`; }
    else if (name === 'bow') { const [x, y, wd] = a.head; st = `left:${(x - wd * 0.1) * k}px;top:${(y - wd * 0.25) * k}px;width:${wd * 0.6 * k}px`; }
    else if (name === 'scarf') { const [x, y, wd] = a.neck; st = `left:${(x - wd / 2) * k}px;top:${(y - 3) * k}px;width:${wd * k}px`; }
    else if (name === 'glasses') { const [x1, x2, y, r] = a.eyes; const wd = (x2 - x1) * 1.9; st = `left:${((x1 + x2) / 2 - wd / 2) * k}px;top:${(y - r * 2) * k}px;width:${wd * k}px`; }
    else continue;
    html += `<img class="wear" src="${esc(w)}" style="${st}">`;
  }
  return html + '</div>';
}

function updateChips() {
  $('chip-streak').innerHTML = `${ic('flame')}${me.streak ?? 0}`;
  $('chip-xp').innerHTML = `${ic('star')}${me.xp ?? 0}`;
  $('title').textContent = me.name ? `Привет, ${me.name}` : 'Привет!';
}

// ---------- экраны ----------

function show(id) {
  if (id === 'task' && !day.tasks.length) return toast('Задачи открываются кнопкой «Решать» в чате с ботом');
  const was = document.querySelector('.screen.active')?.id;
  document.querySelectorAll('.screen').forEach(s => s.classList.toggle('active', s.id === id));
  document.querySelectorAll('.nav button').forEach(b => b.classList.toggle('on', b.dataset.go === id));
  window.scrollTo(0, 0);
  if (was !== id) enter($(id), 0, 14);
  $(id).querySelectorAll('.seg').forEach(b => { const it = liquids.find(x => x.bar === b); if (it) placeLiquid(it, true); });
  if (id === 'task') openTask(current);
  if (id === 'friends') {
    if (me.friend_code) $('my-code').textContent = me.friend_code;
    if (online()) request('friends');
    else $('friend-list').innerHTML = '<p class="note">Список друзей появится, когда приложение подключится к серверу</p>';
  }
  if (id === 'shop') request('shop', { kind: document.querySelector('#shop-tabs .on').dataset.kind });
  if (id === 'profile' || id === 'pet') request('profile');
  if (id === 'calendar') { request('calendar', { tab: document.querySelector('#cal-tabs .on').dataset.tab }); renderMonth(); }
  if (id === 'room') renderRoom();
}

document.addEventListener('click', e => {
  const go = e.target.closest('[data-go]');
  if (go) show(go.dataset.go);
});

// ---------- главная ----------

function renderHome() {
  updateChips();
  $('streak-big').textContent = `${me.streak ?? 0} ${plural(me.streak ?? 0, 'день', 'дня', 'дней')}`;
  $('premium-badge').classList.toggle('hidden', !me.premium);
  // дорога: задачи на сегодня, пройденные зелёные, текущая оранжевая
  const pts = day.tasks.map((_, i) => [[50, 30, 70, 50][i % 4], 88 - i * (80 / Math.max(1, day.tasks.length - 1 || 1))]);
  $('road').innerHTML = day.tasks.length ? `
    <svg viewBox="0 0 100 100" preserveAspectRatio="none"><polyline points="${pts.map(([x, y]) => `${x},${y}`).join(' ')}" /></svg>
    ${day.tasks.map((t, i) => {
      const a = answers[i];
      const cls = a ? (a.ok === false ? 'bad' : 'done') : i === current ? 'cur' : 'lock';
      return `<button class="node ${cls}" style="left:${pts[i][0]}%;top:${pts[i][1]}%" data-go="task">${a ? ic(a.ok === false ? 'x' : 'check') : i === current ? ic('play') : i + 1}</button>`;
    }).join('')}
    <div class="node-label" style="left:${pts[Math.min(current, pts.length - 1)][0]}%;top:${pts[Math.min(current, pts.length - 1)][1]}%">${esc(day.tasks[Math.min(current, day.tasks.length - 1)].topic)}</div>`
    : '<p class="note">Нажми «Решать» в чате с ботом, и здесь появятся задачи на сегодня</p>';
  $('home-pet').innerHTML = petHtml(me.pet?.image, me.wear, 96);
  $('pet-walk').classList.toggle('hidden', !me.pet);
  $('home-bubble').textContent = PET_PHRASES[Math.floor(Math.random() * PET_PHRASES.length)];
}

function plural(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}

document.querySelectorAll('#home-tabs [data-sub]').forEach(b => b.onclick = () => {
  document.querySelectorAll('#home-tabs [data-sub]').forEach(x => x.classList.toggle('on', x === b));
  $('home-today').classList.toggle('hidden', b.dataset.sub !== 'today');
  $('home-stats').classList.toggle('hidden', b.dataset.sub !== 'stats');
  if (b.dataset.sub === 'stats') request('stats') || renderStats(null);
});

function renderStats(s) {
  if (!s) {
    $('stats-top').innerHTML = `<div><b>${ic('flame')}${me.streak ?? 0}</b><small>серия</small></div><div><b>${ic('star')}${me.xp ?? 0}</b><small>XP</small></div><div><b>${me.level ?? '-'}</b><small>уровень</small></div><div><b>${ic('bulb')}${me.hints ?? 0}</b><small>подсказки</small></div>`;
    $('stats-days').innerHTML = '<p class="note">Подробная статистика появится, когда запущен сервер</p>';
    $('stats-topics').innerHTML = '';
    return;
  }
  $('stats-top').innerHTML = `<div><b>${s.avg_grade ?? '-'}</b><small>средняя оценка</small></div><div><b>${s.percent}%</b><small>верно</small></div><div><b>${s.place}</b><small>место среди друзей</small></div><div><b>${s.answers}</b><small>ответов</small></div>`;
  $('stats-days').innerHTML = s.days.length
    ? s.days.slice(0, 14).reverse().map(d => `<div class="grade g${d.grade}" title="${esc(d.day)}"><b>${d.grade}</b><small>${esc(String(d.day).slice(8, 10))}</small></div>`).join('')
    : '<p class="note">Пока нет решённых дней</p>';
  $('stats-topics').innerHTML = s.topics.map(t => `
    <div class="topic"><span>${esc(t.topic)}</span><div class="bar"><i style="width:${t.percent}%"></i></div><b>${t.percent}%</b></div>`).join('');
}

// ---------- задачи ----------

function openTask(i) {
  const t = day.tasks[i];
  if (!t) return showDone();
  locked = false;
  $('task-mode').textContent = day.mode === 'test' ? `Мини-тест ${i + 1}/${day.tasks.length}` : '';
  $('task-topic').textContent = `${t.topic} · ур. ${t.level}`;
  $('task-repeat').classList.toggle('hidden', !t.repeat);
  $('task-text').textContent = t.text;
  $('hints-chip').textContent = hintsLeft;
  $('hint-btn').classList.toggle('hidden', day.mode === 'test' || !t.hint);
  $('pet-hint').classList.add('hidden');
  $('sheet').classList.remove('up', 'ok', 'bad');
  $('task-buttons').classList.remove('hidden');
  renderChain();
  renderBody(t);
  started = Date.now();
}

function renderChain() {
  $('chain').innerHTML = day.tasks.map((_, i) => {
    const a = answers[i];
    const cls = i === current ? 'cur' : a ? (a.ok === false ? 'bad' : 'ok') : '';
    return `<span class="dot ${cls}"></span>`;
  }).join('');
}

// у каждого типа задачи свой ввод, ответ всегда собирается в строку
function renderBody(t) {
  const body = $('task-body');
  const o = t.options || {};
  if (t.type === 'choice') {
    body.innerHTML = o.map(v => `<button class="option">${esc(v)}</button>`).join('');
    body.querySelectorAll('.option').forEach(b => b.onclick = () => {
      if (locked) return;
      body.querySelectorAll('.option').forEach(x => x.classList.remove('on'));
      b.classList.add('on');
    });
  } else if (t.type === 'slider') {
    const mid = Math.round(((o.min ?? 0) + (o.max ?? 100)) / 2);
    body.innerHTML = `<div class="slider"><input type="range" id="ans" min="${o.min ?? 0}" max="${o.max ?? 100}" value="${mid}"><b id="slider-val">${mid}</b></div>`;
    $('ans').oninput = e => $('slider-val').textContent = e.target.value;
  } else if (t.type === 'grid') {
    const n = o.size || 4;
    body.innerHTML = `<div class="gridfield" style="grid-template-columns:repeat(${n},1fr)">${
      Array.from({ length: n * n }, (_, k) => `<button class="cell" data-rc="${Math.floor(k / n)},${k % n}"></button>`).join('')}</div>
      <small class="note">По ${o.per_line || 2} в каждой строке и столбце</small>`;
    body.querySelectorAll('.cell').forEach(c => c.onclick = () => !locked && c.classList.toggle('on'));
  } else if (t.type === 'steps') {
    const steps = Array.isArray(o) ? o : [];
    // шаги показываются по одному, последний шаг и есть ответ задачи
    body.innerHTML = steps.map((s, k) => `<div class="step ${k ? 'hidden' : ''}" data-k="${k}"><small>Шаг ${k + 1} из ${steps.length}</small><p>${esc(s)}</p>
      ${k < steps.length - 1 ? `<button class="btn ghost small" data-next="${k}">Дальше</button>` : '<input id="ans" placeholder="Ответ">'}</div>`).join('')
      || '<input id="ans" placeholder="Ответ">';
    body.querySelectorAll('[data-next]').forEach(b => b.onclick = () => {
      body.querySelector(`[data-k="${+b.dataset.next + 1}"]`).classList.remove('hidden');
      b.remove();
    });
  } else {
    body.innerHTML = '<input id="ans" inputmode="decimal" placeholder="Ответ, например 6 или 3/4" autocomplete="off">';
  }
}

function readAnswer(t) {
  if (t.type === 'choice') return document.querySelector('.option.on')?.textContent ?? '';
  if (t.type === 'grid') return [...document.querySelectorAll('.cell.on')].map(c => c.dataset.rc).join(';');
  return ($('ans')?.value ?? '').trim();
}

// 3/4, 0,75 и 0.75 считаются одним ответом, как в logic.same_answer на сервере
function toNumber(v) {
  const x = String(v).trim().replace(/\s/g, '').replace(',', '.');
  const m = x.match(/^(-?\d+(?:\.\d+)?)\/(-?\d+(?:\.\d+)?)$/);
  if (m) return +m[2] ? m[1] / m[2] : NaN;
  return x !== '' && !isNaN(x) ? +x : NaN;
}

function isCorrect(t, answer) {
  if (t.type === 'grid') {
    const { size = 4, per_line = 2 } = t.options || {};
    const cells = answer.split(';').filter(Boolean).map(c => c.split(',').map(Number));
    return [...Array(size).keys()].every(i =>
      cells.filter(([r]) => r === i).length === per_line && cells.filter(([, c]) => c === i).length === per_line);
  }
  const a = toNumber(answer), b = toNumber(t.answer);
  if (!isNaN(a) && !isNaN(b)) return Math.abs(a - b) < 1e-9;
  return String(answer).trim().toLowerCase() === String(t.answer ?? '').trim().toLowerCase();
}

$('answer-btn').onclick = () => {
  const t = day.tasks[current];
  if (locked) return;
  const answer = readAnswer(t);
  if (!answer) {
    tg.HapticFeedback.notificationOccurred('warning');
    shake(document.querySelector('#task .card'));
    return toast('Сначала выбери или впиши ответ');
  }
  locked = true;
  answers[current] = {
    id: t.id, answer,
    time_sec: Math.max(1, Math.round((Date.now() - started) / 1000)),
    hint: !!answers[current]?.hint,
    pet_spoke: !$('pet-hint').classList.contains('hidden'),
  };
  if (day.mode === 'day') maybeCard();
  // в мини-тесте ответы не показываем, иначе это уже не проверка уровня
  if (t.answer == null) return next();
  const ok = isCorrect(t, answer);
  answers[current].ok = ok;
  showSheet(ok, t);
};

function showSheet(ok, t) {
  const sheet = $('sheet');
  sheet.classList.remove('ok', 'bad');
  sheet.classList.add(ok ? 'ok' : 'bad', 'up');
  $('sheet-icon').innerHTML = ic(ok ? 'check' : 'x');
  $('sheet-title').textContent = ok ? ['Верно!', 'Отлично!', 'Так держать!'][Math.floor(Math.random() * 3)] : 'Не совсем';
  $('sheet-xp').textContent = ok ? `+${me.premium ? 20 : 10} XP` : '';
  const right = t.type === 'grid' ? '' : `Правильный ответ: ${t.answer}. `;
  $('sheet-text').textContent = (ok ? '' : right) + (t.explanation || (ok ? '' : 'Задача вернётся в повторе, разберём её ещё раз'));
  $('sheet-next').textContent = current < day.tasks.length - 1 ? 'Дальше' : 'Закончить';
  $('task-buttons').classList.add('hidden');
  if (!ok) shake(document.querySelector('#task .card'));
  tg.HapticFeedback.notificationOccurred(ok ? 'success' : 'error');
  renderChain();
}

function shake(el) {
  el.classList.remove('shake');
  void el.offsetWidth;
  el.classList.add('shake');
}

$('sheet-next').onclick = () => next();

function next() {
  current++;
  renderHome();
  openTask(current);
}

$('hint-btn').onclick = () => {
  const t = day.tasks[current];
  if (answers[current]?.hint) return tg.showAlert(t.hint);
  if (hintsLeft <= 0) return tg.showAlert('Подсказки на эту неделю закончились. Ещё можно купить: /buy в чате с ботом');
  hintsLeft--;
  answers[current] = { ...(answers[current] || {}), hint: true };
  $('hints-chip').textContent = hintsLeft;
  tg.showAlert(t.hint);
};

setInterval(() => {
  if (!$('task').classList.contains('active') || !started || locked) return;
  const sec = Math.round((Date.now() - started) / 1000);
  $('timer').textContent = `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
  const t = day.tasks[current];
  // питомец приходит с вводной подсказкой, если ученик думает дольше двух минут; лимит подсказок не тратится
  if (day.mode === 'day' && me.pet && t?.intro_hint && sec >= PET_HINT_AFTER_SEC && $('pet-hint').classList.contains('hidden')) {
    $('pet-hint-pic').innerHTML = petHtml(me.pet.image, me.wear, 86);
    $('pet-hint-text').textContent = t.intro_hint;
    $('pet-hint').classList.remove('hidden');
    tg.HapticFeedback.impactOccurred('light');
  }
}, 1000);

// иногда питомец просто пробегает по экрану
setInterval(() => {
  if (!$('task').classList.contains('active') || !me.pet || Math.random() > 0.25) return;
  const run = $('pet-run');
  run.innerHTML = petHtml(me.pet.image, me.wear, 60);
  run.classList.remove('hidden');
  run.style.animation = 'none';
  void run.offsetWidth;
  run.style.animation = '';
  setTimeout(() => run.classList.add('hidden'), 4000);
}, 15000);

// карточка с крылышками пролетает по волнистой линии; поймал — она улетает в «Профиль»
function maybeCard() {
  const cards = day.cards || [];
  const card = cards[Math.floor(Math.random() * cards.length)];
  if (!card || Math.random() > card.chance) return;
  setTimeout(() => flyCard(card), 700);
}

function flyCard(card) {
  const fc = $('flycard');
  $('flycard-text').textContent = card.text.replace(/\{(\w+)\}/g, '$1');
  fc.classList.remove('hidden', 'caught');
  fc.style.transition = 'none';
  const W = innerWidth, H = innerHeight;
  const fromLeft = Math.random() < 0.5;
  const y0 = H * (0.2 + Math.random() * 0.3);
  const dur = 4200;
  const t0 = performance.now();
  let caught = false;
  function frame() {
    const now = performance.now();
    if (caught) return;
    const p = (now - t0) / dur;
    if (p >= 1) return fc.classList.add('hidden');
    const x = (fromLeft ? -160 + p * (W + 320) : W + 160 - p * (W + 320));
    const wave = Math.sin(p * Math.PI * 3);
    const y = y0 + wave * 50 - Math.sin(p * Math.PI) * 60;
    // наклон по направлению полёта: вверх — нос вверх
    const tilt = Math.cos(p * Math.PI * 3) * -18 * (fromLeft ? 1 : -1);
    fc.style.transform = `translate(${x - 80}px, ${y}px) rotate(${tilt}deg)`;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
  fc.onclick = () => {
    if (caught) return;
    caught = true;
    if (!caughtCards.includes(card.id)) caughtCards.push(card.id);
    tg.HapticFeedback.notificationOccurred('success');
    const target = document.querySelector('.nav [data-go="profile"]').getBoundingClientRect();
    fc.classList.add('caught');
    fc.style.transition = 'transform .8s cubic-bezier(.5,-0.4,.7,1), opacity .8s';
    fc.style.transform = `translate(${target.left - 70}px, ${target.top - 40}px) rotate(540deg) scale(.15)`;
    setTimeout(() => {
      fc.classList.add('hidden');
      const nav = document.querySelector('.nav [data-go="profile"]');
      nav.classList.remove('bump'); void nav.offsetWidth; nav.classList.add('bump');
      toast('Карточка в коллекции! Её можно бросить в мини-олимпиаде');
    }, 800);
  };
}

function showDone() {
  const done = answers.filter(Boolean);
  const right = done.filter(a => a.ok).length;
  const checked = done.some(a => a.ok !== undefined);
  $('done-title').textContent = day.mode === 'test' ? 'Мини-тест пройден' : 'Задачи на сегодня решены';
  $('done-text').textContent = (checked ? `Верно ${right} из ${done.length}. ` : `Ответов: ${done.length}. `)
    + (caughtCards.length ? `Поймано карточек: ${caughtCards.length}. ` : '') + 'Отправь ответы, и бот посчитает XP и серию.';
  document.querySelectorAll('.screen').forEach(s => s.classList.toggle('active', s.id === 'done'));
}

$('send-btn').onclick = () => {
  // sendData закрывает приложение, бот ответит в чат
  tg.sendData(JSON.stringify({ mode: day.mode, answers: answers.filter(Boolean).map(({ ok, ...a }) => a), caught_cards: caughtCards }));
};

// ---------- сервер (магазин, друзья, календарь, мини-олимпиады) ----------

let ws;
let wsReady = false;
let lastClose = '';
const online = () => ws?.readyState === WebSocket.OPEN && wsReady;

function connect() {
  // с кнопки обычной клавиатуры initData пустая, тогда входим по пропуску, который подписал бот
  const auth = tg.initData ? `init=${encodeURIComponent(tg.initData)}` : params.get('t') ? `t=${params.get('t')}` : '';
  if (!API_URL || !auth) return;
  ws = new WebSocket(`${API_URL}?${auth}`);
  ws.onmessage = e => {
    const msg = JSON.parse(e.data);
    (handlers[msg.type] || (() => {}))(msg);
  };
  ws.onclose = e => {
    wsReady = false;
    lastClose = e.reason === 'bad initData' ? 'Сервер не пустил: в «запуск бота.bat» и «запуск сервера.bat» разные токены' : '';
    setTimeout(connect, 3000);
  };
}

function request(type, extra = {}) {
  if (!online()) {
    if (type !== 'stats') toast(lastClose || (API_URL
      ? 'Сервер не отвечает. Если его перезапускали, нажми /start в боте и открой приложение заново'
      : 'Сервер не подключён: запусти «запуск сервера.bat», потом /start в боте'), 4500);
    return false;
  }
  ws.send(JSON.stringify({ type, ...extra }));
  return true;
}

const handlers = {
  hello(msg) {
    wsReady = true;
    if (!msg.registered) return show('login');
    request('profile');
  },
  error(msg) { toast(msg.text, 3500); },
  stats(msg) { renderStats(msg.stats); },
  profile(msg) {
    profileData = msg.profile;
    const p = profileData;
    me = { ...me, name: p.name, xp: p.xp, streak: p.streak, level: p.level, hints: p.hints,
      pet: p.pet && { name: p.pet.pet_name, image: p.pet.image, rarity: p.pet.rarity },
      wear: p.items.filter(i => i.is_equipped && i.kind === 'pet_wear').map(i => i.image),
      color: p.items.find(i => i.is_equipped && i.kind === 'profile_color')?.image,
      frame: p.items.find(i => i.is_equipped && i.kind === 'decor')?.image };
    renderHome();
    renderProfile();
    renderPet();
  },
  shop(msg) {
    me.xp = msg.xp; updateChips();
    $('shop-grid').innerHTML = msg.items.map(i => `
      <div class="item ${i.owned ? 'owned' : ''}">
        ${i.rarity ? `<span class="rarity" style="background:${RARITY[i.rarity][1]}">${RARITY[i.rarity][0]}</span>` : ''}
        <div class="ipic">${itemPic(i)}</div><b>${esc(i.name)}</b>
        ${i.owned ? '<span class="price own">куплено</span>'
          : i.price_xp != null ? `<button class="price" data-buy="${i.id}" data-cost="${i.price_xp}">${ic('star')}${i.price_xp}</button>`
          : `<span class="price money">${Math.round(i.price)} тг</span>`}
      </div>`).join('');
  },
  bought(msg) {
    me.xp = msg.xp; updateChips();
    toast(msg.ok ? 'Куплено! Надеть можно в профиле' : 'Не хватает XP');
    if (msg.ok) { tg.HapticFeedback.notificationOccurred('success'); request('shop', { kind: document.querySelector('#shop-tabs .on').dataset.kind }); request('profile'); }
  },
  friends(msg) {
    $('my-code').textContent = msg.code;
    $('friend-requests').innerHTML = msg.requests.map(r => `
      <div class="friend req"><div class="ava">${esc(r.name[0])}</div><div class="fi"><b>${esc(r.name)}</b><small>хочет дружить</small></div>
      <button class="btn green xs" data-accept="${r.id}">Принять</button></div>`).join('');
    $('friend-list').innerHTML = msg.list.length ? msg.list.map(f => `
      <div class="friend" data-friend="${f.id}"><div class="ava">${esc(f.name[0])}</div>
      <div class="fi"><b>${esc(f.name)}</b><small>ур. ${f.level ?? '-'} · ${ic('star')}${f.xp} · ${ic('flame')}${f.streak_days}</small></div>
      <div class="minipet">${petHtml(f.pet_image, [], 44)}</div></div>`).join('') : '<p class="note">Пока никого. Поделись своим кодом</p>';
  },
  friend_added(msg) { toast(msg.ok ? 'Заявка отправлена' : 'Код не найден'); request('friends'); },
  friend_profile(msg) {
    const p = msg.profile;
    $('fr-name').textContent = p.name;
    $('fr-level').textContent = `Уровень ${p.level ?? '-'} · код ${p.friend_code}`;
    $('fr-avatar').textContent = p.name[0];
    $('fr-stats').innerHTML = `<div><b>${ic('flame')}${p.streak}</b><small>серия</small></div><div><b>${ic('star')}${p.xp}</b><small>XP</small></div><div><b>${p.cards.length}</b><small>карточек</small></div><div><b>${p.items.filter(i => i.kind === 'pet').length}</b><small>питомцев</small></div>`;
    const wear = p.items.filter(i => i.is_equipped && i.kind === 'pet_wear').map(i => i.image);
    $('fr-pet').innerHTML = petHtml(p.pet?.image, wear, 140);
    $('fr-pet-name').textContent = p.pet ? `${p.pet.pet_name} · ${RARITY[p.pet.rarity][0]}` : 'Питомца пока нет';
    $('fr-remove').onclick = () => tg.showConfirm(`Удалить ${p.name} из друзей?`, ok => { if (ok) { request('remove_friend', { id: p.id }); show('friends'); } });
    document.querySelectorAll('.screen').forEach(s => s.classList.toggle('active', s.id === 'friend'));
  },
  calendar(msg) { calData = msg; renderEvents(); renderMonth(); },
  note_saved() { toast('Сохранено'); request('calendar', { tab: document.querySelector('#cal-tabs .on').dataset.tab }); },
  email_bound() { toast('Почта привязана'); $('password').value = ''; },
  login(msg) {
    if (!msg.ok) return toast('Почта или пароль не подошли');
    toast('С возвращением!');
    request('profile');
    show('home');
  },
  room(msg) { room = msg.room; renderRoom(); renderGame(); },
  my_cards(msg) { myCards = msg.cards; renderGame(); },
  task(msg) { gameTask = { ...msg, mine: true, at: Date.now() }; answered = null; renderGame(); $('game-answer').value = ''; $('game-answer').focus(); },
  watch(msg) { gameTask = { ...msg, mine: false, at: Date.now() }; answered = null; renderGame(); },
  answered(msg) { answered = msg.ok; tg.HapticFeedback.notificationOccurred(msg.ok ? 'success' : 'error'); renderGame(); },
  result(msg) {
    gameTask = null;
    const names = Object.fromEntries((room?.players || []).map(p => [p.id, p.name]));
    const winners = Object.keys(msg.points).map(id => names[id]).filter(Boolean);
    toast(`Ответ: ${msg.answer}. ${winners.length ? 'Очки: ' + winners.join(', ') : 'Никто не решил'}`, 3000);
    if (room?.turn === meId() || room?.mode === 'host') request('my_cards');
    renderGame();
  },
  finished(msg) {
    gameTask = null;
    const names = Object.fromEntries((room?.players || []).map(p => [p.id, p.name]));
    $('game-places').innerHTML = Object.entries(msg.places).sort((a, b) => a[1] - b[1]).map(([id, place]) => `
      <div class="place-row p${place}"><b>${place}</b><span>${esc(names[id])}</span><span>${msg.scores[id]} очк.</span>${msg.prize[id] ? `<small>+${msg.prize[id]} XP</small>` : ''}</div>`).join('');
    $('game-final').classList.remove('hidden');
    room = { ...room, status: 'finished' };
    renderGame();
    request('profile');
  },
};

// ---------- магазин ----------

function itemPic(i) {
  if (i.kind === 'pet') return petHtml(i.image, [], 64);
  if (i.kind === 'profile_color') return `<div class="swatch" style="background:${esc(i.image)}"></div>`;
  return i.image ? `<img src="${esc(i.image)}" class="thing">` : '';
}

document.querySelectorAll('#shop-tabs [data-kind]').forEach(b => b.onclick = () => {
  document.querySelectorAll('#shop-tabs [data-kind]').forEach(x => x.classList.toggle('on', x === b));
  request('shop', { kind: b.dataset.kind });
});

document.addEventListener('click', e => {
  const buy = e.target.closest('[data-buy]');
  if (buy) tg.showConfirm(`Купить за ${buy.dataset.cost} XP?`, ok => ok && request('buy_xp', { item_id: +buy.dataset.buy }));
  const eq = e.target.closest('[data-equip]');
  if (eq) request('equip', { id: +eq.dataset.equip });
  const acc = e.target.closest('[data-accept]');
  if (acc) request('accept_friend', { id: +acc.dataset.accept });
  const fr = e.target.closest('[data-friend]');
  if (fr) request('friend_profile', { id: +fr.dataset.friend });
  const join = e.target.closest('[data-join]');
  if (join) request('join_olympiad', { id: +join.dataset.join });
  const del = e.target.closest('[data-del]');
  if (del) tg.showConfirm('Удалить заметку?', ok => ok && request('delete_note', { id: +del.dataset.del }));
  const thr = e.target.closest('[data-throw]');
  if (thr) request('throw', { card_id: +thr.dataset.throw });
});

// ---------- профиль и питомец ----------

function renderProfile() {
  const p = profileData;
  if (!p) return;
  $('p-name').textContent = p.name;
  $('p-level').textContent = `Уровень ${p.level ?? 'не выбран'} · код дружбы ${p.friend_code}`;
  $('p-premium').classList.toggle('hidden', !p.premium_until || new Date(p.premium_until) < new Date(new Date().toDateString()));
  $('p-premium').textContent = `Премиум до ${p.premium_until}`;
  $('avatar').style.background = me.color || '';
  $('avatar').dataset.letter = p.name[0];
  $('avatar-frame').classList.toggle('hidden', !me.frame);
  if (me.frame) $('avatar-frame').src = me.frame;
  $('p-stats').innerHTML = `<div><b>${ic('flame')}${p.streak}</b><small>серия</small></div><div><b>${ic('star')}${p.xp}</b><small>XP</small></div><div><b>${ic('bulb')}${p.hints}</b><small>подсказки</small></div><div><b>${p.cards.length}</b><small>карточек</small></div>`;
  $('p-cards').innerHTML = p.cards.length ? p.cards.map(c => `<div class="mc"><b>${esc(c.text.replace(/\{(\w+)\}/g, '$1'))}</b><small>${esc(c.topic)}</small></div>`).join('')
    : '<p class="note">Лови карточки, когда решаешь задачи дня</p>';
  $('p-pet').innerHTML = petHtml(p.pet?.image, me.wear, 70);
  $('p-pet-name').textContent = p.pet ? p.pet.pet_name : 'Питомца пока нет';
  $('p-pet-kind').textContent = p.pet ? `${p.pet.kind} · ${RARITY[p.pet.rarity][0]} · ур. ${p.pet.pet_level}` : 'Купи в каталоге';
  const things = p.items.filter(i => ['profile_color', 'decor'].includes(i.kind));
  $('p-items').innerHTML = things.length ? things.map(i => `
    <div class="item ${i.is_equipped ? 'on' : ''}"><div class="ipic">${itemPic(i)}</div><b>${esc(i.name)}</b>
    <button class="price ${i.is_equipped ? 'own' : ''}" data-equip="${i.id}">${i.is_equipped ? 'Снять' : 'Выбрать'}</button></div>`).join('')
    : '<p class="note">Краски и рамки продаются в каталоге</p>';
  $('p-email-note').textContent = p.email ? `Привязана почта ${p.email}. Можно сменить пароль` : 'Если потеряешь Telegram, войдёшь в аккаунт по почте и паролю';
  if (p.email) $('email').value = p.email;
}

function renderPet() {
  const p = profileData;
  if (!p) return;
  const pet = p.pet;
  $('pet-big').innerHTML = pet ? petHtml(pet.image, me.wear, 190) : '<p class="note">Питомца пока нет. Такса и черепашка стоят по 300 XP</p>';
  $('pet-rarity').textContent = pet ? RARITY[pet.rarity][0] : '';
  $('pet-rarity').style.background = pet ? RARITY[pet.rarity][1] : 'transparent';
  $('pet-name').textContent = pet ? pet.pet_name : '';
  $('pet-kind').textContent = pet ? `${pet.kind} · с тобой ${pet.days} ${plural(pet.days, 'день', 'дня', 'дней')}` : '';
  $('pet-stats').innerHTML = pet ? [
    ['Уровень', `${pet.pet_level}`, pet.pet_xp % 100, `${pet.pet_xp % 100} / 100 XP до следующего`],
    ['Удача', `+${pet.luck}% к шансу карточки`, pet.luck * 6.6, ''],
    ['Проговорил подсказок', `${pet.spoken}`, Math.min(100, pet.spoken * 5), ''],
  ].map(([a, b, w, c]) => `<div class="pstat"><div class="psrow"><small>${a}</small><b>${b}</b></div><div class="bar"><i style="width:${w}%"></i></div>${c ? `<small class="note left">${c}</small>` : ''}</div>`).join('') : '';
  $('pet-list').innerHTML = p.items.filter(i => i.kind === 'pet').map(i => `
    <button class="own-pet ${i.is_equipped ? 'cur' : ''}" data-equip="${i.id}">${petHtml(i.image, [], 50)}<small>${esc(i.pet_name)}</small></button>`).join('')
    + '<button class="own-pet add" data-go="shop">+</button>';
  const wear = p.items.filter(i => i.kind === 'pet_wear');
  $('pet-wardrobe').innerHTML = wear.length ? wear.map(i => `
    <div class="item ${i.is_equipped ? 'on' : ''}"><div class="ipic">${itemPic(i)}</div><b>${esc(i.name)}</b>
    <button class="price ${i.is_equipped ? 'own' : ''}" data-equip="${i.id}">${i.is_equipped ? 'Снять' : 'Надеть'}</button></div>`).join('')
    : '<p class="note">Одежда продаётся в каталоге</p>';
}

$('pet-rename').onclick = () => {
  const pet = profileData?.pet;
  if (!pet) return;
  const name = prompt('Новое имя питомца', pet.pet_name);
  if (name) request('rename_pet', { id: pet.id, name });
};

$('bind-email').onclick = () => request('bind_email', { email: $('email').value, password: $('password').value });
$('l-btn').onclick = () => request('login', { email: $('l-email').value, password: $('l-password').value });

// ---------- друзья ----------

$('add-friend').onclick = () => request('add_friend', { code: $('friend-code').value.trim().toUpperCase() });
$('copy-code').onclick = () => navigator.clipboard?.writeText($('my-code').textContent).then(() => toast('Код скопирован'));

// ---------- календарь ----------

let calData = { events: [], mine: [] };
let monthShift = 0;

function renderMonth() {
  const now = new Date();
  const first = new Date(now.getFullYear(), now.getMonth() + monthShift, 1);
  $('m-title').textContent = first.toLocaleDateString('ru-RU', { month: 'long', year: 'numeric' });
  const days = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const offset = (first.getDay() + 6) % 7;      // неделя с понедельника
  const ymd = d => `${first.getFullYear()}-${String(first.getMonth() + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  const olymp = new Set(calData.events.filter(e => !e.user_id).flatMap(e => spanDays(e.starts_on, e.ends_on)));
  const notes = new Set((calData.mine || []).map(e => e.starts_on).filter(Boolean));
  const today = new Date().toISOString().slice(0, 10);
  $('m-days').innerHTML = '<span></span>'.repeat(offset) + Array.from({ length: days }, (_, i) => {
    const d = ymd(i + 1);
    const cls = [olymp.has(d) && 'olymp', notes.has(d) && 'dnote', d === today && 'today'].filter(Boolean).join(' ');
    return `<span class="d ${cls}">${i + 1}</span>`;
  }).join('');
}

function spanDays(a, b) {
  if (!a) return [];
  const out = [];
  for (let d = new Date(a); d <= new Date(b || a) && out.length < 31; d.setDate(d.getDate() + 1)) out.push(d.toISOString().slice(0, 10));
  return out;
}

function fmtDate(e) {
  if (!e.starts_on) return ['—', 'позже'];
  const s = new Date(e.starts_on);
  const mon = s.toLocaleDateString('ru-RU', { month: 'short' });
  return [e.ends_on && e.ends_on !== e.starts_on ? `${s.getDate()}–${new Date(e.ends_on).getDate()}` : String(s.getDate()), mon];
}

function renderEvents() {
  const joined = new Set((calData.mine || []).map(n => n.olympiad_id).filter(Boolean));
  $('events').innerHTML = calData.events.length ? calData.events.map(e => {
    const [d, m] = fmtDate(e);
    const mine = !!e.user_id;
    const kz = e.country === 'Казахстан';
    return `<div class="event ${mine ? 'mine' : kz ? 'kz' : 'world'}">
      <div class="evd"><b>${esc(d)}</b><small>${esc(m)}</small></div>
      <div class="evt"><b>${esc(e.title)}</b><small>${mine ? (e.note ? esc(e.note) : 'моя заметка') + (e.remind_at ? ' · напомню' : '')
        : esc([e.city, e.country].filter(Boolean).join(', ')) + (e.note ? ' · ' + esc(e.note) : '')}</small></div>
      ${mine ? `<button class="btn ghost xs" data-del="${e.id}">${ic('x')}</button>`
        : joined.has(e.id) ? '<span class="chip xp">участвую</span>' : `<button class="btn ghost xs" data-join="${e.id}">Участвую</button>`}
    </div>`;
  }).join('') : '<p class="note">Здесь пока пусто</p>';
}

document.querySelectorAll('#cal-tabs [data-tab]').forEach(b => b.onclick = () => {
  document.querySelectorAll('#cal-tabs [data-tab]').forEach(x => x.classList.toggle('on', x === b));
  request('calendar', { tab: b.dataset.tab });
});
$('m-prev').onclick = () => { monthShift--; renderMonth(); };
$('m-next').onclick = () => { monthShift++; renderMonth(); };

$('n-save').onclick = () => {
  const date = $('n-date').value;
  const title = $('n-title').value.trim();
  if (!title) return toast('Напиши название');
  const before = +$('n-remind').value;
  let remind = null;
  if (date && before >= 0) {
    const r = new Date(date);
    r.setDate(r.getDate() - before);
    remind = `${r.toISOString().slice(0, 10)} ${before === 0 ? '08:00' : '18:00'}`;   // время сервера
  }
  request('add_note', { title, date: date || null, note: $('n-text').value.trim() || null, remind_at: remind });
  ['n-title', 'n-date', 'n-text'].forEach(id => $(id).value = '');
  show('calendar');
};

// ---------- мини-олимпиады ----------

let room = null;
let myCards = [];
let gameTask = null;
let answered = null;
const meId = () => profileData?.id;

function renderRoom() {
  const inRoom = room && room.status !== 'finished';
  $('room-out').classList.toggle('hidden', !!inRoom);
  $('room-in').classList.toggle('hidden', !inRoom);
  if (!inRoom) return;
  if (room.status === 'playing' && document.querySelector('#room.active')) return showGame();
  $('room-code').textContent = room.code;
  $('room-mode').textContent = MODES[room.mode];
  $('room-players').innerHTML = room.players.map(p => `
    <div class="friend"><div class="ava ${p.team ? 't' + p.team : ''}">${esc(p.name[0])}</div>
    <div class="fi"><b>${esc(p.name)}</b><small>${p.host ? 'ведущий' : p.team ? 'команда ' + p.team : 'игрок'}${p.online ? '' : ' · не в сети'}</small></div></div>`).join('');
  $('room-start').classList.toggle('hidden', room.owner !== meId());
}

function showGame() {
  document.querySelectorAll('.screen').forEach(s => s.classList.toggle('active', s.id === 'game'));
  $('game-final').classList.add('hidden');
  request('my_cards');
}

function renderGame() {
  if (!room) return;
  if (room.status === 'playing' && !document.querySelector('#game.active')) showGame();
  const players = room.players.filter(p => !p.host);
  const max = Math.max(1, ...players.map(p => p.score));
  $('game-round').textContent = `${MODES[room.mode]} · раунд ${room.round || 1}/${room.max_rounds}`;
  // столбы: чем больше очков, тем выше
  $('game-cols').innerHTML = players.map(p => `
    <div class="col"><div class="colbar ${p.team ? 't' + p.team : ''} ${p.id === meId() ? 'me' : ''}" style="height:${20 + 140 * p.score / max}px"><b>${p.score}</b></div>
    <div class="ava s">${esc(p.name[0])}</div><small>${esc(p.name)}</small></div>`).join('');
  const myTurn = ['duel', 'team'].includes(room.mode) ? room.turn === meId() : room.mode === 'host' && room.owner === meId();
  const playing = room.status === 'playing';
  $('game-throw').classList.toggle('hidden', !(playing && myTurn && !gameTask));
  $('game-cards').innerHTML = (myCards.length ? myCards : [{ id: 0, text: 'Случайная карточка', topic: 'любая тема' }]).map(c => `
    <button class="mc" data-throw="${c.id}"><b>${esc(c.text.replace(/\{(\w+)\}/g, '$1'))}</b><small>${esc(c.topic)}</small></button>`).join('');
  $('game-task').classList.toggle('hidden', !gameTask);
  if (gameTask) {
    $('game-topic').textContent = gameTask.topic;
    $('game-text').textContent = gameTask.text;
    const by = room.players.find(p => p.id === gameTask.thrown_by)?.name;
    $('game-who').textContent = (by ? `бросил ${by}` : 'задача от сервера') + (gameTask.mine ? '' : ' · решают соперники');
  }
  $('game-answer-row').classList.toggle('hidden', !(gameTask?.mine && answered === null));
  $('game-wait').textContent = !playing ? '' : gameTask?.mine && answered !== null ? (answered ? 'Верно! Ждём остальных' : 'Неверно. Ждём остальных')
    : gameTask && !gameTask.mine ? 'Соперники решают задачу' : !myTurn && !gameTask ? 'Ход другого игрока' : '';
  $('game-end').classList.toggle('hidden', !(playing && room.owner === meId() && room.mode === 'host'));
}

setInterval(() => {
  if (!gameTask) return;
  const left = Math.max(0, gameTask.left_sec - Math.floor((Date.now() - gameTask.at) / 1000));
  $('game-timer').textContent = `0:${String(left).padStart(2, '0')}`;
}, 500);

document.querySelectorAll('.mode').forEach(m => m.onclick = () => document.querySelectorAll('.mode').forEach(x => x.classList.toggle('on', x === m)));
$('room-create').onclick = () => request('create_room', { mode: document.querySelector('.mode.on').dataset.mode });
$('room-join').onclick = () => request('join', { code: $('room-join-code').value.trim().toUpperCase() });
$('room-start').onclick = () => request('start');
$('room-leave').onclick = () => { request('leave'); room = null; renderRoom(); };
$('game-answer-btn').onclick = () => {
  const a = $('game-answer').value.trim();
  if (a) request('answer', { answer: a });
};
$('game-answer').addEventListener('keydown', e => e.key === 'Enter' && $('game-answer-btn').click());
$('game-end').onclick = () => tg.showConfirm('Завершить мини-олимпиаду?', ok => ok && request('end'));

document.addEventListener('click', e => {
  const pet = e.target.closest('#home-pet .pet-box, #pet-big .pet-box, #fr-pet .pet-box, #p-pet .pet-box');
  if (!pet) return;
  pet.classList.remove('jump'); void pet.offsetWidth; pet.classList.add('jump');
  const heart = document.createElement('span');
  heart.className = 'heart';
  heart.textContent = ['❤', '★', '♪'][Math.floor(Math.random() * 3)];
  pet.appendChild(heart);
  setTimeout(() => heart.remove(), 1000);
  tg.HapticFeedback.impactOccurred('light');
});

// ---------- старт ----------

renderHome();
if (day.mode === 'test') show('task');
connect();
