from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.airframe_directory import install


class DirectoryTests(unittest.TestCase):
    def test_staged_records(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'airframes'
            links = []
            for serial, day in [('100', '2026-03-10'), ('200', '2026-05-01')]:
                path = folder / 'airbus' / serial
                path.mkdir(parents=True)
                links.append(f'<li><a href=airbus/{serial}/>Airbus MSN {serial}</a> · AIB10 · F-WABC</li>')
                obs = (f'<article><h2>{day} · F-WABC</h2><p>ICAO24 · '
                       '<a href="../../../toulouse/aircraft/abc123/">Toulouse · ABC123</a></p></article>')
                extra = ('<article><h2>2026-01-01 · N100</h2><p>ICAO24 · Mobile · 123abc</p></article>'
                         if serial == '200' else '')
                (path / 'index.html').write_text(obs * 2 + extra)
            index = folder / 'index.html'
            index.write_text('<head></head><body><h1>Airframe history</h1><p>Old</p><ul>'
                             + ''.join(links) + '</ul></body>')
            install(root)
            output = index.read_text()
            self.assertLess(output.index('airbus/200/'), output.index('airbus/100/'))
            self.assertEqual(output.count('data-many="1"'), 1)
            self.assertIn('data-sites="Mobile|Toulouse"', output)
            self.assertIn('F-WABC · N100', output)
            self.assertIn('AIB10', output)
            install(root)
            self.assertEqual(output, index.read_text())

    def test_unrecognized_links_keep_original_page(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / 'airframes/index.html'
            index.parent.mkdir()
            source = '<h1>Airframe history</h1><p>Text</p><ul><li>New format</li></ul>'
            index.write_text(source)
            install(root)
            self.assertEqual(source, index.read_text())
