"""Exercise the offline retention plan with fictional resources and no AWS calls."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from retention_plan import build_plan, main


# Use the full fictional inventory so the test follows the same path as the runbook.
def example_inventory():
    return json.loads((ROOT / "examples/inventory.json").read_text())


class RetentionPlanTests(unittest.TestCase):
    def test_exact_snapshot_match_keeps_unmatched_points_for_review(self):
        report = example_inventory()
        region = report["regions"]["us-east-1"]
        # A shared volume or matching ID in the wrong Region cannot prove the two records match.
        snapshot = region["ebs_snapshots"]["resources"][0]["id"]
        matching = f"arn:aws:ec2:us-east-1::snapshot/{snapshot}"
        wrong_region = f"arn:aws:ec2:us-west-2::snapshot/{snapshot}"
        region["backup_recovery_points/vault-example"] = {"status": "ok", "resources": [
            {"id": matching, "type": "EBS"},
            {"id": wrong_region, "type": "EBS"},
            {"id": "backup-db-example", "type": "RDS"},
        ]}
        plan = build_plan(report, "000000000003")
        self.assertIn("Matched AWS Backup EBS entries · 1", plan)
        self.assertEqual(plan.count(matching), 1)
        self.assertIn("Other AWS Backup points (2)", plan)
        self.assertIn(wrong_region, plan)
        self.assertIn("backup-db-example", plan)
        self.assertIn("Failed read · us-east-1 / tgw_attachments", plan)
        self.assertIn("Enabled Regions omitted · us-west-2", plan)

    def test_destination_cannot_be_the_retiring_account(self):
        report = example_inventory()
        with self.assertRaisesRegex(ValueError, "different retention account"):
            build_plan(report, report["account_id"])

    def test_snapshot_review_shows_full_size_and_ami_and_sorts_newest_first(self):
        report = example_inventory()
        region = report["regions"]["us-east-1"]
        older = region["ebs_snapshots"]["resources"][0]
        older.update({"volume_gib": 100, "full_snapshot_bytes": 5 * 1024 ** 3,
                      "started": "2026-12-01T12:00:00+00:00"})
        newer = dict(older, id="snap-0deadbeef00000002", started="2026-12-02T12:00:00+00:00")
        del newer["full_snapshot_bytes"]
        region["ebs_snapshots"]["resources"].append(newer)
        region["amis"] = {"status": "ok", "resources": [
            {"id": "ami-example", "snapshots": [older["id"]]},
        ]}
        plan = build_plan(report, "000000000003")
        self.assertIn("vol-0deadbeef00000001 (2 points)", plan)
        self.assertLess(plan.index(newer["id"]), plan.index(older["id"]))
        self.assertIn("| 100 | 5.00 | standard | — | ami-example |", plan)
        self.assertIn("| 100 | — | standard | — | — |", plan)

    @patch("retention_plan.print", create=True)
    def test_cli_creates_private_markdown_without_overwriting(self, _print):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "plan.md"
            args = ["--inventory", str(ROOT / "examples/inventory.json"),
                    "--destination-account", "000000000003", "--output", str(output)]
            self.assertEqual(main(args), 0)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.assertEqual(main(args), 1)
            self.assertIn("AWS account retirement retention plan", output.read_text())


if __name__ == "__main__":
    unittest.main()
