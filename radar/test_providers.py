import os
import unittest
from unittest.mock import patch
from . import providers


class Providers(unittest.TestCase):
    def test_expired_plan_denied(self):
        self.assertEqual(providers.level(dict(plan=4, expiry=99), 100), 0)

    @patch.dict(os.environ, BREVO_KEY="fake", BREVO_LIST_BRIEFING="1",
                BREVO_LIST_RISK="2", BREVO_LIST_ANOMALY="3")
    @patch("httpx.put")
    @patch("httpx.post")
    def test_list_removals(self, create, update):
        providers.preferences("one@example.org", ["risk"])
        self.assertEqual(create.call_args.kwargs["json"],
                         dict(email="one@example.org", updateEnabled=True))
        self.assertEqual(update.call_args.kwargs["json"],
                         dict(listIds=[2], unlinkListIds=[1, 3]))
