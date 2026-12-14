"""Copy one approved S3 object or an already-shared EBS snapshot into a retention account."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode

from inventory import InventoryError, account_id, aws, identity, write_report


def destination_identity(profile, region, account):
    """Bind the credentials to the intended archive account before reading or copying data."""
    caller = identity(profile, region)
    if caller["Account"] != account or not caller["Arn"].startswith("arn:aws:"):
        raise InventoryError("The destination profile is not in the approved AWS account.")


def prepare(args):
    """Build a copy plan with resource identifiers read through the destination role."""
    if args.source_account == args.destination_account:
        raise InventoryError("The source and retention accounts must differ.")
    key_prefix = f"arn:aws:kms:{args.destination_region}:{args.destination_account}:key/"
    if not args.key_arn.startswith(key_prefix):
        raise InventoryError("Pass a KMS key ARN owned by the destination account in its copy Region.")
    destination_identity(args.destination_profile, args.destination_region, args.destination_account)
    key = aws(args.destination_profile, args.destination_region, "kms", "describe-key",
              "--key-id", args.key_arn)["KeyMetadata"]
    if (key["Arn"] != args.key_arn or key["KeyManager"] != "CUSTOMER"
            or key["KeyState"] != "Enabled" or key["KeySpec"] != "SYMMETRIC_DEFAULT"):
        raise InventoryError("Use an enabled symmetric customer-managed KMS key in the retention account.")

    # Save the approved accounts and Regions with the immutable source identity when available.
    plan = {"kind": args.kind, "source_account": args.source_account, "source_region": args.source_region,
            "destination_account": args.destination_account, "destination_region": args.destination_region,
            "key_arn": args.key_arn}
    if args.kind == "s3":
        if args.source_bucket == args.destination_bucket:
            raise InventoryError("Use separate source and destination buckets.")
        version = ["--version-id", args.source_version] if args.source_version else []
        source = aws(args.destination_profile, args.source_region, "s3api", "head-object",
                     "--bucket", args.source_bucket, "--key", args.source_key,
                     "--expected-bucket-owner", args.source_account, *version)
        if source["ContentLength"] > 5_000_000_000:
            raise InventoryError("Use the approved multipart transfer path for objects over 5 GB.")
        if source.get("ObjectLockMode") or source.get("ObjectLockLegalHoldStatus") == "ON":
            raise InventoryError("Use the approved retention-preserving path for objects with Object Lock.")
        if ((source.get("StorageClass") in {"GLACIER", "DEEP_ARCHIVE"} or source.get("ArchiveStatus"))
                and 'ongoing-request="false"' not in source.get("Restore", "")):
            raise InventoryError("Restore the source object from archive storage before copying it.")
        # Record a concrete VersionId where S3 provides one. For unversioned data, use a write cutoff.
        versioning = aws(args.destination_profile, args.destination_region, "s3api", "get-bucket-versioning",
                         "--bucket", args.destination_bucket, "--expected-bucket-owner", args.destination_account)
        if versioning.get("Status") != "Enabled":
            raise InventoryError("Enable versioning on the destination archive bucket.")
        ownership = aws(args.destination_profile, args.destination_region, "s3api", "get-bucket-ownership-controls",
                        "--bucket", args.destination_bucket, "--expected-bucket-owner", args.destination_account)
        if not any(rule["ObjectOwnership"] == "BucketOwnerEnforced"
                   for rule in ownership["OwnershipControls"]["Rules"]):
            raise InventoryError("Use a destination archive bucket with Bucket owner enforced.")
        plan.update(source_bucket=args.source_bucket, source_key=args.source_key,
                    source_version=source.get("VersionId") or args.source_version,
                    source_etag=source["ETag"], bytes=source["ContentLength"],
                    destination_bucket=args.destination_bucket, destination_key=args.destination_key)
    else:
        if not re.fullmatch(r"snap-[0-9a-f]+", args.snapshot_id):
            raise InventoryError("Enter the exact EBS snapshot ID approved for retention.")
        # Source sharing is a separate approved action. The destination role must already see the snapshot.
        snapshots = aws(args.destination_profile, args.source_region, "ec2", "describe-snapshots",
                        "--owner-ids", args.source_account, "--snapshot-ids", args.snapshot_id)["Snapshots"]
        if (len(snapshots) != 1 or snapshots[0]["SnapshotId"] != args.snapshot_id
                or snapshots[0]["OwnerId"] != args.source_account or snapshots[0]["State"] != "completed"
                or snapshots[0].get("StorageTier", "standard") != "standard"):
            raise InventoryError("The shared source snapshot must be owned by the source and completed in standard tier.")
        # The same source snapshot gets the same lookup tag for this destination account and Region.
        material = ":".join((args.source_account, args.source_region, args.snapshot_id,
                             args.destination_account, args.destination_region))
        plan.update(source_snapshot=args.snapshot_id, volume_gib=snapshots[0]["VolumeSize"],
                    transfer_id=sha256(material.encode()).hexdigest())
        seen = aws(args.destination_profile, args.destination_region, "ec2", "describe-snapshots",
                   "--owner-ids", "self", "--filters",
                   f"Name=tag:RetirementTransferId,Values={plan['transfer_id']}")["Snapshots"]
        plan["existing_snapshots"] = [snapshot["SnapshotId"] for snapshot in seen]
    return plan


def request_copy(profile, plan):
    """Issue the selected write using the already checked destination profile."""
    region = plan["destination_region"]
    if plan["kind"] == "s3":
        # CopyObject needs an encoded path and a separate query parameter for the selected version.
        copy_source = quote(f"{plan['source_bucket']}/{plan['source_key']}", safe="/")
        if plan["source_version"]:
            copy_source += "?" + urlencode({"versionId": plan["source_version"]})
        result = aws(profile, region, "s3api", "copy-object",
                     "--bucket", plan["destination_bucket"], "--key", plan["destination_key"],
                     "--expected-bucket-owner", plan["destination_account"],
                     "--copy-source", copy_source, "--expected-source-bucket-owner", plan["source_account"],
                     "--copy-source-if-match", plan["source_etag"], "--if-none-match", "*",
                     "--server-side-encryption", "aws:kms", "--ssekms-key-id", plan["key_arn"],
                     attempts=1)
        return {"destination_version": result["VersionId"]}

    # Tag at creation so an ambiguous response can be reconciled in the destination.
    tags = [{"ResourceType": "snapshot", "Tags": [
        {"Key": "RetirementTransferId", "Value": plan["transfer_id"]},
    ]}]
    result = aws(profile, region, "ec2", "copy-snapshot",
                 "--source-region", plan["source_region"], "--source-snapshot-id", plan["source_snapshot"],
                 "--encrypted", "--kms-key-id", plan["key_arn"],
                 "--tag-specifications", json.dumps(tags), attempts=1)
    return {"destination_snapshot": result["SnapshotId"]}


def verify(profile, receipt):
    """Verify destination metadata. The owner still has to restore and validate data."""
    region = receipt["destination_region"]
    destination_identity(profile, region, receipt["destination_account"])
    if receipt["kind"] == "s3":
        resource = aws(profile, region, "s3api", "head-object",
                       "--bucket", receipt["destination_bucket"], "--key", receipt["destination_key"],
                       "--version-id", receipt["destination_version"],
                       "--expected-bucket-owner", receipt["destination_account"])
        if (resource.get("VersionId") != receipt["destination_version"] or resource["ContentLength"] != receipt["bytes"]
                or resource.get("ServerSideEncryption") != "aws:kms"
                or resource.get("SSEKMSKeyId") != receipt["key_arn"]):
            raise InventoryError("The copied object did not match the expected size and encryption key.")
    else:
        resources = aws(profile, region, "ec2", "describe-snapshots", "--owner-ids", "self",
                        "--snapshot-ids", receipt["destination_snapshot"])["Snapshots"]
        if (len(resources) != 1 or resources[0]["OwnerId"] != receipt["destination_account"]
                or resources[0]["SnapshotId"] != receipt["destination_snapshot"]):
            raise InventoryError("The destination snapshot is not visible in the retention account.")
        resource = resources[0]
        if resource["State"] == "pending":
            return False
        if (resource["State"] != "completed" or resource["VolumeSize"] != receipt["volume_gib"]
                or resource.get("KmsKeyId") != receipt["key_arn"] or not resource["Encrypted"]):
            raise InventoryError("The copied snapshot did not match the expected state, disk size, or encryption key.")
    return True


def finish_receipt(path, report):
    """Replace a receipt atomically while retaining owner-only permissions."""
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary_path = Path(output.name)
        try:
            json.dump(report, output, indent=2)
            output.write("\n")
            output.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination-profile", required=True)
    modes = parser.add_subparsers(dest="kind", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    for account in ("--source-account", "--destination-account"):
        shared.add_argument(account, required=True, type=account_id)
    for option in ("--source-region", "--destination-region", "--key-arn"):
        shared.add_argument(option, required=True)
    shared.add_argument("--execute", action="store_true", help="Submit the copy after checks. Default is read-only.")
    shared.add_argument("--receipt", type=Path, help="New private JSON path required for --execute.")
    object_copy = modes.add_parser("s3", parents=[shared], help="Copy one S3 object or object version.")
    for option in ("--source-bucket", "--source-key", "--destination-bucket", "--destination-key"):
        object_copy.add_argument(option, required=True)
    object_copy.add_argument("--source-version", help="An approved source VersionId, when a particular version is required.")
    snapshot_copy = modes.add_parser("snapshot", parents=[shared], help="Copy one already-shared EBS snapshot.")
    snapshot_copy.add_argument("--snapshot-id", required=True)
    verification = modes.add_parser("verify", help="Check the exact destination version or snapshot from a receipt.")
    verification.add_argument("--receipt", required=True, type=Path)
    args = parser.parse_args(argv)

    try:
        if args.kind == "verify":
            receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
            if receipt["status"] == "request_started":
                raise InventoryError("The copy response was not saved. Reconcile the existing request before retrying.")
            if not verify(args.destination_profile, receipt):
                print("Snapshot copy still pending. Run verify again later.")
                return 2
            receipt["status"] = "metadata_verified"
            receipt["verified_at"] = datetime.now(timezone.utc).isoformat()
            finish_receipt(args.receipt, receipt)
            print("Destination metadata verified. Record a restore test before closure.")
            return 0

        if args.execute and (args.receipt is None or args.receipt.suffix.lower() != ".json"):
            parser.error("--execute requires a fresh --receipt path ending in .json.")
        plan = prepare(args)
        if not args.execute:
            # Read-only preview goes to the operator's terminal, including resource IDs.
            print(json.dumps({"status": "prepared", **plan}, indent=2))
            return 0
        if plan.get("existing_snapshots"):
            raise InventoryError(f"An existing tagged copy needs review: {', '.join(plan['existing_snapshots'])}.")
        receipt = {"status": "request_started",
                   "request_started_at": datetime.now(timezone.utc).isoformat(), **plan}
        # Reserve this receipt before submitting a write. A rerun cannot overwrite it or redo the copy.
        write_report(args.receipt, json.dumps(receipt, indent=2) + "\n")
        receipt.update(request_copy(args.destination_profile, plan), status="submitted",
                       submitted_at=datetime.now(timezone.utc).isoformat())
        finish_receipt(args.receipt, receipt)
        print(f"Copy submitted. Run verify with the receipt at {args.receipt}.")
    except (InventoryError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Archive transfer: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
