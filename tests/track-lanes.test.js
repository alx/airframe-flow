const test = require("node:test");
const assert = require("node:assert/strict");
const { colors, layout } = require("../site/assets/js/track-lanes.js");

function route(id, ...pairs) {
  return {id, points: pairs.map(([x, y]) => ({x, y}))};
}

test("daily colours are distinct and independent of track order", () => {
  const ids = Array.from({length: 80}, (_, i) => String(i));
  const key = colors(ids.concat(ids));
  assert.equal(new Set(key.values()).size, ids.length);
  assert.deepEqual(key, colors(ids.reverse()));
});

test("shared corridors separate opposite directions with different fix spacing", () => {
  const [a, b] = layout([
    route("a", [0, 0], [100, 0]),
    route("b", [100, 2], [63, 2], [0, 2])
  ]);
  assert.ok(a.every(p => p.y === -2));
  assert.ok(b.every(p => p.y === 4));
});

test("lines separate on shared sections and return to their own branches", () => {
  const [a, b] = layout([
    route("a", [0, 0], [100, 0]),
    route("b", [0, 0], [50, 0], [100, 50])
  ]);
  assert.equal(b[3].y - a[3].y, 6);
  assert.equal(a.at(-1).y, 0);
  assert.equal(b.at(-1).y, 50);
});

test("crossings, repeated segments and stationary fixes stay independent", () => {
  const paths = [route("a", [0, 0], [100, 0]), route("a", [20, 0], [80, 0]),
    route("b", [50, -50], [50, 50]), route("c", [50, 0], [50, 0])];
  const [a, second, b, c] = layout(paths);
  assert.ok(a.concat(second).every(p => p.y === 0));
  assert.ok(b.every(p => p.x === 50));
  assert.deepEqual(c, [{x: 50, y: 0}]);
});

const {hasMovement, openingDay} = require("../site/assets/js/track-lanes.js");
const parked = {paths: [[[1, 43], [1.00005, 43]], [[1.02, 43], [1.02001, 43]]]};
const taxi = {paths: [[[1, 43], [1.002, 43], [1, 43]]]};
const days = Array.from({length: 10}, (_, date) => ({date}));

test("ignore jitter and reception gaps but count an out-and-back segment", () => {
  assert.equal(hasMovement(parked), false);
  assert.equal(hasMovement(taxi), true);
  assert.equal(hasMovement({paths: [[[1, 60], [1.001, 60]]]}), false);
});

test("open the newest moving day and reuse its payload", async () => {
  const calls = [];
  const active = {ground: [taxi]};
  const result = await openingDay(days, async date => {
    calls.push(date);
    return date === 9 ? {ground: [parked]} : active;
  }, () => false);
  assert.deepEqual(calls, [9, 8]);
  assert.equal(result.date, 8);
  assert.equal(result.data, active);
});

test("cap sparse archive lookups and retain the newest readable day", async () => {
  let calls = 0;
  const result = await openingDay(days, async date => {
    calls++;
    if (date === 9) throw new Error("unavailable");
    return {features: []};
  }, () => false);
  assert.equal(calls, 7);
  assert.equal(result.date, 8);
});

test("manual selection stops the initial search", async () => {
  let calls = 0;
  const result = await openingDay(days, async () => {
    calls++;
    return {ground: [parked]};
  }, () => calls > 0);
  assert.equal(calls, 1);
  assert.equal(result, null);
});
