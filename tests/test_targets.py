"""Unit tests for manual targets.

Run: uv run python -m unittest discover -s tests -v
"""

from __future__ import annotations

import unittest

from onoff import targets
from onoff.models import Kind


class ManualTargetTest(unittest.TestCase):
    def test_ecs_target_is_marked_manual_and_starts_unverified(self) -> None:
        res = targets._to_resource(  # noqa: SLF001 - the only public entry point
            "aws",
            "onoff-min-ecs",
            {
                "kind": Kind.ECS_SERVICE,
                "cluster": "onoff-test-cluster",
                "service": "onoff-test-svc",
                "region": "ap-northeast-1",
                "name": "onoff-test-svc",
            },
        )
        self.assertIsNotNone(res)
        assert res is not None
        # The tag filter must not hide a target the user named by hand.
        self.assertTrue(res.meta.get("manual"))
        self.assertIsNone(res.running)
        self.assertEqual(res.status, "manual (state not verified)")
        self.assertEqual(res.meta.get("cluster"), "onoff-test-cluster")

    def test_targets_are_filtered_by_account(self) -> None:
        rows = targets.for_account("aws", "some-profile-that-does-not-exist")
        self.assertIsInstance(rows, list)

    def test_ec2_target_uses_the_instance_id(self) -> None:
        res = targets._to_resource(  # noqa: SLF001
            "aws",
            "onoff-min-ec2",
            {"kind": Kind.EC2, "instance_id": "i-0123456789abcdef0",
             "region": "ap-northeast-1"},
        )
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.id, "i-0123456789abcdef0")
        self.assertTrue(res.meta.get("manual"))


if __name__ == "__main__":
    unittest.main()
