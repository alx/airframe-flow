"""Run the static calculator with a minimal DOM in Node, without external services."""
from pathlib import Path
import shutil
import subprocess
import unittest


class Demo(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_scenarios(self):
        script = Path(__file__).resolve().parents[1] / "site/assets/js/radar-demo.js"
        subprocess.run(["node", "-e", """
const assert = require('node:assert/strict');
const fields = {};
const control = () => ({ value: 0, append() {}, querySelector: () => ({}),
  classList: {toggle() {}}, lastElementChild: {}, addEventListener(event, fn) { this[event] = fn; } });
global.document = {getElementById: k => fields[k] ??= control(),
  createElement: control, querySelectorAll: () => []};
require(process.argv[1]);
for (const [days, count, capital, rent] of [
  [0, '2 / 4', '$80m', '$58,200'], [7, '3 / 4', '$132m', '$195,800'],
  [30, '4 / 4', '$250m', '$838,900'], [45, '4 / 4', '$250m', '$838,900']]) {
  fields.slip.value = days;
  fields.slip.input();
  assert.deepEqual([fields.late.textContent, fields.capital.textContent, fields.rent.textContent],
                   [count, capital, rent]);
}
""", str(script)], check=True)
