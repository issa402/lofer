"""Test the copy entry point, receipts, and recovery checks without AWS access."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archive_transfer import main, verify


DEST = "000000000003"
SOURCE = "000000000002"
REGION = "us-east-1"
KEY = f"arn:aws:kms:{REGION}:{DEST}:key/00000000-0000-4000-8000-000000000003"
BASE = ["--destination-profile", "destination"]
APPROVAL = ["--source-account", SOURCE, "--destination-account", DEST,
            "--source-region", REGION, "--destination-region", REGION, "--key-arn", KEY]
S3 = [*BASE, "s3", *APPROVAL, "--source-bucket", "example-data", "--source-key", "a b?.pdf",
      "--destination-bucket", "example-archive", "--destination-key", "SR-12345/a b?.pdf"]
EBS = [*BASE, "snapshot", *APPROVAL, "--snapshot-id", "snap-0deadbeef00000001"]


def aws_response(profile, region, service, operation, *arguments, **options):
    """Give scripted responses for both supported copy paths."""
    replies = {
        "describe-key": {"KeyMetadata": {"Arn": KEY, "KeyManager": "CUSTOMER",
                                         "KeyState": "Enabled", "KeySpec": "SYMMETRIC_DEFAULT"}},
        "get-bucket-versioning": {"Status": "Enabled"},
        "get-bucket-ownership-controls": {"OwnershipControls": {"Rules": [
            {"ObjectOwnership": "BucketOwnerEnforced"},
        ]}},
        "copy-object": {"VersionId": "destination-version"},
        "copy-snapshot": {"SnapshotId": "snap-0deadbeef00000002"},
    }
    if operation == "head-object":
        if "example-data" in arguments:
            return {"ContentLength": 500, "VersionId": "source+version", "ETag": '"before"'}
        return {"VersionId": "destination-version", "ContentLength": 500,
                "ServerSideEncryption": "aws:kms", "SSEKMSKeyId": KEY}
    if operation == "describe-snapshots":
        if "--filters" in arguments:
            return {"Snapshots": []}
        return {"Snapshots": [{"SnapshotId": "snap-0deadbeef00000001", "OwnerId": SOURCE,
                                "State": "completed", "StorageTier": "standard", "VolumeSize": 10}]}
    return replies[operation]


class ArchiveTransferTests(unittest.TestCase):
    def setUp(self):
        caller = patch("archive_transfer.identity",
                       return_value={"Account": DEST, "Arn": f"arn:aws:iam::{DEST}:role/archive"})
        self.caller = caller.start()
        self.addCleanup(caller.stop)
        api = patch("archive_transfer.aws", side_effect=aws_response)
        self.aws = api.start()
        self.addCleanup(api.stop)

    def run_cli(self, args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(args)

    def test_preparation_does_not_copy(self):
        self.assertEqual(self.run_cli(S3), 0)
        self.assertNotIn("copy-object", [call.args[3] for call in self.aws.call_args_list])

    def test_s3_copy_selects_version_and_does_not_overwrite(self):
        with TemporaryDirectory() as folder:
            receipt = Path(folder) / "copy.json"
            command = [*S3, "--execute", "--receipt", str(receipt)]
            self.assertEqual(self.run_cli(command), 0)
            copy = self.aws.call_args
            self.assertEqual(copy.args[:4], ("destination", REGION, "s3api", "copy-object"))
            self.assertIn("example-data/a%20b%3F.pdf?versionId=source%2Bversion", copy.args)
            self.assertEqual(copy.args[copy.args.index("--if-none-match") + 1], "*")
            self.assertEqual(copy.kwargs["attempts"], 1)
            self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.run_cli([*BASE, "verify", "--receipt", str(receipt)]), 0)
            self.assertIn("destination-version", self.aws.call_args.args)
            self.assertEqual(json.loads(receipt.read_text())["status"], "metadata_verified")
            self.assertEqual(self.run_cli(command), 1)
            self.assertEqual(sum(call.args[3] == "copy-object" for call in self.aws.call_args_list), 1)

    def test_wrong_destination_identity_stops_before_copy(self):
        self.caller.return_value = {"Account": SOURCE, "Arn": f"arn:aws:iam::{SOURCE}:role/source"}
        self.assertEqual(self.run_cli(S3), 1)
        self.aws.assert_not_called()

    def test_snapshot_ambiguous_response_keeps_receipt_and_disables_retry(self):
        def ambiguous(*args, **kwargs):
            if args[3] == "copy-snapshot":
                raise OSError("Simulated lost response")
            return aws_response(*args, **kwargs)

        self.aws.side_effect = ambiguous
        with TemporaryDirectory() as folder:
            receipt = Path(folder) / "snapshot.json"
            self.assertEqual(self.run_cli([*EBS, "--execute", "--receipt", str(receipt)]), 1)
            self.assertEqual(json.loads(receipt.read_text())["status"], "request_started")
            self.assertEqual(self.aws.call_args.kwargs, {"attempts": 1})
            self.assertIn("RetirementTransferId", self.aws.call_args.args[-1])

    def test_snapshot_pending_is_not_verified(self):
        self.aws.side_effect = None
        self.aws.return_value = {"Snapshots": [{"SnapshotId": "snap-0deadbeef00000002",
                                               "OwnerId": DEST, "State": "pending"}]}
        receipt = {"kind": "snapshot", "destination_account": DEST, "destination_region": REGION,
                   "destination_snapshot": "snap-0deadbeef00000002"}
        self.assertFalse(verify("destination", receipt))

    def test_prior_tagged_snapshot_stops_a_second_copy(self):
        def existing(*args, **kwargs):
            if "--filters" in args:
                return {"Snapshots": [{"SnapshotId": "snap-0deadbeef00000002"}]}
            return aws_response(*args, **kwargs)

        self.aws.side_effect = existing
        with TemporaryDirectory() as folder:
            receipt = Path(folder) / "snapshot.json"
            self.assertEqual(self.run_cli([*EBS, "--execute", "--receipt", str(receipt)]), 1)
            self.assertFalse(receipt.exists())
        self.assertNotIn("copy-snapshot", [call.args[3] for call in self.aws.call_args_list])


if __name__ == "__main__":
    unittest.main()
