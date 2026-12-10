"""Verify read-only collector behavior and evidence output without AWS credentials."""

from contextlib import redirect_stdout
from datetime import date
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from inventory import InventoryError, REGIONAL, aws, collect, main, read_costs, scan, scan_region


def cost_page(value, *, key="USE1-VpcEndpoint-Hours", token=None):
    """A synthetic Cost Explorer response with one billed row."""
    page = {"ResultsByTime": [{"Estimated": True, "Groups": [
        {"Keys": ["Amazon Virtual Private Cloud", key],
         "Metrics": {"UnblendedCost": {"Amount": value, "Unit": "USD"}}},
    ]}]}
    if token:
        page["NextPageToken"] = token
    return page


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
        report = collect("000000000001", "o-example1234", None, "spoke-read", "us-east-1", skip_cost=True)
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
        report = collect("000000000001", "o-example1234", "org-read", "spoke-read", "us-east-1", skip_cost=True)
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

    @patch("inventory.scan")
    @patch("inventory.aws")
    def test_omitted_region_with_billed_usage_is_still_a_gap(self, aws, scan):
        aws.side_effect = [
            {"Account": "000000000001", "Arn": "arn:aws:iam::000000000001:role/SpokeRead"},
            {"Organization": {"Id": "o-example1234", "MasterAccountId": "000000000002"}},
            [{"RegionName": region, "OptInStatus": "opt-in-not-required"}
             for region in ("us-east-1", "us-west-2")],
            cost_page("4.00"),
            cost_page("4.00", key="us-west-2"),
        ]
        scan.return_value = {"example": {"status": "ok", "resources": []}}
        report = collect("000000000001", "o-example1234", None, None, "us-east-1",
                         requested_regions=["us-east-1"], billing_profile="payer-read")
        self.assertFalse(report["collection_complete"])
        self.assertEqual(report["unscanned_regions"], ["us-west-2"])
        self.assertEqual(report["billing"]["regions_needing_follow_up"], ["us-west-2"])
        self.assertEqual([call.args[0] for call in aws.call_args_list], [None] * 3 + ["payer-read"] * 2)

    @patch("inventory.aws")
    def test_priority_ec2_resources_and_snapshot_ownership(self, aws):
        names = ("ebs_volumes", "ebs_snapshots", "vpc_endpoints", "transit_gateways", "tgw_attachments")
        aws.side_effect = [[{"id": name}] for name in names]
        results = scan("member", "us-east-1", {name: REGIONAL[name] for name in names})
        self.assertIn("--owner-ids", aws.call_args_list[1].args)
        self.assertIn("self", aws.call_args_list[1].args)
        self.assertEqual(aws.call_args_list[3].args[3], "describe-transit-gateways")
        for name in names:
            self.assertEqual(results[name]["resources"], [{"id": name}])

    @patch("inventory.scan")
    def test_recovery_point_reads_are_scoped_to_visible_vaults(self, scan):
        scan.side_effect = [
            {"backup_vaults": {"status": "ok", "resources": [{"id": "vault-example"}]}},
            {"backup_recovery_points/vault-example": {"status": "error", "error": "AccessDenied"}},
        ]
        checks = scan_region("member", "us-east-1")
        operation = scan.call_args.args[2]["backup_recovery_points/vault-example"]
        self.assertEqual(operation[-2:], ("--backup-vault-name", "vault-example"))
        self.assertEqual(checks["backup_recovery_points/vault-example"]["status"], "error")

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


class BillingTests(unittest.TestCase):
    @patch("inventory.aws")
    def test_cost_pages_use_the_member_filter_and_keep_the_successful_view(self, aws):
        aws.side_effect = [cost_page("0.10", token="more"), cost_page("0.20"), InventoryError("AccessDenied")]
        start, end = date(2026, 11, 1), date(2026, 12, 1)
        report = read_costs("payer-read", "000000000001", start, end, False)
        for call in aws.call_args_list:
            args = call.args
            self.assertEqual(args[:4], ("payer-read", "us-east-1", "ce", "get-cost-and-usage"))
            self.assertEqual(json.loads(args[args.index("--filter") + 1]),
                             {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": ["000000000001"]}})
            self.assertIn("Start=2026-11-01,End=2026-12-01", args)
        self.assertEqual(aws.call_args_list[1].args[-2:], ("--next-page-token", "more"))
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["views"]["usage_type"]["rows"][0]["amount"], "0.30")
        self.assertTrue(report["views"]["usage_type"]["rows"][0]["estimated"])
        self.assertEqual(report["views"]["region"]["status"], "error")

    @patch("inventory.aws")
    def test_repeated_token_is_a_billing_gap_and_does_not_loop(self, aws):
        aws.side_effect = [cost_page("1.00", token="continued")] * 2 + [cost_page("0", key="NoRegion")]
        report = read_costs(None, "000000000001", date(2026, 11, 1), date(2026, 12, 1), False)
        self.assertEqual(report["status"], "incomplete")
        self.assertIn("repeated pagination token", report["views"]["usage_type"]["error"])
        self.assertEqual(aws.call_count, 3)

    @patch("inventory.subprocess.run")
    def test_aws_cli_uses_the_credential_chain_when_no_profile_is_given(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = "[]"
        aws(None, "us-east-1", "ec2", "describe-volumes")
        self.assertFalse(any(arg.startswith("--profile") for arg in run.call_args.args[0]))


class CommandTests(unittest.TestCase):
    @patch("inventory.collect")
    def test_cli_keeps_an_incomplete_report_with_the_ticket_reference(self, mock_collect):
        mock_collect.return_value = {
            "account_id": "000000000001",
            "collected_at": "2026-12-01T12:00:00+00:00",
            "collection_complete": False,
            "parent_stable": True,
            "enabled_regions": ["us-east-1", "us-west-2"],
            "unscanned_regions": ["us-west-2"],
            "regions": {"us-east-1": {
                "ec2": {"status": "error", "error": "AccessDenied"},
                "ebs_volumes": {"status": "ok", "resources": [{"id": "vol-example", "gib": 50}]},
                "vpc_endpoints": {"status": "ok", "resources": [{"id": "vpce-example", "type": "Interface"}]},
                "transit_gateways": {"status": "ok", "resources": [{"id": "tgw-example", "owner": "000000000001"}]},
            }},
            "global_resources": {"s3": {"status": "ok", "resources": ["private-test-bucket"]}},
            "billing": {"status": "ok", "start": "2026-11-01", "end_exclusive": "2026-12-01",
                        "metric": "UnblendedCost", "views": {"usage_type": {"status": "ok", "rows": [
                            {"service": "Amazon Virtual Private Cloud", "usage_type": "VpcEndpoint-Hours",
                             "unit": "USD", "amount": "12.54", "estimated": True},
                        ]}}, "regions_needing_follow_up": ["us-west-2"]},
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
            markdown = output.with_suffix(".md")
            evidence = markdown.read_text()
            self.assertEqual(markdown.stat().st_mode & 0o777, 0o600)
            self.assertLess(evidence.index("Billed usage"), evidence.index("Current resource inventory"))
            for value in ("VpcEndpoint-Hours", "12.54", "vol-example", "vpce-example", "tgw-example",
                          "Read failed", "us-west-2", "private-test-bucket"):
                self.assertIn(value, evidence)


if __name__ == "__main__":
    unittest.main()
