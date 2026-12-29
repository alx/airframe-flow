import unittest
from scripts.pages_layout import layout


class LayoutTest(unittest.TestCase):
    def test_portal(self):
        html = ('<head></head><nav class=paths><a href=/mobile/briefing/>Briefing</a></nav>'
                '<section><h2 id=assembly-heading>Coverage</h2><dl>samples</dl></section>'
                '<footer class=site-footer></footer>')
        result = layout(html, True)
        self.assertIn('href="/mobile/aircraft/"', result)
        self.assertIn('<dl>samples</dl></details>', result)
        self.assertNotIn('/mobile/aircraft/', layout(html))
