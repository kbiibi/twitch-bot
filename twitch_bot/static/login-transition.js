"use strict";
(() => {
  const panel = document.querySelector('#panel');
  const overlay = document.querySelector('#login-transition');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let finishCurrent;

  window.playLoginTransition = () => {
    finishCurrent?.();
    if (document.hidden || motion.matches) return;
    const page = panel.querySelector('.page:not([hidden])');
    overlay.querySelector('.startup-path').textContent = '~/' + page.id;
    const previousInert = panel.inert;
    panel.inert = true;
    document.body.classList.add('is-entering');
    overlay.hidden = false;

    return new Promise(resolve => {
      const listeners = new AbortController();
      const options = { signal: listeners.signal };
      function finish() {
        clearTimeout(fallback);
        listeners.abort();
        finishCurrent = null;
        overlay.hidden = true;
        document.body.classList.remove('is-entering');
        panel.inert = previousInert;
        const heading = page.querySelector('h1');
        if (heading && !panel.hidden && !document.hidden && !page.hidden) {
          heading.tabIndex = -1;
          heading.focus({ preventScroll: true });
        }
        resolve();
      }
      // Restore controls even if an extension disables CSS animations.
      const fallback = setTimeout(finish, 1000);
      finishCurrent = finish;
      overlay.addEventListener('animationend', event => {
        if (event.target === overlay) finish();
      }, options);
      overlay.addEventListener('pointerdown', finish, options);
      document.addEventListener('keydown', finish, options);
      document.addEventListener('visibilitychange', finish, options);
      motion.addEventListener('change', finish, options);
    });
  };
})();
