"""Unit tests for scripts/processing/generate_aircraft_pages.py pure helpers.

Run with: make test   (or  python3 -m unittest discover -s tests -v)
The generator module is loaded by file path (it lives outside the package path).
"""
import importlib.util
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PROCESSING = _ROOT / "scripts" / "processing"
# generate_aircraft_pages imports sibling modules (siteconfig) by bare name,
# so the processing dir must be importable before we load it by file path.
if str(_PROCESSING) not in sys.path:
    sys.path.insert(0, str(_PROCESSING))


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, _ROOT / "scripts" / "processing" / (name + ".py")
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load processing module: {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_ga = _load("generate_aircraft_pages")
compact_events = _ga.compact_events
_num = _ga._num
esc = _ga.esc


class TestNum(unittest.TestCase):
    def test_int(self):
        self.assertEqual(_num("123", int), 123)

    def test_float(self):
        self.assertAlmostEqual(_num("1.5", float), 1.5)

    def test_whitespace_stripped(self):
        self.assertEqual(_num("  42  ", int), 42)

    def test_invalid_returns_none(self):
        self.assertIsNone(_num("abc", int))
        self.assertIsNone(_num(None, int))
        self.assertIsNone(_num("", float))


class TestCompactEvents(unittest.TestCase):
    def test_basic(self):
        rows = [{
            "date": "2026-12-08",
            "event_type": "test_flight_candidate",
            "callsign": "AIB819",
            "points": "1500",
            "min_dist_km": "0.14",
        }]
        out = compact_events(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["date"], "2026-12-08")
        self.assertEqual(out[0]["type"], "test_flight_candidate")
        self.assertEqual(out[0]["callsign"], "AIB819")
        self.assertEqual(out[0]["points"], 1500)
        self.assertAlmostEqual(out[0]["min_dist_km"], 0.14)

    def test_missing_numeric_defaults(self):
        rows = [{"date": "2026-12-08", "event_type": "x",
                 "callsign": "", "points": "", "min_dist_km": ""}]
        out = compact_events(rows)
        self.assertEqual(out[0]["points"], 0)
        self.assertIsNone(out[0]["min_dist_km"])


class TestEsc(unittest.TestCase):
    def test_escapes_specials(self):
        self.assertEqual(esc("<b>&</b>"), "&lt;b&gt;&amp;&lt;/b&gt;")

    def test_plain_unchanged(self):
        self.assertEqual(esc("F-WZNZ"), "F-WZNZ")


class TestTemplateMetadata(unittest.TestCase):
    """The page template must carry absolute canonical/social metadata.

    These pages are generated, not Hugo content, so nothing else adds this.
    9k+ pages shipped with no canonical or OG tags, leaving them effectively
    unindexable; this guards against losing the metadata again.
    """

    def test_has_canonical_placeholder(self):
        self.assertIn("__CANONICAL__", _ga.SHELL)
        self.assertIn('rel="canonical"', _ga.SHELL)

    def test_has_description_and_og(self):
        self.assertIn("__DESC__", _ga.SHELL)
        for tag in ('property="og:url"', 'property="og:image"',
                    'property="og:title"', 'name="robots"'):
            self.assertIn(tag, _ga.SHELL)

    def test_site_url_is_absolute_and_trimmed(self):
        self.assertTrue(_ga.SITE_URL.startswith("http"))
        self.assertFalse(_ga.SITE_URL.endswith("/"))

    def test_placeholders_are_all_substituted(self):
        # A placeholder left unreplaced would leak '__DESC__' into the page.
        # Substitution lives in render_page (called by main), so scan the whole
        # module rather than one function: any .replace("__TOKEN__") counts.
        src = (_ROOT / "scripts" / "processing" / "generate_aircraft_pages.py").read_text()
        for token in ("__TITLE__", "__DESC__", "__CANONICAL__", "__OGIMAGE__",
                      "__AIRPORT__", "__HEX__", "__NOSCRIPT__", "__DATA__"):
            self.assertIn(f'.replace("{token}"', src,
                          f"{token} is never substituted")
        # And every placeholder that appears in SHELL must be substituted.
        import re
        for token in set(re.findall(r"__[A-Z]+__", _ga.SHELL)):
            self.assertIn(f'.replace("{token}"', src,
                          f"{token} is in SHELL but never substituted")


class TestRouteMapData(unittest.TestCase):
    """build_map turns an itinerary into airport points for the detail-page map."""

    def setUp(self):
        self.coords = {
            "LFBO": (43.6291, 1.3638, "Toulouse-Blagnac"),
            "EDHI": (53.5353, 9.8356, "Hamburg-Finkenwerder"),
            "EGNR": (53.1781, -2.9778, "Hawarden"),
        }

    def test_home_flagged_and_counts_aggregated(self):
        itin = {
            "departure_airports": {"LFBO": 10, "EDHI": 4},
            "arrival_airports": {"EDHI": 6, "EGNR": 2},
            "observed_elsewhere": ["LFBO"],
        }
        m = _ga.build_map(itin, "LFBO", self.coords["LFBO"], self.coords)
        by_code = {p["icao"]: p for p in m["points"]}
        self.assertTrue(by_code["LFBO"]["home"])
        self.assertFalse(by_code["EDHI"]["home"])
        self.assertEqual((by_code["EDHI"]["dep"], by_code["EDHI"]["arr"]), (4, 6))
        self.assertEqual((by_code["EGNR"]["dep"], by_code["EGNR"]["arr"]), (0, 2))

    def test_airport_without_coords_is_skipped(self):
        itin = {"departure_airports": {"ZZZZ": 3, "LFBO": 1}, "arrival_airports": {}}
        m = _ga.build_map(itin, "LFBO", self.coords["LFBO"], self.coords)
        codes = {p["icao"] for p in m["points"]}
        self.assertNotIn("ZZZZ", codes)
        self.assertIn("LFBO", codes)

    def test_home_added_even_without_routes(self):
        m = _ga.build_map({"departure_airports": {}, "arrival_airports": {}},
                          "LFBO", self.coords["LFBO"], self.coords)
        self.assertTrue(any(p["home"] for p in m["points"]))

    def test_no_itinerary_returns_none(self):
        self.assertIsNone(_ga.build_map(None, "LFBO", self.coords["LFBO"], self.coords))


class TestRelatedAircraft(unittest.TestCase):
    def test_excludes_self_and_caps_at_five(self):
        rec = {"icao": "aaa", "actype": "A337"}
        by_type = {"A337": [
            {"icao": "aaa", "registration": "F-AAA", "actype": "A337"},
            {"icao": "bbb", "registration": "F-BBB", "actype": "A337"},
            {"icao": "ccc", "registration": None, "actype": "A337"},
            {"icao": "ddd", "registration": "F-DDD", "actype": "A337"},
            {"icao": "eee", "registration": "F-EEE", "actype": "A337"},
            {"icao": "fff", "registration": "F-FFF", "actype": "A337"},
            {"icao": "ggg", "registration": "F-GGG", "actype": "A337"},
        ]}
        out = _ga.related_aircraft(rec, by_type)
        self.assertNotIn("aaa", [r["icao"] for r in out])
        self.assertEqual(len(out), 5)

    def test_registered_first(self):
        rec = {"icao": "aaa", "actype": "A337"}
        by_type = {"A337": [
            {"icao": "ccc", "registration": None, "actype": "A337"},
            {"icao": "bbb", "registration": "F-BBB", "actype": "A337"},
        ]}
        out = _ga.related_aircraft(rec, by_type)
        self.assertEqual(out[0]["icao"], "bbb")

    def test_no_type_returns_empty(self):
        self.assertEqual(_ga.related_aircraft({"icao": "aaa"}, {}), [])


class TestNoscriptAndTitle(unittest.TestCase):
    def test_noscript_lists_key_facts_and_pluralises(self):
        rec = {"registration": "F-GXLO", "actype": "A337"}
        itin = {"first_seen": "2026-01-03", "last_seen": "2026-12-23"}
        one = _ga.build_noscript(rec, itin, [{"date": "2026-01-03"}])
        self.assertIn("F-GXLO", one)
        self.assertIn("1 recorded event", one)
        self.assertNotIn("1 recorded events", one)
        many = _ga.build_noscript(rec, itin, [{"date": "x"}, {"date": "y"}])
        self.assertIn("2 recorded events", many)

    def test_unidentified_airframe_label(self):
        rec = {"actype": "A337"}
        out = _ga.build_noscript(rec, None, [])
        self.assertIn("Unidentified airframe", out)

    def test_render_page_title_includes_type_and_hex_in_desc(self):
        rec = {"icao": "395d6e", "registration": "F-GXLO", "actype": "A337"}
        html = _ga.render_page(rec, [], None, {}, {}, (43.6, 1.3, "Toulouse"))
        self.assertIn("<title>F-GXLO (A337)", html)
        self.assertIn("(ICAO 395d6e)", html)

    def test_render_page_unidentified_title(self):
        rec = {"icao": "896740", "registration": None, "actype": None}
        html = _ga.render_page(rec, [], None, {}, {}, (43.6, 1.3, "Toulouse"))
        self.assertIn("<title>Unidentified airframe", html)


class TestNewsletterForm(unittest.TestCase):
    """Offline structural checks for the daily-digest signup form (trk-66s).

    The form POSTs to Formspree. These verify its contract offline — so a
    template edit cannot silently drop the email field, the spam honeypot,
    the routing fields, or the unsubscribe/provenance note. No network call,
    no live submission. See docs/newsletter-test-plan.md for what can only be
    verified against a live Formspree endpoint.
    """

    def test_posts_to_formspree_over_post(self):
        self.assertIn('action="https://formspree.io/f/xjyrwwdg"', _ga.SHELL)
        self.assertIn('method="POST"', _ga.SHELL)

    def test_email_field_is_typed_and_required(self):
        # `required` must sit on the same input as name="email".
        self.assertRegex(_ga.SHELL, r'name="email"[^>]*required')
        self.assertIn('type="email"', _ga.SHELL)

    def test_honeypot_present_and_hidden_from_users(self):
        # _gotcha must exist AND be hidden, or spam control silently breaks.
        self.assertIn('name="_gotcha"', _ga.SHELL)
        self.assertRegex(_ga.SHELL, r'name="_gotcha"[^>]*aria-hidden="true"')
        self.assertRegex(_ga.SHELL, r'name="_gotcha"[^>]*tabindex="-1"')

    def test_hidden_routing_fields_present(self):
        self.assertRegex(_ga.SHELL, r'type="hidden"[^>]*name="_subject"')
        self.assertRegex(_ga.SHELL, r'type="hidden"[^>]*name="source"')

    def test_consent_and_unsubscribe_note_present(self):
        # Consent is conveyed by the note (the current form has no checkbox);
        # it must state the unsubscribe path and the ADS-B provenance.
        self.assertIn("Unsubscribe", _ga.SHELL)
        self.assertIn("ADS-B-derived", _ga.SHELL)


if __name__ == "__main__":
    unittest.main()
