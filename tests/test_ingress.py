"""Unit tests for the Cloud Run Start ingress declaration.

Run: uv run python -m unittest discover -s tests -v
"""

from __future__ import annotations

import unittest

from onoff import ingress
from onoff.settings import GcpSettings, Settings


class IngressDefaultsTest(unittest.TestCase):
    def test_default_is_the_load_balancer_value(self) -> None:
        # Security first: an undeclared service must not become public on Start.
        self.assertEqual(ingress.DEFAULT_INGRESS, ingress.INGRESS_LB)
        self.assertEqual(GcpSettings().default_cloudrun_ingress, ingress.INGRESS_LB)

    def test_every_choice_has_a_label_and_a_function_value(self) -> None:
        for value in ingress.CHOICES:
            self.assertIn(value, ingress.LABELS)
            self.assertIn(value, ingress.DESCRIPTIONS)
            self.assertIn(value, ingress.RUN_TO_FUNCTIONS)
        self.assertTrue(ingress.is_valid(ingress.INGRESS_ALL))
        self.assertFalse(ingress.is_valid("INGRESS_TRAFFIC_NOPE"))

    def test_decide_prefers_a_valid_declaration(self) -> None:
        self.assertEqual(
            ingress.decide(ingress.INGRESS_ALL, ingress.INGRESS_LB), ingress.INGRESS_ALL
        )
        self.assertEqual(
            ingress.decide("", ingress.INGRESS_LB), ingress.INGRESS_LB
        )
        # A hand-edited, unknown value must not be sent to the API.
        self.assertEqual(
            ingress.decide("INGRESS_TRAFFIC_NOPE", ingress.INGRESS_INTERNAL),
            ingress.INGRESS_INTERNAL,
        )
        self.assertEqual(ingress.decide("", "nope"), ingress.DEFAULT_INGRESS)

    def test_settings_roundtrip_and_fallback(self) -> None:
        settings = Settings.from_dict({"gcp": {"project": "p"}})
        self.assertEqual(settings.gcp.default_cloudrun_ingress, ingress.INGRESS_LB)
        settings.gcp.default_cloudrun_ingress = ingress.INGRESS_INTERNAL
        again = Settings.from_dict(settings.to_dict())
        self.assertEqual(again.gcp.default_cloudrun_ingress, ingress.INGRESS_INTERNAL)
        broken = Settings.from_dict({"gcp": {"default_cloudrun_ingress": "bogus"}})
        self.assertEqual(broken.gcp.default_cloudrun_ingress, ingress.INGRESS_LB)


if __name__ == "__main__":
    unittest.main()
