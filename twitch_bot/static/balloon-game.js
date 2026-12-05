/* A small local game: no Twitch messages, network requests or background rounds. */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.BalloonGame = api;
  if (root && root.document) {
    const boot = () => {
      const page = root.document.getElementById("balloon-game");
      if (page && !page.balloonGame) page.balloonGame = new api.Controller(page, root);
    };
    if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", boot, {once:true});
    else boot();
  }
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";
  const PALETTE = Object.freeze([
    {key:"red-heart", name:"Розовый · сердце", color:"#ee809f", shadow:"#bf527e", light:"#ffd6df", symbol:[".XX.XX.","XXXXXXX","XXXXXXX",".XXXXX.","..XXX..","...X..."]},
    {key:"blue-diamond", name:"Голубой · ромб", color:"#81bce9", shadow:"#5582bf", light:"#d5eeff", symbol:["...X...","..XXX..",".XXXXX.","XXXXXXX",".XXXXX.","..XXX..","...X..."]},
    {key:"gold-star", name:"Жёлтый · звезда", color:"#efd17d", shadow:"#c69a4d", light:"#fff0bd", symbol:["...X...","...X...","XXXXXXX",".XXXXX.","..XXX..",".XX.XX.",".X...X."]},
    {key:"mint-leaf", name:"Мятный · лист", color:"#8bd3b4", shadow:"#579f89", light:"#d8f7df", symbol:["....XXX","..XXXXX",".XXX.XX","XXX.XXX","XX.XXX.","XXXXX..","XXX...."]},
    {key:"violet-moon", name:"Сиреневый · луна", color:"#ba9be3", shadow:"#8763b5", light:"#ecddff", symbol:["..XXXX.",".XXXX..","XXXX...","XXXX...","XXXXX..",".XXXXX.","..XXXX."]},
    {key:"peach-cross", name:"Персиковый · крестик", color:"#edaa83", shadow:"#bc785f", light:"#ffe5c7", symbol:["..XXX..","..XXX..","XXXXXXX","XXXXXXX","XXXXXXX","..XXX..","..XXX.."]}
  ].map(Object.freeze));
  const KEYS = new Set(PALETTE.map(item => item.key));
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const finite = (value, fallback = 0) => Number.isFinite(value) ? value : fallback;
  const sample = random => clamp(finite(random(), 0), 0, 0.999999999);
  const formatTime = milliseconds => (Math.max(0, finite(milliseconds)) / 1000).toFixed(3).replace(".", ",") + " с";

  class Round {
    constructor(random = Math.random) {
      this.random = random;
      this.id = 0;
      this.reset();
    }
    reset() {
      this.id++;
      this.state = "idle";
      this.startedAt = 0;
      this.launchedAt = 0;
      this.revealAt = 0;
      this.stoppedElapsed = 0;
      this.mistakes = 0;
      this.target = "";
      this.order = [];
    }
    start(now, delay = 0) {
      this.reset();
      this.state = "running";
      this.launchedAt = finite(now);
      this.revealAt = this.launchedAt + Math.max(0, finite(delay));
      this.order = PALETTE.map(item => item.key);
      for (let i = this.order.length - 1; i > 0; i--) {
        const j = Math.floor(sample(this.random) * (i + 1));
        [this.order[i], this.order[j]] = [this.order[j], this.order[i]];
      }
      this.reveal(now);
    }
    reveal(now) {
      if (this.state !== "running" || this.target || now < this.revealAt) return false;
      this.target = this.order[Math.floor(sample(this.random) * this.order.length)];
      // Measure from the frame that actually displays the sample, even after a stall.
      this.startedAt = now;
      return true;
    }
    elapsed(now) {
      return this.state === "running" ? !this.target ? 0 : Math.max(0, finite(now, this.startedAt) - this.startedAt) : this.stoppedElapsed;
    }
    catch(key, now, roundId = this.id) {
      if (this.state !== "running" || roundId !== this.id || !this.target || !KEYS.has(key)) return "ignored";
      if (key !== this.target) {
        this.mistakes++;
        return "wrong";
      }
      this.stoppedElapsed = this.elapsed(now);
      this.state = "won";
      return "won";
    }
    interrupt(now) {
      if (this.state !== "running") return false;
      this.stoppedElapsed = this.elapsed(now);
      this.state = "interrupted";
      return true;
    }
  }

  // Each balloon has its own cell: none can cover the target or drift off-screen.
  function layout(width, height, count = PALETTE.length) {
    width = Math.max(1, finite(width, 1));
    height = Math.max(1, finite(height, 1));
    count = Math.max(1, Math.floor(finite(count, 1)));
    // Pick the grid with the most room for a full sprite. A narrow phone can
    // fit two columns comfortably, whereas six rows would shrink touch targets.
    let columns = 1, bestFit = -Infinity;
    for (let candidate = 1; candidate <= Math.min(count, 3); candidate++) {
      const fit = Math.min((width / candidate - 14) / 64, (height / Math.ceil(count / candidate) - 14) / 88);
      if (fit > bestFit) { bestFit = fit; columns = candidate; }
    }
    const rows = Math.ceil(count / columns);
    const cellWidth = width / columns, cellHeight = height / rows;
    const scale = Math.min(1, Math.max(0.01, (cellWidth - 14) / 64), Math.max(0.01, (cellHeight - 14) / 88));
    const spriteWidth = Math.max(1, Math.min(width, Math.floor(64 * scale)));
    const spriteHeight = Math.max(1, Math.min(height, Math.floor(88 * scale)));
    return Array.from({length:count}, (_, index) => {
      const column = index % columns, row = Math.floor(index / columns);
      return {
        x:clamp(column * cellWidth + (cellWidth - spriteWidth) / 2, 0, width - spriteWidth),
        y:clamp(row * cellHeight + (cellHeight - spriteHeight) / 2, 0, height - spriteHeight),
        width:spriteWidth, height:spriteHeight,
        amplitudeX:Math.max(0, Math.min(70, (cellWidth - spriteWidth - 16) * 0.4)),
        amplitudeY:Math.max(0, Math.min(28, (cellHeight - spriteHeight - 16) * 0.4)),
        arenaWidth:width, arenaHeight:height, index
      };
    });
  }

  function position(cell, elapsed, reducedMotion = false) {
    elapsed = Math.max(0, finite(elapsed));
    const duration = reducedMotion ? 200 : 1100;
    const delay = reducedMotion ? 0 : cell.index * 50;
    const progress = clamp((elapsed - delay) / duration, 0, 1);
    const eased = 1 - Math.pow(1 - progress, 3);
    const seconds = elapsed / 1000;
    const wander = reducedMotion ? 0 : eased;
    const x = cell.x + Math.sin(seconds * (0.57 + cell.index * 0.037) + cell.index * 1.7) * cell.amplitudeX * wander;
    const restingY = cell.y + (reducedMotion ? 0 : Math.sin(seconds * 0.71 + cell.index * 2.1) * cell.amplitudeY);
    const y = (cell.arenaHeight + 8) * (1 - eased) + restingY * eased;
    return {
      x:clamp(x, 0, Math.max(0, cell.arenaWidth - cell.width)),
      y:progress === 1 ? clamp(y, 0, Math.max(0, cell.arenaHeight - cell.height)) : y,
      width:cell.width, height:cell.height,
      reachable:y >= 0 && y + cell.height <= cell.arenaHeight,
      launched:progress === 1
    };
  }

  function art(document, definition) {
    const namespace = "http://www.w3.org/2000/svg";
    const node = (tag, attrs) => {
      const element = document.createElementNS(namespace, tag);
      for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, String(value));
      return element;
    };
    const svg = node("svg", {viewBox:"0 0 32 44", class:"balloon-art", "aria-hidden":"true", focusable:"false", "shape-rendering":"crispEdges"});
    svg.append(node("path", {d:"M15 31H17V34H15V37H17V40H15V44", fill:"none", stroke:"#ded0d9", "stroke-width":1}));
    svg.append(node("path", {d:"M10 1H22V3H26V6H28V10H30V20H28V25H25V28H21V30H18V32H14V30H11V28H7V25H4V20H2V10H4V6H6V3H10Z", fill:"#292338"}));
    svg.append(node("path", {d:"M10 3H22V5H25V8H27V11H28V20H26V24H23V27H20V28H12V27H9V24H6V20H4V11H6V8H7V5H10Z", fill:definition.color}));
    svg.append(node("path", {d:"M25 8H27V11H28V20H26V24H23V27H20V28H12V27H20V25H23V22H25Z", fill:definition.shadow}));
    svg.append(node("path", {d:"M10 5H17V7H10V9H8V14H6V10H8V7H10Z", fill:definition.light}));
    svg.append(node("path", {d:"M14 29H18V31H20V33H12V31H14Z", fill:definition.shadow}));
    const symbolWidth = definition.symbol[0].length;
    const offsetX = Math.floor((32 - symbolWidth) / 2), offsetY = 13;
    definition.symbol.forEach((line, y) => {
      [...line].forEach((pixel, x) => {
        if (pixel === "X") svg.append(node("rect", {x:offsetX + x, y:offsetY + y, width:1, height:1, fill:"#40334f"}));
      });
    });
    return svg;
  }

  class Controller {
    constructor(page, window) {
      this.page = page;
      this.window = window;
      this.document = window.document;
      const find = id => page.querySelector("#balloon-" + id);
      this.arena = find("arena");
      this.startButton = find("start");
      this.resetButton = find("reset");
      this.target = find("target");
      this.time = find("time");
      this.best = find("best");
      this.mistakes = find("mistakes");
      this.status = find("status");
      this.result = find("result");
      this.resultTime = find("result-time");
      if (!this.arena || !this.startButton || !this.target || !this.time) return;
      this.round = new Round();
      this.frame = 0;
      this.balloons = [];
      this.cells = [];
      this.flashes = new Set();
      this.channel = "";
      this.record = null;
      this.reflow = null;
      this.media = window.matchMedia("(prefers-reduced-motion: reduce)");
      this.field = this.document.createElement("div");
      this.field.className = "balloon-field";
      this.arena.prepend(this.field);
      this.startButton.addEventListener("click", event => this.start(event.detail === 0));
      this.resetButton?.addEventListener("click", () => this.reset());
      page.querySelectorAll("[data-balloon-restart]").forEach(button => button.addEventListener("click", () => this.start(true)));
      this.tick = this.tick.bind(this);
      this.lifecycle = () => {
        if (!this.available()) this.interrupt();
        else this.loadRecord();
      };
      this.visibilityListener = () => { if (this.document.hidden || this.document.visibilityState === "hidden") this.interrupt(); };
      this.hashListener = () => { if (window.location.hash.slice(1) !== page.id) this.interrupt(); };
      this.document.addEventListener("visibilitychange", this.visibilityListener);
      window.addEventListener("hashchange", this.hashListener);
      window.addEventListener("pagehide", () => this.interrupt());
      window.addEventListener("storage", event => {
        if (event.key === "balloon-game:best:v1:" + this.currentChannel()) this.loadRecord(true);
      });
      this.observer = new window.MutationObserver(this.lifecycle);
      this.observer.observe(page, {attributes:true, attributeFilter:["hidden"]});
      const panel = this.document.getElementById("panel");
      if (panel) this.observer.observe(panel, {attributes:true, attributeFilter:["hidden"]});
      this.resizeObserver = window.ResizeObserver ? new window.ResizeObserver(() => this.resize()) : null;
      this.resizeObserver?.observe(this.arena);
      if (!this.resizeObserver) window.addEventListener("resize", () => this.resize());
      this.media.addEventListener?.("change", () => this.resize());
      this.reset();
    }
    now() { return this.window.performance.now(); }
    available() {
      const panel = this.document.getElementById("panel");
      return this.window.location.hash.slice(1) === this.page.id && !this.page.hidden && !panel?.hidden && !this.document.hidden && this.document.visibilityState !== "hidden";
    }
    currentChannel() {
      // The main panel's state is populated asynchronously after authentication.
      try { if (typeof state !== "undefined" && state?.channel) return String(state.channel).toLowerCase(); } catch (_) { /* script may load before app.js */ }
      return this.document.getElementById("channel-name")?.textContent.trim().toLowerCase() || "browser";
    }
    loadRecord(refresh = false) {
      const channel = this.currentChannel();
      if (channel === this.channel && !refresh) return;
      if (channel !== this.channel) {
        this.channel = channel;
        this.record = null;
      }
      try {
        const stored = Number(this.window.localStorage.getItem("balloon-game:best:v1:" + channel));
        if (Number.isFinite(stored) && stored > 0 && (this.record === null || stored < this.record)) this.record = stored;
      } catch (_) { /* Storage is optional, including in private browsing. */ }
      this.renderRecord();
    }
    renderRecord() {
      if (!this.best) return;
      this.best.textContent = this.record === null ? "—" : formatTime(this.record);
      this.best.dataset.elapsedMs = this.record === null ? "" : String(this.record);
    }
    setState() {
      const state = this.round.state;
      this.page.dataset.gameState = this.page.dataset.state = this.arena.dataset.state = state;
      this.startButton.textContent = state === "running" ? "Начать заново" : state === "won" ? "Новый раунд" : "Начать игру";
      if (this.resetButton) this.resetButton.disabled = state === "idle";
      if (this.mistakes) this.mistakes.textContent = String(this.round.mistakes);
    }
    showTime(elapsed) {
      this.time.textContent = formatTime(elapsed);
      this.time.dataset.elapsedMs = String(elapsed);
      if (this.resultTime) {
        this.resultTime.textContent = formatTime(elapsed);
        this.resultTime.dataset.elapsedMs = String(elapsed);
      }
    }
    stopFrame() {
      if (this.frame) this.window.cancelAnimationFrame(this.frame);
      this.frame = 0;
      for (const timer of this.flashes) this.window.clearTimeout(timer);
      this.flashes.clear();
    }
    reset() {
      this.stopFrame();
      this.round.reset();
      this.field.replaceChildren();
      this.balloons = [];
      this.reflow = null;
      this.target.replaceChildren();
      delete this.target.dataset.key;
      this.target.removeAttribute("aria-label");
      this.target.removeAttribute("role");
      this.target.textContent = "Узнаешь в начале раунда";
      if (this.result) this.result.hidden = true;
      if (this.status) this.status.textContent = "Нажми «Начать игру» и поймай шарик с нужным цветом и символом.";
      this.showTime(0);
      this.setState();
      this.loadRecord();
    }
    start(keyboard = false) {
      if (!this.available()) return;
      this.stopFrame();
      this.loadRecord(true);
      this.round.start(this.now(), 2000 + Math.floor(sample(Math.random) * 3001));
      this.keyboardStart = keyboard;
      this.focusedBalloon = false;
      this.reflow = null;
      if (this.result) this.result.hidden = true;
      this.field.replaceChildren();
      this.balloons = [];
      const token = this.round.id;
      for (const key of this.round.order) {
        const definition = PALETTE.find(item => item.key === key);
        const button = this.document.createElement("button");
        button.type = "button";
        button.className = "catch-balloon";
        button.dataset.key = key;
        button.setAttribute("aria-label", "Поймать шарик: " + definition.name.toLowerCase());
        button.disabled = true;
        button.append(art(this.document, definition));
        button.addEventListener("click", () => this.catch(button, token));
        this.balloons.push({button, key, position:null});
        this.field.append(button);
      }
      this.target.replaceChildren();
      delete this.target.dataset.key;
      this.target.removeAttribute("role");
      this.target.removeAttribute("aria-label");
      this.target.textContent = "Жди шарик-образец…";
      if (this.status) this.status.textContent = "Шарики уже летят. Цель появится через случайную паузу — приготовься!";
      this.setState();
      // Settle the phone HUD before launching the wave.
      if (this.window.innerWidth <= 700) {
        const hud = this.page.querySelector(".balloon-game-hud");
        (hud || this.arena).scrollIntoView({block:"start", behavior:"instant"});
      }
      const delay = this.round.revealAt - this.round.launchedAt;
      this.round.launchedAt = this.now();
      this.round.revealAt = this.round.launchedAt + delay;
      this.resize(true);
      this.arena.focus({preventScroll:true});
      this.tick();
    }
    showTarget() {
      const definition = PALETTE.find(item => item.key === this.round.target);
      const label = this.document.createElement("span");
      label.className = "balloon-target-name sr-only";
      label.textContent = definition.name;
      this.target.replaceChildren(art(this.document, definition), label);
      this.target.dataset.key = this.round.target;
      this.target.setAttribute("role", "img");
      this.target.setAttribute("aria-label", "Цель: " + definition.name.toLowerCase());
      if (this.status) this.status.textContent = "Поймай такой же шарик, как в карточке цели. Время идёт!";
    }
    resize(initial = false) {
      if (!this.balloons.length || this.round.state !== "running") return;
      const width = this.arena.clientWidth, height = this.arena.clientHeight;
      if (width <= 0 || height <= 0) return;
      const previous = this.cells[0];
      const sameBounds = previous && previous.arenaWidth === width && previous.arenaHeight === height;
      if (!initial && sameBounds) return;
      this.cells = layout(width, height, this.balloons.length);
      // A viewport resize never restarts the launch or the stopwatch.
      this.reflow = !initial && this.balloons.every(item => item.position) ? {
        at:this.now(), from:this.balloons.map(item => ({...item.position}))
      } : null;
      this.draw(this.now());
    }
    draw(now) {
      if (this.round.reveal(now)) this.showTarget();
      const elapsed = this.round.elapsed(now);
      const waveElapsed = Math.max(0, now - this.round.launchedAt);
      const reduced = this.media.matches;
      let allLaunched = true;
      for (let index = 0; index < this.balloons.length; index++) {
        const item = this.balloons[index], cell = this.cells[index];
        if (!cell) continue;
        const target = position(cell, waveElapsed, reduced);
        let x = target.x, y = target.y;
        if (this.reflow) {
          const progress = clamp((now - this.reflow.at) / (reduced ? 1 : 180), 0, 1);
          const old = this.reflow.from[index];
          x = old.x + (x - old.x) * progress;
          y = old.y + (y - old.y) * progress;
          x = clamp(x, 0, cell.arenaWidth - cell.width);
          if (target.launched) y = clamp(y, 0, cell.arenaHeight - cell.height);
        }
        item.position = {...target, x, y};
        item.button.style.width = target.width + "px";
        item.button.style.height = target.height + "px";
        // Whole CSS pixels keep the stepped SVG edges crisp while it moves.
        item.button.style.transform = "translate3d(" + Math.round(x) + "px," + Math.round(y) + "px,0)";
        item.button.disabled = this.round.state !== "running" || !this.round.target || y < 0 || y + target.height > cell.arenaHeight;
        allLaunched = allLaunched && target.launched;
      }
      if (this.reflow && now - this.reflow.at >= (reduced ? 1 : 180)) this.reflow = null;
      this.showTime(elapsed);
      if (this.round.target && allLaunched && this.keyboardStart && !this.focusedBalloon && this.document.activeElement === this.arena) {
        this.balloons.find(item => !item.button.disabled)?.button.focus({preventScroll:true});
        this.focusedBalloon = true;
      }
    }
    tick() {
      this.frame = 0;
      if (this.round.state !== "running") return;
      if (!this.available()) { this.interrupt(); return; }
      this.draw(this.now());
      this.frame = this.window.requestAnimationFrame(this.tick);
    }
    catch(button, token) {
      if (!this.available()) { this.interrupt(); return; }
      if (button.disabled) return;
      const now = this.now(), outcome = this.round.catch(button.dataset.key, now, token);
      if (outcome === "ignored") return;
      if (outcome === "wrong") {
        if (this.mistakes) this.mistakes.textContent = String(this.round.mistakes);
        if (this.status) this.status.textContent = "Это другой шарик. Сравни с образцом и попробуй ещё.";
        button.classList.add("is-wrong");
        const timer = this.window.setTimeout(() => {
          this.flashes.delete(timer);
          button.classList.remove("is-wrong");
        }, 250);
        this.flashes.add(timer);
        return;
      }
      this.stopFrame();
      this.draw(now);
      button.classList.add("is-caught");
      const elapsed = this.round.elapsed(now);
      // Another open panel may have set a faster record during this attempt.
      // Reconcile before saving, retaining the session record if storage fails.
      this.loadRecord(true);
      const improved = elapsed > 0 && (this.record === null || elapsed < this.record);
      if (improved) {
        this.record = elapsed;
        try { this.window.localStorage.setItem("balloon-game:best:v1:" + this.channel, String(elapsed)); } catch (_) { /* The round still works without storage. */ }
        this.renderRecord();
      }
      this.setState();
      if (this.status) this.status.textContent = "Нужный шарик пойман за " + formatTime(elapsed) + ". Ошибок: " + this.round.mistakes + "." + (improved ? " Новый рекорд!" : "");
      if (this.result) {
        this.result.hidden = false;
        this.result.dataset.newRecord = String(improved);
      }
      // A keyboard user can start another round without tabbing through disabled sprites.
      if (this.keyboardStart) (this.result?.querySelector("button") || this.startButton).focus({preventScroll:true});
    }
    interrupt() {
      if (!this.round.interrupt(this.now())) return;
      this.stopFrame();
      this.showTime(this.round.stoppedElapsed);
      this.balloons.forEach(item => { item.button.disabled = true; item.button.classList.remove("is-wrong"); });
      if (this.result) this.result.hidden = true;
      if (this.status) this.status.textContent = "Раунд прерван. Начни новый, когда будешь готов — время вне игры не учитывается.";
      this.setState();
    }
  }

  return {Round, Controller, PALETTE, layout, position, formatTime, art};
});
