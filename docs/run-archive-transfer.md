# Run an approved copy into the retirement archive account

Use [`archive_transfer.py`](../archive_transfer.py) with the retention account's AWS CLI profile. It handles one S3 object or one already-shared EBS snapshot per command. It checks the source owner and destination identity, uses a destination-owned KMS key, and records the resulting S3 version ID or EBS snapshot ID in a private JSON receipt. A preview does AWS metadata reads. The copy requires `--execute` and a fresh receipt path.

## 1. Prepare the accounts

1. Use [the retention plan](native-aws-retention.md#1-make-an-owner-review-list) to choose one approved object or snapshot from the ticket. Select the exact source version or recovery date. Check [snapshot size and possible duplicate recovery points](compare-ebs-snapshots.md) before making extra copies.
2. Confirm the source account ID, the **different** destination account ID, the actual Regions, and the destination KMS key ARN. Use an approved temporary AWS CLI v2 profile for the retention account. For S3, create or reuse a private, versioned bucket with **Bucket owner enforced**. The [archive template and setup steps](native-aws-retention.md#2-prepare-the-retention-account) cover new buckets and how to read the stack outputs.
3. For S3, have the source owner allow the destination role to read the approved key or version. Cross-account SSE-KMS objects also need authorized access to the source customer-managed key. The destination role needs versioning and ownership-control reads, permission to write to the archive prefix, and the key permissions for encryption and verification. A recent CLI with `copy-object --if-none-match` is required. Use the retention owner's workflow for legal holds, historical version sets, large objects, and bulk transfers.
4. For EBS, have the source owner share the chosen, completed, standard-tier snapshot with the destination account. The source key policy must support the copy if the snapshot uses source encryption. Use the [snapshot sharing instructions](native-aws-retention.md#4-pilot-a-native-ebs-snapshot-copy) for the share itself, or the authorized AWS Backup workflow for a managed recovery point. The destination role needs `ec2:DescribeSnapshots`, `ec2:CopySnapshot`, permission to tag the snapshot on creation, and approved KMS grant and encryption permissions. Both copy modes use `kms:DescribeKey` in the destination.

From the repo root, set the approved values in Bash. Keep the local evidence path out of source control.

```bash
# Set one set of account, Region, and destination key values for the planned copy.
SOURCE_ACCOUNT=000000000002
DEST_ACCOUNT=000000000003
SOURCE_REGION=us-east-1
DEST_REGION=us-east-1
DEST_PROFILE=retention-approved
DEST_KEY_ARN="arn:aws:kms:$DEST_REGION:$DEST_ACCOUNT:key/00000000-0000-4000-8000-000000000003"

# Use a private evidence folder and confirm which AWS account the destination profile actually uses.
mkdir -p -m 700 evidence
aws sts get-caller-identity --profile "$DEST_PROFILE" --query Account --output text

# Reuse the same checked account, Region, and key arguments in preview and execution.
copy_args=(
  --source-account "$SOURCE_ACCOUNT" --destination-account "$DEST_ACCOUNT"
  --source-region "$SOURCE_REGION" --destination-region "$DEST_REGION"
  --key-arn "$DEST_KEY_ARN"
)
```

## 2. Copy one approved S3 object

Select an explicit `--source-version` for a historical point. Without that flag the tool checks the current version and pins it when S3 returns an ID. It also passes the source ETag as a precondition and uses a destination condition that rejects an existing current object at the key. Use a unique destination key for each retained version. If the source object is unversioned, coordinate a write cutoff for the approved copy. The tool checks for reported Object Lock settings, but the owner must verify retention and legal hold requirements in S3 before copying.

```bash
# Choose the source object and where it should live under the ticket prefix.
object_args=(
  --source-bucket example-retiring-data --source-key 'reports/final report.pdf'
  --destination-bucket example-retention-archive --destination-key 'SR-12345/s3/final report.pdf'
)
# Preview and confirm the source key/version, target key, byte count, destination account, and KMS key.
python3 archive_transfer.py --destination-profile "$DEST_PROFILE" \
  s3 "${copy_args[@]}" "${object_args[@]}"

# Submit after the scope is approved. The receipt path must be new.
python3 archive_transfer.py --destination-profile "$DEST_PROFILE" \
  s3 "${copy_args[@]}" "${object_args[@]}" \
  --execute --receipt evidence/SR-12345-s3-copy.json

# Read the exact destination object version and verify the size and encryption key.
python3 archive_transfer.py --destination-profile "$DEST_PROFILE" \
  verify --receipt evidence/SR-12345-s3-copy.json
```

## 3. Copy one approved EBS snapshot

Start with an already-shared snapshot. The preview looks for the transfer tag on prior copies of that source snapshot in the destination. Use one operator per snapshot and avoid running the same copy concurrently. AWS EC2 CopySnapshot has no caller-provided idempotency token. The script tags the copy, reserves its receipt before submitting, and submits each write without automatic retries.

```bash
# Pick one exact ID that you can already see from the retention account.
SNAPSHOT_ID=snap-0deadbeef00000001
# Preview the verified source and destination and check whether a tagged copy already exists.
python3 archive_transfer.py --destination-profile "$DEST_PROFILE" \
  snapshot "${copy_args[@]}" --snapshot-id "$SNAPSHOT_ID"

# Start the encrypted copy into the retention account.
python3 archive_transfer.py --destination-profile "$DEST_PROFILE" \
  snapshot "${copy_args[@]}" --snapshot-id "$SNAPSHOT_ID" \
  --execute --receipt evidence/SR-12345-ebs-copy.json

# Check the specific destination-owned snapshot. Exit 2 means the copy is still pending.
python3 archive_transfer.py --destination-profile "$DEST_PROFILE" \
  verify --receipt evidence/SR-12345-ebs-copy.json
```

## 4. Reconcile the result and prove restore

| Receipt status | What to do |
| --- | --- |
| `request_started` | The write response was not recorded. Keep the receipt. Check the exact target S3 key/versions or look for the `RetirementTransferId` tag from the receipt on destination EBS snapshots. Check the AWS request evidence and wait for visibility before authorizing a retry. |
| `submitted` | A destination ID was recorded. Run `verify` on that receipt. For a pending EBS snapshot, rerun `verify` after the copy progresses. |
| `metadata_verified` | The destination role could see the right size and encryption key. Perform a real restore using that version or snapshot. Download and validate the S3 object or create and mount a test EBS volume from the destination copy. Record results and IDs in Freshservice. |

Retain the receipt and the restore evidence in the approved evidence location. Complete the rest of the retirement checklist with the workload, network, and platform owners before closing the source account.
