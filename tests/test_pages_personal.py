import json
from pathlib import Path
import tempfile
import unittest

from scripts import personal


class WatchlistTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        folder = self.root / 'mobile'
        (folder / 'pipeline').mkdir(parents=True)
        (folder / 'pipeline/index.html').write_text('<head></head><h1>Mobile</h1>')
        (folder / 'data').mkdir()
        self.path = folder / 'data/industrial.json'
        self.data = dict(airport='KBFM', as_of='2026-12-30', tier='public',
                         daily=[dict(date='2026-12-28', coverage='full', tests=4),
                                dict(date='2026-12-30', coverage='full', tests=0, active=2),
                                dict(date='2026-12-31', coverage='full', tests=99)],
                         family=[dict(name='A220', active=2, aged=1)])

    def test_calendar_gaps_and_cutoff(self):
        self.path.write_text(json.dumps(self.data))
        items = personal.catalogue(self.root)
        self.assertEqual(items['site/mobile']['trend'][-3:], [4, None, 0])
        self.assertNotIn('2026-12-31', str(items))
        self.assertIn('Delayed', items['site/mobile']['flags'])
        self.assertEqual(items['family/mobile/A220']['snapshot']['active'], 2)

    def test_no_claims_on_disrupted_days(self):
        self.data['daily'][1]['disrupted'] = True
        self.path.write_text(json.dumps(self.data))
        for item in personal.catalogue(self.root).values():
            self.assertFalse(item['available'])
            self.assertIsNone(item['snapshot']['active'])

    def test_aliases_and_latest_observation(self):
        page = self.root / 'airframes/airbus/123/index.html'
        page.parent.mkdir(parents=True)
        obs = ('<article><h2>2026-12-30 · N123</h2><p>ICAO24 · Mobile · ABCDEF</p>'
               '<p>Callsigns · ABC</p><small>Registry</small></article>')
        page.write_text(obs + obs.replace('N123', 'F-WTEST').replace('12-30', '12-28'))
        item = personal.catalogue(self.root)['airframes/airbus/123']
        self.assertEqual(item['snapshot']['reg'], 'N123')
        self.assertIn('F-WTEST', item['aliases'])
        self.assertNotIn('<', personal.packed({'title': '</script>'}))

    def test_dashboard_and_direct_follow(self):
        self.path.write_text(json.dumps(self.data))
        (self.root / 'dashboard').mkdir()
        page = self.root / 'dashboard/index.html'
        page.write_text('<head></head><!--personal-->')
        result = personal.install(self.root)
        personal.shortcuts(self.root, result)
        self.assertIn('id="catalogue"', page.read_text())
        self.assertIn('data-key="site/mobile"', (self.root / 'mobile/pipeline/index.html').read_text())
