"""Verify read-only collector behavior and evidence output without AWS credentials."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "reference"))

from inventory import InventoryError, collect, main, scan


class InventoryTests(unittest.TestCase):
    @patch("inventory.scan")
    @patch("inventory.aws")
    def test_existing_spoke_role_can_verify_membership_without_org_profile(self, aws, scan):
        aws.side_effect = [
            {"Account": "000000000001", "Arn": "arn:aws:iam::000000000001:role/SpokeRead"},
            {"Organization": {"Id": "o-example1234", "MasterAccountId": "000000000002"}},
            [{"RegionName": "us-east-1", "OptInStatus": "opt-in-not-required"}],
        ]
        scan.return_value = {"example": {"status": "ok", "resources": []}}
        report = collect("000000000001", "o-example1234", None, "spoke-read", "us-east-1")
        self.assertTrue(report["collection_complete"])
        self.assertEqual(report["account_id"], "000000000001")
        self.assertIsNone(report["parent_id"])
        self.assertIsNone(report["parent_stable"])
        self.assertIsNone(report["delegated_administrator"])
        self.assertTrue(all(call.args[0] == "spoke-read" for call in aws.call_args_list))

    @patch("inventory.aws")
    def test_spoke_in_wrong_organization_stops_before_inventory(self, aws):
        aws.side_effect = [
            {"Account": "000000000001", "Arn": "arn:aws:iam::000000000001:role/SpokeRead"},
            {"Organization": {"Id": "o-different123", "MasterAccountId": "000000000002"}},
        ]
        with self.assertRaisesRegex(InventoryError, "different organization"):
            collect("000000000001", "o-example1234", None, "spoke-read", "us-east-1")
        self.assertEqual(aws.call_count, 2)

    @patch("inventory.scan")
    @patch("inventory.aws")
    def test_enabled_regions_and_parent_change_are_recorded(self, aws, scan):
        aws.side_effect = [
            {"Arn": "arn:aws:iam::000000000002:role/OrgRead"},
            {"Organization": {"Id": "o-example1234", "MasterAccountId": "000000000002"}},
            {"Account": {"Id": "000000000001", "Name": "example", "State": "ACTIVE"}},
            {"Parents": [{"Id": "ou-example"}]},
            {"DelegatedAdministrators": []},
            {"Account": "000000000001", "Arn": "arn:aws:iam::000000000001:role/SpokeRead"},
            [
                {"RegionName": "us-east-1", "OptInStatus": "opt-in-not-required"},
                {"RegionName": "ap-east-1", "OptInStatus": "not-opted-in"},
            ],
            {"Parents": [{"Id": "ou-moved"}]},
        ]
        scan.side_effect = [
            {"ec2": {"status": "ok", "resources": []}},
            {"s3": {"status": "error", "error": "AccessDenied"}},
        ]
        report = collect("000000000001", "o-example1234", "org-read", "spoke-read", "us-east-1")
        self.assertEqual(list(report["regions"]), ["us-east-1"])
        self.assertFalse(report["collection_complete"])
        self.assertFalse(report["parent_stable"])

    @patch("inventory.aws")
    def test_access_failure_is_distinct_from_an_empty_collection(self, aws):
        aws.side_effect = [[], InventoryError("AccessDenied")]
        results = scan("example", "us-east-1", {
            "allowed": ("ec2", "describe-volumes", "Volumes[].VolumeId"),
            "denied": ("rds", "describe-db-instances", "DBInstances[].DBInstanceIdentifier"),
        })
        self.assertEqual(results["allowed"], {"status": "ok", "resources": []})
        self.assertEqual(results["denied"], {"status": "error", "error": "AccessDenied"})

    @patch("inventory.aws")
    def test_management_account_is_rejected_before_scanning(self, aws):
        aws.side_effect = [
            {"Arn": "arn:aws:iam::000000000002:role/OrgRead"},
            {"Organization": {"Id": "o-example1234", "MasterAccountId": "000000000002"}},
        ]
        with self.assertRaisesRegex(InventoryError, "management account"):
            collect("000000000002", "o-example1234", "org-read", "spoke-read", "us-east-1")
        self.assertEqual(aws.call_count, 2)

    @patch("inventory.aws")
    def test_wrong_member_identity_stops_before_regional_inventory(self, aws):
        aws.side_effect = [
            {"Arn": "arn:aws:iam::000000000002:role/OrgRead"},
            {"Organization": {"Id": "o-example1234", "MasterAccountId": "000000000002"}},
            {"Account": {"Id": "000000000001", "Name": "example", "State": "ACTIVE"}},
            {"Parents": [{"Id": "ou-example"}]},
            {"DelegatedAdministrators": []},
            {"Account": "000000000003", "Arn": "arn:aws:iam::000000000003:role/SpokeRead"},
        ]
        with self.assertRaisesRegex(InventoryError, "member profile"):
            collect("000000000001", "o-example1234", "org-read", "spoke-read", "us-east-1")
        self.assertNotIn("describe-regions", [call.args[3] for call in aws.call_args_list])


class CommandTests(unittest.TestCase):
    @patch("inventory.collect")
    def test_cli_keeps_an_incomplete_report_with_the_ticket_reference(self, mock_collect):
        mock_collect.return_value = {
            "account_id": "000000000001",
            "collection_complete": False,
            "parent_stable": True,
            "regions": {"us-east-1": {"ec2": {"status": "error", "error": "AccessDenied"}}},
            "global_resources": {"s3": {"status": "ok", "resources": ["private-test-bucket"]}},
        }
        with TemporaryDirectory() as directory:
            output = Path(directory) / "inventory.json"
            summary = Path(directory) / "summary.md"
            summary.write_text("Earlier step\n")
            args = [
                "--ticket-id", "SR-12345", "--account-id", "000000000001",
                "--organization-id", "o-example1234", "--organization-profile", "org-read",
                "--member-profile", "spoke-read", "--output", str(output),
                "--summary", str(summary),
            ]
            with redirect_stdout(io.StringIO()):
                status = main(args)
            self.assertEqual(status, 2)
            report = json.loads(output.read_text())
            self.assertEqual(report["ticket_id"], "SR-12345")
            self.assertFalse(report["collection_complete"])
            handoff = summary.read_text()
            self.assertTrue(handoff.startswith("Earlier step\n"))
            self.assertIn("Ticket: `SR-12345`", handoff)
            self.assertIn("Failed reads: 1", handoff)
            self.assertIn("Incomplete", handoff)
            self.assertNotIn("private-test-bucket", handoff)


if __name__ == "__main__":
    unittest.main()
