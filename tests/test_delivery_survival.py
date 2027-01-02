from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import delivery_pages as pages
from scripts.processing import aircraft_probability as km, airframes
from scripts.customer_pages import ALERTS


def event(msn, day, reg, model, site='toulouse', **extra):
    return dict(msn=msn, date=day, site=site, registration=reg,
                text=f'{model} {reg} ({msn})', source_url='https://example.org/article', **extra)


class Survival(unittest.TestCase):
    def setUp(self):
        self.feed = dict(coverage={'from':'2026-09-01', 'to':'2026-12-31'}, first_flights=[
            event('13085','2026-10-14','OD-XLR','A321-271NY','hamburg',test_registration='D-AVZZ'),
            event('13085','2026-10-15','OD-MEH','A330-941',test_registration='F-WWYZ')],
            deliveries=[event('2136','2026-12-11','OD-MEH','A330-941')])

    def test_scoped_correction_and_no_lookahead(self):
        day = dict(date='2026-10-15', icao='382afa', registration='F-WWYZ')
        def resolve(cutoff):
            return list(airframes.reconcile('toulouse', [day], [], self.feed, cutoff=cutoff))
        self.assertFalse(resolve('2026-12-11'))
        self.assertEqual(resolve('2026-12-12')[0][:2], ('airbus','2136'))
        self.assertEqual(self.feed['first_flights'][1]['msn'], '13085')
        self.assertEqual(airframes.reviewed_feed(self.feed)['first_flights'][0]['msn'], '13085')
        self.feed['first_flights'][1]['registration'] = 'OTHER'
        self.assertFalse(resolve(None))
        self.assertEqual(airframes.reviewed_feed(self.feed)['conflicting_msns'], ['13085'])

    def test_km_ties_conditioning_and_thin_tail(self):
        # One past delivery, two tied events among ten and three censors that day.
        curve = km.km([(1,True)] + [(6,True)]*2 + [(6,False)]*3 + [(20,False)]*5, 2)
        self.assertEqual(curve['peers'], 10)
        self.assertEqual(curve['probability_7d'], .2)
        self.assertEqual(curve['probability_14d'], .2)
        self.assertIsNone(curve['probability_30d'])
        self.assertIsNone(km.km([(31,False)]*9,0)['probability_7d'])
        self.assertAlmostEqual(km.km([(2,False)]*5+[(3,True)]*2+[(35,False)]*8,0)['probability_7d'], .2)

    def test_frozen_training_and_late_first_flight(self):
        self.feed['first_flights'] = [event(str(n),'2026-09-01',f'F-{n}','A321') for n in range(20)]
        self.feed['first_flights'].append(event('100','2026-11-02','F-AV','A321'))
        self.feed['deliveries'] = [event(str(n),'2026-09-05',f'F-{n}','A321') for n in range(5)]
        def run():
            return km.score(self.feed,date(2026,12,31),pages.SITES,lambda *a: None)
        first = run()
        self.assertEqual(first['backtest']['results'][0]['forecasts'],5)
        self.assertIsNone(first['aircraft'][0]['probability_7d'])
        self.feed['first_flights'][-1]['source_url'] = 'https://example.org/2026/11/09/x'
        self.assertEqual(run()['backtest']['results'][0]['forecasts'],4)
        self.feed['deliveries'][0]['source_url']='https://example.org/2026/11/01/x'
        self.assertEqual(run()['backtest']['results'][0]['predicted'],0)

    def test_publication_gate(self):
        report = dict(backtest=dict(results=[
            dict(days=7, aircraft=30, brier=.1, baseline=.12),
            dict(days=14, aircraft=29, brier=.1, baseline=.12),
            dict(days=30, aircraft=90, brier=.2, baseline=.12)]),
            aircraft=[dict(maker='Airbus',hex='abcd12',probability_7d=.5,probability_14d=.6,probability_30d=.8)])
        pages.publishable(report)
        self.assertEqual(report['withheld'], [14,30])
        self.assertIsNone(report['aircraft'][0]['probability_30d'])

    def test_rolling_release_repair(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / 'airframes/airbus/13085/index.html'
            old.parent.mkdir(parents=True)
            source = root / 'toulouse/data/reference/phils/deliveries.json'
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps(self.feed))
            old.write_text('<h1>Airbus MSN 13085</h1><article><h2>2026-10-15 · F-WWYZ</h2>'
                           '<p>ICAO24 · Toulouse · 382AFA</p><p>Callsigns · AIB01YZ</p>'
                           '<small>Source</small></article>')
            (root/'sitemap.xml').write_text('/airframes/airbus/13085/')
            body = pages.generate(root)['delivery-probability'][2]
            self.assertFalse(old.exists())
            self.assertIn('2136', (root/'sitemap.xml').read_text())
            self.assertIn('2136', (root/'airframes/airbus/2136/index.html').read_text())
            for segment in ALERTS:
                self.assertIn(f'href="/contact/">Ask about {segment} alerts', body)
