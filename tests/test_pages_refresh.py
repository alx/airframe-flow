from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

from scripts import airport_layout, pages_rss


class ReportRefreshTests(unittest.TestCase):
    def test_calendar_navigation_and_missing_values(self):
        day = date(2026, 12, 30)
        previous = day - timedelta(days=7)
        data = {site: {d: dict(coverage='full', tests=0, active=2, aged=0)
                       for d in (day, previous)} for site in pages_rss.AIRPORTS}
        data['mobile'][day]['disrupted'] = True
        reports = pages_rss.daily_pages(data)
        _, summary, cards = reports[f'daily/{day}']
        self.assertIn('Incomplete coverage', summary)
        self.assertEqual(cards.count('<strong>0</strong>'), 2)
        self.assertIn('Limited coverage', cards)
        self.assertIn(f'href="/daily/{previous}/"', cards)
        self.assertNotIn('Next →', cards)
        self.assertIn('Next →', reports[f'daily/{previous}'][2])

    def test_pipeline_site_and_cutoff(self):
        page = ('<p>LFBO · Flight-test cohorts</p><h1>Industrial pipeline</h1>'
                '<section data-summary=true><h2 class=section-h>Daily aircraft observations</h2></section>')
        row = dict(date="2026-12-30", coverage='full', active=1, tests=0)
        data = dict(airport='KPAE', status='backfill', daily=[row], as_of=row['date'],
                    aircraft=[dict(icao='abcdef', registration='N123', age=2, last=row['date']),
                              dict(icao='badbad', registration='LATER', age=1, last='2026-12-31')])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'everett'
            result = airport_layout.airport_page(folder, 'pipeline', page, data)
            self.assertIn('KPAE', result)
            self.assertNotIn('LFBO', result)
            self.assertIn('Provisional', result)
            self.assertIn('N123', result)
            self.assertNotIn('LATER', result)
            self.assertNotIn('href=', result)
            row['disrupted'] = True
            self.assertNotIn('N123', airport_layout.inventory(folder, data))
