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
