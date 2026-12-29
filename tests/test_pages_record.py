import unittest
from scripts.pages_signup import aircraft_signup, embed, TOPICS_FORM


class AircraftSignupTest(unittest.TestCase):
    def test_old_and_new_bundles(self):
        main = '<main><div id="detail"></div></main>'
        form = '<section class="detail-cta"><input id="cta-email"></section>'
        for html in (form + main, main + form):
            result = aircraft_signup(html, embed(TOPICS_FORM))
            self.assertEqual(result.count('<iframe'), 1)
            self.assertTrue(result.startswith(main))
            self.assertNotIn('cta-email', result)
