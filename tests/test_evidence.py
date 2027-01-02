import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from scripts import evidence, evidence_bridge as bridge


class Evidence(unittest.TestCase):
    def setUp(self):
        self.db = bridge.connect(':memory:')
        self.addCleanup(self.db.close)
        self.key = 'anomaly/mobile/2026-12-10/N99'
        self.old = dict(value=['2026-12-10', '101', 'mobile', 'N12', ''], seen='2026-12-20T01:00:00+00:00')
        self.new = dict(value=['2026-12-10', '102', 'mobile', 'N12', ''], seen='2027-05-01T01:00:00+00:00')
        self.first = dict(delayed=True, revision_state=dict(known={self.key:self.old}, archive={}))
        self.second = dict(delayed=True, revision_state=dict(known={self.key:self.new}))
        evidence.preserve(self.first, self.second)
        self.rows = list(evidence.events(self.second['revision_state']))

    def test_retention_and_history(self):
        self.assertEqual(self.rows[:1], list(evidence.events(self.first['revision_state'])))
        self.assertEqual(self.rows[1]['supersedes'], 1)
        self.assertEqual(self.rows[0]['id'], self.rows[1]['id'])
        self.assertNotEqual(self.rows[0]['url'], self.rows[1]['url'])
        bridge.ingest(self.db, dict(schema=1, versions=self.rows))
        with self.assertRaises(ValueError):
            bridge.ingest(self.db, dict(schema=1, versions=[dict(self.rows[0], msn='103')]))

    @unittest.skipUnless(importlib.util.find_spec('reportlab'), 'PDF dependencies in Pages')
    def test_pinned_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            versions = []
            for edition in (self.first, self.second):
                (root/'newsletter.json').write_text(json.dumps(edition))
                evidence.install(root)
                version = root/evidence.path(self.key, 1)
                versions.append([(version/f).read_bytes() for f in ('record.pdf','record.json')])
            self.assertEqual(*versions)
            self.assertTrue(versions[0][0].startswith(b'%PDF'))
            self.assertTrue((root/evidence.path(self.key, 2)/'index.html').exists())

    def test_impact(self):
        bridge.ingest(self.db, dict(schema=1, versions=self.rows))
        data = dict(id=self.rows[0]['id'], revision=2, decision='D-1', owner='test',
                    decided_at='2027-01-01T00:00:00Z', outcome='reassessed')
        def post(route):
            return bridge.record(self.db, route, data)
        self.assertEqual(post('/impact')['impact'], 'unknown')
        bridge.record(self.db, '/link', dict(data, revision=1))
        with self.assertRaises(ValueError):
            post('/review')
        post('/receipt')
        self.assertEqual(post('/impact')['impact'], 'review required')
        post('/review')
        self.assertEqual(post('/impact')['impact'], 'reviewed')
        with self.assertRaises(ValueError):
            post('/review')

    @patch.dict('os.environ', EVIDENCE_WEBHOOK='https://example.org/hook', EVIDENCE_WEBHOOK_KEY='a'*32)
    @patch('scripts.evidence_bridge.build_opener')
    def test_webhook(self, build):
        opener = build.return_value
        def feed(rows):
            response = MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(dict(schema=1, versions=rows))
            return response
        sent = MagicMock()
        sent.__enter__.return_value.status = 204
        opener.open.side_effect = [feed(self.rows[:1]), feed(self.rows), OSError(),
                                   feed(self.rows), sent, feed(self.rows)]
        bridge.sync(self.db)
        with self.assertRaises(OSError):
            bridge.sync(self.db)
        bridge.sync(self.db)
        bridge.sync(self.db)
        self.assertEqual(opener.open.call_count, 6)
        request = opener.open.call_args_list[4].args[0]
        self.assertEqual(json.loads(request.data), self.rows[1])
        self.assertEqual(len(request.get_header('X-evidence-signature')), 64)
