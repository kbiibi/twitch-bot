const {test} = require('node:test');
const assert = require('node:assert/strict');
const {Round, PALETTE, layout, position, formatTime} = require('../twitch_bot/static/balloon-game.js');

test('each wave contains the unique target and all six identifiable balloons', () => {
  for (const random of [() => 0, () => .5, () => .999999999, () => 1, () => NaN]) {
    const round = new Round(random);
    round.start(1000);
    assert.equal(new Set(round.order).size, PALETTE.length);
    assert.equal(round.order.filter(key => key === round.target).length, 1);
  }
});

test('elapsed catch time includes wrong clicks and a frozen single win', () => {
  const round = new Round(() => .3);
  round.start(750);
  const wrong = round.order.find(key => key !== round.target);
  assert.equal(round.catch(wrong, 2750), 'wrong');
  assert.equal(round.mistakes, 1);
  assert.equal(round.elapsed(3250), 2500);
  assert.equal(round.catch(round.target, 4750), 'won');
  assert.equal(round.elapsed(90000), 4000);
  assert.equal(round.catch(round.target, 90001), 'ignored');
  assert.equal(round.catch(wrong, 90002), 'ignored');
  assert.equal(round.mistakes, 1);
});

test('interrupt freezes time, reset clears it, and stale handlers cannot end another round', () => {
  const round = new Round(() => .5);
  round.start(500);
  const oldId = round.id;
  assert.equal(round.interrupt(1750), true);
  assert.equal(round.state, 'interrupted');
  assert.equal(round.elapsed(60000), 1250);
  assert.equal(round.catch(round.target, 70000), 'ignored');
  round.start(80000);
  assert.equal(round.catch(round.target, 81000, oldId), 'ignored');
  assert.equal(round.state, 'running');
  round.reset();
  assert.equal(round.elapsed(90000), 0);
  assert.equal(round.mistakes, 0);
  assert.equal(round.order.length, 0);
});

test('all phone, desktop and narrow-window targets stay inside their own cells after launch', () => {
  for (const [width, height] of [[220,330],[280,330],[330,360],[780,440],[1440,440],[160,240],[50,90]]) {
    const cells = layout(width, height);
    for (let elapsed = 1600; elapsed <= 120000; elapsed += 641) {
      const positions = cells.map(cell => position(cell, elapsed));
      for (const p of positions) {
        assert.ok(p.x >= 0 && p.y >= 0);
        assert.ok(p.x + p.width <= width + .0001);
        assert.ok(p.y + p.height <= height + .0001);
        assert.equal(p.reachable, true);
      }
      for (let a = 0; a < positions.length; a++) for (let b = a + 1; b < positions.length; b++) {
        const x = positions[a], y = positions[b];
        const overlap = x.x < y.x + y.width && x.x + x.width > y.x && x.y < y.y + y.height && x.y + x.height > y.y;
        assert.equal(overlap, false, `overlap on ${width}×${height} at ${elapsed}ms`);
      }
    }
  }
});

test('a narrow phone keeps full-size sprites instead of squeezing six tiny rows', () => {
  const cells = layout(220, 330);
  assert.ok(cells.every(cell => cell.width === 64 && cell.height === 88));
  assert.equal(new Set(cells.map(cell => cell.x)).size, 2);
  assert.equal(new Set(cells.map(cell => cell.y)).size, 3);
});

test('pixel balloons launch below the bottom, rise smoothly, and reduced motion remains playable', () => {
  const cells = layout(780, 440);
  for (const cell of cells) {
    const initial = position(cell, 0), middle = position(cell, 500), end = position(cell, 1600);
    assert.ok(initial.y >= 440);
    assert.equal(initial.reachable, false);
    assert.ok(middle.y < initial.y);
    assert.equal(end.reachable, true);
    assert.deepEqual(position(cell, 500, true), position(cell, 50000, true));
  }
});

test('clock formatting and invalid timestamp handling remain finite', () => {
  assert.equal(formatTime(1234.56), '1,235 с');
  assert.equal(formatTime(NaN), '0,000 с');
  const round = new Round();
  round.start(1000);
  assert.equal(round.elapsed(0), 0);
  assert.equal(round.elapsed(NaN), 0);
});


test('target delay hides the goal and excludes waiting from the reaction time', () => {
  const round = new Round(() => .5);
  round.start(100, 3000);
  assert.equal(round.target, '');
  assert.equal(round.elapsed(3000), 0);
  assert.equal(round.reveal(3099), false);
  assert.equal(round.catch(round.order[0], 3099), 'ignored');
  assert.equal(round.mistakes, 0);
  // A late frame starts time when the target is actually displayed.
  assert.equal(round.reveal(3200), true);
  assert.equal(round.elapsed(3200), 0);
  assert.equal(round.reveal(4000), false);
  assert.equal(round.catch(round.target, 3700), 'won');
  assert.equal(round.elapsed(9000), 500);
});

test('interrupted or reset countdown cannot reveal a stale goal', () => {
  const round = new Round();
  round.start(0, 4000);
  round.interrupt(1000);
  assert.equal(round.elapsed(5000), 0);
  assert.equal(round.reveal(6000), false);
  round.start(6000, 5000);
  round.reset();
  assert.equal(round.reveal(15000), false);
  assert.equal(round.target, '');
});
