const test = require("node:test");
const assert = require("node:assert/strict");
const { calendarDays } = require("../site/static/js/detail.js");

test("group records by UTC day without counting neighbouring years", () => {
  const events = ["2023-12-31","2024-02-29","2024-02-29","2024-12-31","2025-01-01",""]
    .map(date => ({ date }));
  const days = calendarDays(2024, events);
  assert.equal(days.length, 366);
  assert.equal(days[0].weekday, 0);
  assert.deepEqual(days[59].events, events.slice(1,3));
  assert.deepEqual(days.flatMap(day => day.events), events.slice(1,4));
});

test("quarters fit fourteen columns and never reuse a cell", () => {
  for (let year = 2020; year <= 2048; year++) {
    const days = calendarDays(year, []);
    const cells = new Set();
    for (const day of days) {
      assert.ok(day.week >= 0 && day.week < 14);
      cells.add([Math.floor(day.month / 3),day.week,day.weekday].join("/"));
    }
    assert.equal(cells.size, days.length);
  }
  assert.equal(calendarDays(2026, []).length, 365);
});
