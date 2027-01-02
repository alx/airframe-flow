import unittest
from scripts.airbus_checks import crosscheck


class TestCrossChecks(unittest.TestCase):
    def setUp(self):
        self.title = 'Airbus MSN 13263'
        self.url = 'https://philsairlinefleetnews.co.uk/report'
        self.rows = [
            ('2026-10-28', 'F-WZMK', '../../../mobile/aircraft/38d59b/', 'Mobile', '38D59B', 'AIB263A', self.url),
            ('2026-11-10', 'N14575', '../../../mobile/aircraft/a0b8ae/', 'Mobile', 'A0B8AE', 'UAL4214', self.url)]
        self.first = dict(date='2026-10-28', registration='N14575', msn='13263', source_url=self.url)
        self.context = ({('mobile', 'F-WZMK', '38D59B'): {('2026-11-03', 'AIB263B')}},
                        {('mobile', 'F-WZMK'): [self.first]},
                        {('mobile', '13263', 'N14575', '2026-11-10', self.url)})

    def test_provisional_requires_two_matching_reports_and_no_reuse(self):
        self.assertIn('AIB263B', crosscheck(self.title, self.rows, self.context, {}))
        self.assertNotIn('AIB263B', crosscheck(self.title, self.rows[:1], self.context, {}))
        self.context[1]['mobile', 'F-WZMK'].append(dict(date='2026-11-01', msn='14263'))
        self.assertNotIn('AIB263B', crosscheck(self.title, self.rows, self.context, {}))

    def test_exact_faa_interval_and_conflicting_serial(self):
        record = dict(valid_from='2026-11-06', valid_to='2026-11-11', certificate_date='2026-11-06',
                      known_on='2026-12-29', model='A321-271NX', msn='13263')
        registry = {('N14575', 'A0B8AE'): [record]}
        def check():
            return crosscheck(self.title, self.rows, self.context, registry)
        self.assertIn('certificate issued 2026-11-06', check())
        registry['N14575', 'A0B8AE'].append(dict(record, msn='13264'))
        self.assertIn('serial conflict', check())
        self.assertNotIn('certificate issued', check())
        registry['N14575', 'A0B8AE'] = [dict(record, valid_to='2026-11-09')]
        self.assertNotIn('certificate issued', check())
