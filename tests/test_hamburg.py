import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import polars as pl

from scripts import airframe_pages, hamburg_reports, pages_rss, pages_watch
from scripts.processing import siteconfig


class HamburgTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / 'data'
        (self.data / 'reference').mkdir(parents=True)
        (self.data / 'reference/identity.json').write_text('{"aircraft":[]}')
        (self.root / 'site/portal-content').mkdir(parents=True)

    def test_hamburg_shares_existing_edhi_partitions(self):
        edhi = siteconfig.load_site('hamburg')
        self.assertEqual(edhi.daily, siteconfig.ROOT / 'data/assembly/EDHI/daily')
        self.assertEqual(edhi.static_data, siteconfig.ROOT / 'data/sites/hamburg/site-static/data')
        self.assertEqual((edhi.icao, edhi.status, edhi.timezone), ('EDHI', 'published', 'Europe/Berlin'))

    def test_two_tiers_and_shared_serial(self):
        with patch.object(siteconfig, 'ROOT', self.root), patch.object(airframe_pages, 'ROOT', self.root):
            for site, reg, addr, day, msn in [
                    ('hamburg', 'D-AVAA', '3c1234', '2026-10-10', '13085'),
                    ('hamburg', 'D-AVAB', '3c1235', '2026-10-12', '13100'),
                    ('toulouse', 'F-WWAB', '380001', '2026-10-09', '13085')]:
                folder = siteconfig.load_site(site).derived / 'industrial-daily'
                folder.mkdir(parents=True, exist_ok=True)
                pl.DataFrame(dict(date=[day], registration=[reg], icao=[addr],
                                  callsign=['AIB001'])).write_parquet(folder / (day + '.parquet'))
                data = self.root / 'dist' / site / 'data'
                source = data / 'reference/phils/deliveries.json'
                source.parent.mkdir(parents=True, exist_ok=True)
                feed = json.loads(source.read_text()) if source.exists() else {'first_flights': []}
                feed['first_flights'].append(dict(site=site, date=day, test_registration=reg,
                                                  msn=msn, source_url='https://example.org/report'))
                source.write_text(json.dumps(feed))
            for tier, cutoff in [('subscriber', None), ('public', '2026-10-12')]:
                for site in ['hamburg', 'toulouse']:
                    path = self.root / 'dist' / site / 'data/aircraft.json'
                    addresses = ['3c1234', '3c1235'] if site == 'hamburg' else ['380001']
                    path.write_text(json.dumps(dict(meta=dict(tier=tier, cutoff=cutoff),
                                                    aircraft=[dict(icao=a) for a in addresses])))
                airframe_pages.build(self.root / 'dist', tier)
                out = self.data / 'sites/portal' / tier
                with sqlite3.connect(out / 'airframes.sqlite') as db:
                    rows = db.execute("SELECT site FROM history WHERE msn='13085' ORDER BY site").fetchall()
                    self.assertEqual(rows, [('hamburg',), ('toulouse',)])
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM airframe').fetchone()[0],
                                     1 if cutoff else 2)
                self.assertEqual((out / 'content/airframes/airbus/13100/index.md').exists(), not cutoff)
            buf = io.StringIO()
            with redirect_stdout(buf):
                airframe_pages.compare_registry([('airbus','13085','2026-10-09','toulouse')],
                    self.data / 'sites/portal/subscriber/airframes.sqlite')
            self.assertIn('hamburg: 0 published, 2 in refill, 2 missing', buf.getvalue())
            self.assertIn('1 refill identities absent', buf.getvalue())

    def test_reports_never_overwrite_an_airport_or_publish_hidden_days(self):
        data = self.root / 'toulouse/data'
        source = data / 'reference/phils/deliveries.json'
        source.parent.mkdir(parents=True)
        (data / 'aircraft.json').write_text('{"meta":{"tier":"public","cutoff":"2026-11-02"}}')
        source.write_text(json.dumps({'deliveries': [
            dict(site='hamburg', date='2026-11-0'+n, msn='1300'+n, airline='A & B',
                 source_url='https://philsairlinefleetnews.co.uk/report') for n in ('1','2')]}))
        cards = hamburg_reports.report_pages(self.root)['hamburg'][2]
        self.assertIn('MSN 13001', cards)
        self.assertNotIn('13002', cards)
        self.assertIn('A &amp; B', cards)
        (self.root / 'hamburg').mkdir()
        (self.root / 'hamburg/index.html').touch()
        self.assertEqual(hamburg_reports.report_pages(self.root), {})

    def test_daily_airbus_coverage(self):
        for site in [*pages_rss.AIRPORTS, 'hamburg']:
            data = self.root / site / 'data'
            data.mkdir(parents=True)
            data.joinpath('industrial.json').write_text(json.dumps(dict(
                as_of='2026-12-01', tier='subscriber',
                daily=[dict(date='2026-12-01', coverage='full', tests=2)])))
        sites = pages_rss.observations(self.root)
        _, summary, cards = pages_rss.daily_pages(sites)['daily/2026-12-01']
        self.assertIn('8 candidate test flights across 4 sites', summary)
        self.assertIn('/hamburg/pipeline/', cards)
        self.assertIn('value="hamburg"', pages_watch.watch(self.root, sites, max(sites['hamburg'])))
