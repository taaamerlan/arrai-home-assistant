'use strict';
const TEXTS = {
  en: {
    waiting: ['Connect this home to Arrai', 'Arrai opens in a new tab. Confirm there, and this page updates by itself.'],
    online: ['Connected to Arrai', 'Ask in the chat: “What is on at home?”'],
    offline: ['Connecting to Arrai…', 'If this takes more than a minute, check the internet connection.'],
    problem: ['Home Assistant is not ready', 'Arrai cannot read your devices yet. The details are in the log of this app.'],
    no_server: ['Arrai does not answer', 'Check the internet connection. Trying again…'],
    go: 'Connect to Arrai', open: 'Open the home in Arrai', scan: 'Or scan this with your phone',
    again: 'Connect to another account', back: 'Keep the current account',
    shared: 'Arrai sees only the devices you share with Assist: Settings, Voice assistants, Expose.',
    people: 'You can invite your family in Arrai.',
  },
  ru: {
    waiting: ['Подключи этот дом к Arrai', 'Arrai откроется в новой вкладке. Подтверди там, и эта страница обновится сама.'],
    online: ['Дом подключён к Arrai', 'Спроси в чате: «Что включено дома?»'],
    offline: ['Подключаюсь к Arrai…', 'Если это длится больше минуты, проверь интернет.'],
    problem: ['Home Assistant не готов', 'Arrai пока не может прочитать устройства. Подробности в журнале этого приложения.'],
    no_server: ['Arrai не отвечает', 'Проверь интернет. Пробую снова…'],
    go: 'Подключить к Arrai', open: 'Открыть дом в Arrai', scan: 'Или наведи камеру телефона',
    again: 'Подключить к другому аккаунту', back: 'Оставить нынешний аккаунт',
    shared: 'Arrai видит только устройства, открытые для Assist: Настройки, Голосовые ассистенты, Доступ к объектам.',
    people: 'Близких можно пригласить в Arrai.',
  },
  uk: {
    waiting: ['Підключи цей дім до Arrai', 'Arrai відкриється в новій вкладці. Підтверди там, і ця сторінка оновиться сама.'],
    online: ['Дім підключено до Arrai', 'Запитай у чаті: «Що ввімкнено вдома?»'],
    offline: ['Підключаюся до Arrai…', 'Якщо це триває понад хвилину, перевір інтернет.'],
    problem: ['Home Assistant не готовий', 'Arrai поки не може прочитати пристрої. Подробиці в журналі цього застосунку.'],
    no_server: ['Arrai не відповідає', 'Перевір інтернет. Пробую знову…'],
    go: 'Підключити до Arrai', open: 'Відкрити дім в Arrai', scan: 'Або наведи камеру телефона',
    again: 'Підключити до іншого акаунта', back: 'Залишити нинішній акаунт',
    shared: 'Arrai бачить лише пристрої, відкриті для Assist: Налаштування, Голосові помічники, Доступ до сутностей.',
    people: 'Близьких можна запросити в Arrai.',
  },
  es: {
    waiting: ['Conecta esta casa a Arrai', 'Arrai se abre en otra pestaña. Confirma allí y esta página se actualiza sola.'],
    online: ['Casa conectada a Arrai', 'Pregunta en el chat: «¿Qué está encendido en casa?»'],
    offline: ['Conectando con Arrai…', 'Si tarda más de un minuto, comprueba la conexión a internet.'],
    problem: ['Home Assistant no está listo', 'Arrai aún no puede leer tus dispositivos. Los detalles están en el registro de esta aplicación.'],
    no_server: ['Arrai no responde', 'Comprueba la conexión a internet. Reintentando…'],
    go: 'Conectar a Arrai', open: 'Abrir la casa en Arrai', scan: 'O escanéalo con el móvil',
    again: 'Conectar a otra cuenta', back: 'Mantener la cuenta actual',
    shared: 'Arrai solo ve los dispositivos que compartes con Assist: Configuración, Asistentes de voz, Exponer.',
    people: 'Puedes invitar a tu familia en Arrai.',
  },
};
const lang = navigator.languages.map(l => l.slice(0, 2)).find(l => TEXTS[l]) || 'en';
const T = TEXTS[lang];
const $ = id => document.getElementById(id);
document.documentElement.lang = lang;
let links = null; // how many links were made, once this home has been linked
let again = null; // the same number, when the user wants another account

function show(s) {
  const kind = s.state === 'online' && s.problem ? 'problem' : s.state;
  [$('title').textContent, $('text').textContent] = T[kind];
  const url = s.url || s.home_url;
  $('go').hidden = !url;
  if (url) { $('go').href = url; $('go').textContent = s.url ? T.go : T.open; }
  $('phone').hidden = !s.qr;
  if (s.qr) {
    $('qr').setAttribute('viewBox', `0 0 ${s.qr.size} ${s.qr.size}`);
    $('qr').querySelector('path').setAttribute('d', s.qr.path);
    $('scan').textContent = T.scan;
  }
  $('again').hidden = links === null;
  $('again').textContent = again === null ? T.again : T.back;
  $('note').textContent = s.state === 'online' ? T.people : T.shared;
}

let round = 0; // only the newest question may answer
let timer;
async function look() {
  clearTimeout(timer);
  const mine = ++round;
  let s = { state: 'no_server' };
  try {
    const r = await fetch('state' + (again === null ? '' : '?again=' + again));
    if (r.ok) s = await r.json();
  } catch { /* the app is restarting, or there is no network */ }
  if (mine !== round) return;
  if (s.links !== undefined) { links = s.links; again = null; }
  show(s);
  if (!document.hidden) timer = setTimeout(look, 3000);
}
$('again').addEventListener('click', () => { again = again === null ? links : null; look(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) look(); });
show({ state: 'offline' });
look();
