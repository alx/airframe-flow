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

    def test_comparison_link_in_body_only(self):
        desc = "Searchable directory of industrial airframes, with classification and evidence."
        html = (f'<head><meta name="description" content="{desc}"></head>'
                f'<p class=page-desc>{desc}</p><h2 id=compare-two-aircraft>Compare</h2>'
                '<footer class=site-footer></footer>')
        result = layout(html)
        self.assertIn(f'content="{desc}"', result)
        self.assertEqual(result.count('href="#compare-two-aircraft"'), 1)
