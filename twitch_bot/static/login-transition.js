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
        document.body.classList.remove('is-entering', 'is-loading-scene');
        panel.inert = previousInert;
        const heading = page.querySelector('h1');
        if (heading && !panel.hidden && !document.hidden && !page.hidden) {
          heading.tabIndex = -1;
          heading.focus({ preventScroll: true });
        }
        resolve();
      }
      // Bound the wait for the file as well as the animation itself.
      let fallback = setTimeout(finish, duration + 100);
      finishCurrent = finish;
      overlay.addEventListener('animationend', event => {
        if (event.target === overlay) finish();
      }, options);
      if (artwork) {
        document.body.classList.add('is-loading-scene');
        // A slow download must not use up the last frames of the scene.
        artwork.decode().then(() => {
          if (options.signal.aborted) return;
          document.body.classList.remove('is-loading-scene');
          clearTimeout(fallback);
          fallback = setTimeout(finish, duration + 100);
        }, () => {
          if (!options.signal.aborted) finish();
        });
      }
      overlay.addEventListener('pointerdown', finish, options);
      // The focused theme picker consumes Escape during bubbling.
      document.addEventListener('keydown', finish, { ...options, capture: true });
      document.addEventListener('visibilitychange', finish, options);
      motion.addEventListener('change', finish, options);
    });
  };
})();
