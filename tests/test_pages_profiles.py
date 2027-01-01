from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.airframe_detail import events, render

HEADER = ('<head></head><main><h1>Airbus MSN 13677</h1>'
          '<p><a href=../../>All airframes</a></p><p>Dates are observed UTC days.</p>')
ITEM = ('<article><h2>2026-12-30 · F-WWSE</h2><p>ICAO24 · '
        '<a href=../../../toulouse/aircraft/383efa/>Toulouse · 383EFA</a></p>'
        '<p>Callsigns · AIB01SE</p><small>Registry</small></article>')


class ProfileTests(unittest.TestCase):
    def test_group_only_equal_observations(self):
        other = ITEM.replace('Registry', '<a href="https://example.org/news">Source</a>')
        second = ITEM.replace('Toulouse', 'Mobile').replace('toulouse', 'mobile')
        page = render(HEADER + ITEM + other + second + '</main>', {}, '', '')
        self.assertEqual(page.count('<li>'), 2)
        self.assertIn('Registry', page)
        self.assertIn('https://example.org/news', page)
        self.assertIn('Days observed</dt><dd>1', page)
        self.assertIn('Sites</dt><dd>2', page)
        self.assertEqual(render(page, {}, '', ''), page)

    def test_require_exact_event_match(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'toulouse/data/downloads/events.csv'
            path.parent.mkdir(parents=True)
            path.write_text('date,icao,registration,callsign,event_type,actype\n'
                            '2026-12-30,383efa,F-WWSE,AIB01SE,test_flight_candidate,A21N\n')
            index = events(root)
            output = render(HEADER + ITEM, index, '', '')
            self.assertIn('Possible test flight', output)
            self.assertIn('A21N', output)
            for value in ('2026-12-30', 'F-WWSE', 'AIB01SE', 'toulouse', '383EFA'):
                changed = ITEM.replace(value, '2026-12-29' if value.startswith('2026') else '000000')
                output = render(HEADER + changed, index, '', '')
                self.assertNotIn('Possible test flight', output)
                self.assertNotIn('A21N', output)

    def test_preserve_unknown_markup(self):
        source = HEADER + ITEM + '<article>Other evidence</article>'
        self.assertEqual(render(source, {}, '', ''), source)
