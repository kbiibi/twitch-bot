"use strict";
(() => {
  // The line pattern is static between resizes, including on high-DPI screens.
  const canvas = document.querySelector('#linework');
  const ctx = canvas.getContext('2d');
  function draw() {
    if (!ctx) return;
    const w = canvas.width = innerWidth, h = canvas.height = innerHeight;
    const count = Math.min(28, Math.max(14, Math.round(w / 55)));
    for (let line = 0; line < count; line++) {
      let x = w * Math.random(), y = h * Math.random();
      ctx.strokeStyle = 'rgb(240 240 235)';
      ctx.globalAlpha = .035 + Math.random() * .05;
      ctx.beginPath();
      ctx.moveTo(x, y);
      const segments = 3 + Math.floor(Math.random() * 4);
      for (let i = 0; i < segments; i++) {
        x += w * .55 * (Math.random() - .5);
        y += h * .55 * (Math.random() - .5);
        ctx.lineTo(x, y);
      }
      ctx.stroke();
    }
  }
  draw();
  let resizeTimer;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(draw, 200);
  });

  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const translations = {
    ru: ['Вход в панель', 'Пароль панели', 'Войти', 'Пароль указан в терминале при запуске бота.'],
    uk: ['Вхід до панелі', 'Пароль панелі', 'Увійти', 'Пароль вказано в терміналі під час запуску бота.'],
    en: ['Panel login', 'Panel password', 'Sign in', 'Find the password in the terminal when the bot starts.']
  };
  const login = document.querySelector('#login');
  const heading = document.querySelector('#login-heading');
  let typingTimer;
  function localize() {
    const locale = navigator.language.split('-')[0];
    login.lang = ['be', 'kk', 'ru'].includes(locale) ? 'ru' : locale === 'uk' ? 'uk' : 'en';
    const [title, placeholder, action, hint] = translations[login.lang];
    const field = document.querySelector('#password');
    field.placeholder = placeholder;
    field.setAttribute('aria-label', placeholder);
    document.querySelector('#login-action').textContent = action;
    document.querySelector('#login-hint').textContent = hint;
    heading.parentElement.setAttribute('aria-label', title);
    clearTimeout(typingTimer);
    let length = motion.matches || login.hidden ? title.length : 1;
    function type() {
      heading.textContent = title.slice(0, length);
      if (length++ < title.length) typingTimer = setTimeout(type, 45);
    }
    type();
  }
  window.addEventListener('languagechange', localize);
  motion.addEventListener('change', localize);
  // Wait for the session check so a restored panel never flashes the login form.
  new MutationObserver(() => {
    if (!login.hidden) localize();
    else clearTimeout(typingTimer);
  }).observe(login, {attributes: true, attributeFilter: ['hidden']});
  localize();

  const marks = document.querySelectorAll('.brand-mark');
  const favicon = document.querySelector('link[rel=icon]');
  const labels = document.querySelectorAll('.brand-name');
  const names = ['KbiibiiisiBot', 'twitch_bot', '>:D'];
  let alias = 0, frame = 0, nameTimer, markTimer;
  function showMark() {
    const src = '/assets/mark-' + (frame + 1) + '.svg';
    for (const image of marks) image.src = src;
    favicon.href = src;
  }
  function typeName(length, deleting = false) {
    const name = names[alias];
    for (const label of labels) {
      label.textContent = name.slice(0, length);
      label.classList.toggle('emote', name === '>:D');
    }
    if (motion.matches || document.hidden) return;
    if (deleting && !length) {
      alias = (alias + 1) % names.length;
      nameTimer = setTimeout(() => typeName(1), 70);
    } else if (deleting) {
      nameTimer = setTimeout(() => typeName(length - 1, true), 40);
    } else if (length < name.length) {
      nameTimer = setTimeout(() => typeName(length + 1), 70);
    } else {
      nameTimer = setTimeout(() => typeName(length - 1, true), 30000);
    }
  }
  function animate() {
    clearTimeout(nameTimer);
    clearInterval(markTimer);
    if (motion.matches) {
      frame = alias = 0;
      showMark();
      typeName(names[0].length);
    } else if (!document.hidden) {
      typeName(0);
      markTimer = setInterval(() => {
        frame = (frame + 1) % 5;
        showMark();
      }, 1500);
    }
  }
  motion.addEventListener('change', animate);
  document.addEventListener('visibilitychange', animate);
  animate();
})();
