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
    const artwork = document.documentElement.dataset.siteTheme === 'starlight' ? new Image(458, 280) : null;
    if (artwork) {
      artwork.className = 'startup-art';
      artwork.alt = '';
      // A cached single-play WebP can remain on its last frame after logout.
      artwork.src = '/assets/starlight-trixie.webp?play=' + Date.now();
      overlay.querySelector('.startup-prompt').prepend(artwork);
    }
    // Let the 3.81 s scene finish before fading into the panel.
    const duration = artwork ? 4000 : 900;
    document.body.style.setProperty('--startup-duration', duration + 'ms');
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
        artwork?.remove();
        document.body.style.removeProperty('--startup-duration');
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
      const fallback = setTimeout(finish, duration + 100);
      finishCurrent = finish;
      overlay.addEventListener('animationend', event => {
        if (event.target === overlay) finish();
      }, options);
      artwork?.addEventListener('error', finish, options);
      overlay.addEventListener('pointerdown', finish, options);
      document.addEventListener('keydown', finish, options);
      document.addEventListener('visibilitychange', finish, options);
      motion.addEventListener('change', finish, options);
    });
  };
})();
