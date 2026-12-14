# Retain selected data in a surviving AWS account

Start with an approved retention account. Use **S3 for objects, exported records and evidence** and **EC2 snapshots in the retention account for disks you may need to restore**. Existing AWS Backup recovery points may also have a native cross-account copy path. Run the inventory first and have each data owner choose what to keep and for how long.

Once the destination and access are ready, the [transfer tool runbook](run-archive-transfer.md) shows how to submit one approved copy and verify the receipt.

```mermaid
flowchart LR
    I["Read-only inventory JSON"] --> P["Local retention plan"]
    P --> R["Data owners select recovery dates, files, and log ranges"]
    R --> S["Object copies and approved exports in destination S3"]
    R --> D["Destination-owned EBS snapshots or AWS Backup recovery points"]
    R --> N["Network owners review endpoints, TGW attachments, and routes"]
    S --> V["Restore and verify from the retention account"]
    D --> V
    V --> F["Record copy IDs, permission path, and proof in Freshservice"]
```

## 1. Make an owner review list

The collector writes a Markdown report and a JSON file. Use the **JSON from the same run** as the planner input. The planner runs locally, groups AWS Backup EBS entries with exact matching native snapshot IDs, and carries forward failed and omitted checks.

Use the [EBS snapshot review guide](compare-ebs-snapshots.md) to get full snapshot sizes and verify suspected duplicates by comparing changed blocks.

```bash
# Use a new output name under evidence/, which the repo ignores.
python3 retention_plan.py \
  --inventory evidence/SR-12345-inventory.json \
  --destination-account 000000000003 \
  --output evidence/SR-12345-retention-plan.md
```

| Inventory shows | First decision |
| --- | --- |
| S3 buckets | Identify the owner and scope for each bucket. Check object versions, legal hold, storage class, and whether a copy already exists in the log archive. |
| EBS volumes and snapshots | Choose required recovery dates for each volume. An unattached volume can still contain data. Select a new, application-consistent point where an older snapshot cannot cover the final write cutoff. Amounts in Cost Explorer help prioritize investigation. The owner and retention policy determine which copies to keep. |
| A native EBS snapshot also appears in AWS Backup | Treat the same snapshot ID as one recovery point to review. Choose the approved native copy or AWS Backup path after checking it meets the retention requirement. Verify both when a policy requires separate copies. |
| AMIs or a stopped EC2 instance | Check whether you must boot the exact machine, retain data disks, or both. Record the AMI and device-to-snapshot mapping, and check instance-store or app-specific exports separately. |
| CloudWatch Logs, Route 53, Lambda | Check for a copy in centralized logging or the owning IaC repository. Export needed log ranges or configuration under the owner's process. Keep credential values in the approved secrets workflow. |
| VPC endpoints and Transit Gateway attachments | Record IDs and both sides of the connection. Ask the network owner to verify hub ownership, dependencies, and approved cleanup. Keep the evidence or configuration record as needed. |
| KMS keys | Record which objects or snapshots depend on which key, and test decryption from the destination. KMS key references in the plan are dependency records. |

For every item in Freshservice, record **owner, disposition, approved scope, target account and Region, retained ID, retention date, and restore result**. Record an owner and next check for any Region your inventory omitted. A billed Region can require follow-up even if the charge is small.

## 2. Prepare the retention account

Use an existing approved archive bucket when it meets the requirements. For a new bucket, the [CloudFormation template](../infra/retirement-archive.yml) sets bucket-owner-enforced ownership, versioning, Block Public Access, and default encryption with an existing destination-managed KMS key. It has no expiration rules. If the retention policy requires Object Lock or an existing compliance bucket, arrange that with the retention owner before copying. Start in S3 Standard for the pilot. After the restore test, have the owner apply any approved tiering or expiration based on retrieval time, fees and the legal retention period.

Work in Bash with AWS CLI v2 and approved temporary profiles. Replace the fictional values before running anything. The source account and retention account should return distinct account IDs. Use a key that stays enabled after retirement.

```bash
# Keep explicit profiles and IDs together so each later command targets the intended account.
SOURCE_PROFILE=retiring-read
DEST_PROFILE=retention-approved
SOURCE_ACCOUNT=000000000002
DEST_ACCOUNT=000000000003
SOURCE_REGION=us-east-1
DEST_REGION=us-east-1
# Specify a symmetric customer-managed key ID already approved for the destination archive.
DEST_KEY_ID=00000000-0000-4000-8000-000000000003

# Compare the actual callers with the ticket before creating or copying anything.
aws sts get-caller-identity --profile "$SOURCE_PROFILE" --query Account --output text
aws sts get-caller-identity --profile "$DEST_PROFILE" --query Account --output text
# Check State, KeyManager, KeyUsage, Region, and owning account in the response.
aws kms describe-key --profile "$DEST_PROFILE" --region "$DEST_REGION" --key-id "$DEST_KEY_ID"
```

If both identities and the key match, the destination operator can deploy the archive template. Skip deployment when reusing an existing compliant bucket.

```bash
# Run this only for the approved destination and archive stack name.
aws cloudformation deploy --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --stack-name retirement-archive --template-file infra/retirement-archive.yml \
  --parameter-overrides "ArchiveKeyId=$DEST_KEY_ID"
# Use ArchiveBucket and ArchiveKeyArn from the outputs for the transfer.
aws cloudformation describe-stacks --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --stack-name retirement-archive --query 'Stacks[0].Outputs'
```

For an S3-to-S3 copy, use **one principal authorized on both ends**. In the example below, the destination copy role receives a narrowly scoped source bucket grant for the approved objects/version IDs and source KMS decryption when required. Its own permissions allow destination writes and encryption with the target key. Review applicable identity, bucket, KMS, endpoint and organization policies together. Reading and restoring in the destination needs separate access. [AWS cross-account S3 access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/example-walkthroughs-managing-access-example2.html)

| Access needed | Where to scope it |
| --- | --- |
| Read the S3 source | Grant the destination copy role `s3:GetObject` for the approved source keys and `s3:GetObjectVersion` when copying explicit versions. For SSE-KMS, give it `kms:Decrypt` on the source key through the key owner and the role's permissions. |
| Write into the archive | Allow the copy role `s3:PutObject` under the approved destination prefix and `kms:GenerateDataKey` on the destination key. Check tagging permissions when preserving object tags and `kms:Decrypt` when required for the chosen copy or multipart path. |
| Verify or restore destination data | Grant the recovery role read access to the approved destination keys or versions and decryption with the destination key. The example uses the same destination profile for a metadata check, so it needs destination read access for that step. |
| Preserve EC2 snapshots | The source operator needs `ec2:DescribeSnapshots` and permission to share the selected snapshot. The destination operator needs `ec2:CopySnapshot`, snapshot visibility, and the destination key permissions for encrypted EBS copies. A recovery operator needs permission to create the test volume and use its key. |

## 3. Pilot an S3 object copy

Choose one approved, accessible general-purpose S3 object under 5 GB. Set the source Region to the bucket's actual Region. If you need older versions or Object Lock, plan that work before choosing bulk copy. A single `CopyObject` carries the selected data and applicable metadata. Verify required tags and retention separately in the destination. The example uses a recent CLI with `copy-object --if-none-match` support and fails if the target key already has a current object. Use a new ticket-specific prefix for each approved archival run.

```bash
# Replace these examples with the approved bucket names and source key.
SOURCE_BUCKET=example-retiring-data
DEST_BUCKET=example-retention-archive
SOURCE_OBJECT='reports/final report.pdf'
DEST_OBJECT="SR-12345/s3/$SOURCE_BUCKET/$SOURCE_OBJECT"
DEST_KEY_ARN="arn:aws:kms:$DEST_REGION:$DEST_ACCOUNT:key/$DEST_KEY_ID"
# Set this to a source VersionId when the approved historical version matters.
SOURCE_VERSION=''
version_args=()
if [[ -n "$SOURCE_VERSION" ]]; then
  version_args=(--version-id "$SOURCE_VERSION")
fi
# Metadata is read by the same principal that will copy the object.
aws s3api head-object --profile "$DEST_PROFILE" --region "$SOURCE_REGION" \
  --bucket "$SOURCE_BUCKET" --key "$SOURCE_OBJECT" --expected-bucket-owner "$SOURCE_ACCOUNT" \
  "${version_args[@]}"
# An ETag condition catches a change to the source object between inspection and copying.
SOURCE_ETAG=$(aws s3api head-object --profile "$DEST_PROFILE" --region "$SOURCE_REGION" \
  --bucket "$SOURCE_BUCKET" --key "$SOURCE_OBJECT" --expected-bucket-owner "$SOURCE_ACCOUNT" \
  "${version_args[@]}" --query ETag --output text)
# URL-encode the copy-source header so spaces and special characters in object keys work.
COPY_SOURCE=$(python3 -c 'import sys; from urllib.parse import quote, urlencode; b, k, v = sys.argv[1:]; print(quote(b + "/" + k) + ("?" + urlencode({"versionId": v}) if v else ""))' \
  "$SOURCE_BUCKET" "$SOURCE_OBJECT" "$SOURCE_VERSION")
# Copy the selected object into a destination-owned bucket without replacing an existing object.
aws s3api copy-object --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --bucket "$DEST_BUCKET" --key "$DEST_OBJECT" --expected-bucket-owner "$DEST_ACCOUNT" \
  --copy-source "$COPY_SOURCE" --expected-source-bucket-owner "$SOURCE_ACCOUNT" \
  --copy-source-if-match "$SOURCE_ETAG" --if-none-match '*' \
  --server-side-encryption aws:kms --ssekms-key-id "$DEST_KEY_ARN"
# Verify size, target key, encryption, and destination VersionId. Keep the result in private evidence.
aws s3api head-object --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --bucket "$DEST_BUCKET" --key "$DEST_OBJECT" --expected-bucket-owner "$DEST_ACCOUNT"
```

Read the retained object using the destination recovery role. Check size and an authoritative checksum when available, or have the data owner validate the restored contents. An ETag is useful as a copy precondition. For a multipart or encrypted object, it is not a general-purpose content checksum. For a whole bucket, have the owner choose and reconcile an S3 Inventory manifest or other approved version-aware manifest. Use an appropriate managed transfer for larger objects. For historical versions, review version-aware S3 Batch Replication for eligible objects and check the job report, retained versions, and durable KMS access. Restore archived objects to an accessible tier first when required. [S3 CopyObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CopyObject.html) · [S3 Batch Replication](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-batch-replication-batch.html)

## 4. Pilot a native EBS snapshot copy

Start with one approved source-owned, completed, standard-tier **unencrypted** snapshot whose EC2 share operation is supported. The source operator needs permission to share that snapshot with the retention account. If it is already AWS Backup managed and your policy expects to preserve that recovery path, use the Backup copy workflow. For encrypted EBS snapshots, get both owners to confirm key sharing and copy permissions. An EBS snapshot encrypted with the source's default AWS-managed EBS key cannot be shared as-is. Archived snapshots generally need restoration to the standard tier before native copying. [EBS snapshot sharing](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-modifying-snapshot-permissions.html) · [EBS snapshot copying](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-copy-snapshot.html)

```bash
# Assign the approved source operator profile and exact snapshot from the ticket.
SOURCE_SHARE_PROFILE=retiring-snapshot-operator
SOURCE_SNAPSHOT=snap-0deadbeef00000001
# Confirm the share-role account and inspect owner, encryption, tier, and state before writing.
aws sts get-caller-identity --profile "$SOURCE_SHARE_PROFILE" --query Account --output text
aws ec2 describe-snapshots --profile "$SOURCE_SHARE_PROFILE" --region "$SOURCE_REGION" \
  --owner-ids self --snapshot-ids "$SOURCE_SNAPSHOT"
# Give only the destination account permission to copy the approved source snapshot.
aws ec2 modify-snapshot-attribute --profile "$SOURCE_SHARE_PROFILE" --region "$SOURCE_REGION" \
  --snapshot-id "$SOURCE_SNAPSHOT" --attribute createVolumePermission \
  --create-volume-permission "Add=[{UserId=$DEST_ACCOUNT}]"
# Copy while the destination role is active. The new snapshot belongs to the retention account.
DEST_SNAPSHOT=$(aws ec2 copy-snapshot --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --source-region "$SOURCE_REGION" --source-snapshot-id "$SOURCE_SNAPSHOT" \
  --encrypted --kms-key-id "$DEST_KEY_ARN" --description 'Approved retirement recovery point' \
  --query SnapshotId --output text)
# Record this ID immediately. If the waiter times out, check this copy before starting another.
printf '%s\n' "$DEST_SNAPSHOT"
aws ec2 wait snapshot-completed --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --snapshot-ids "$DEST_SNAPSHOT"
# A self-owned lookup confirms destination ownership. Verify state and encryption key in the result.
aws ec2 describe-snapshots --profile "$DEST_PROFILE" --region "$DEST_REGION" \
  --owner-ids self --snapshot-ids "$DEST_SNAPSHOT"
```

Use the destination account to restore a test volume and verify it can be read. For bootable EC2 recovery, test a launch from the retained AMI or recovery procedure. For AWS Backup cross-account copy, the backup owner checks Organizations settings, vault permissions, supported resource types and encryption. Start an approved on-demand copy to the target vault, track it to completion, and restore from the destination recovery point. Check lifecycle, target key and destination vault owner. [AWS Backup cross-account copies](https://docs.aws.amazon.com/aws-backup/latest/devguide/create-cross-account-backup.html)

## 5. Verify the archive and finish the evidence

1. Confirm all approved S3 objects or versions, EBS recovery dates, and configuration exports have a destination ID and owner. For CloudWatch Logs, look in the company log archive first. If a one-time export is authorized, use a bucket in the log group's Region with the CloudWatch Logs service permissions scoped to the source. [CloudWatch Logs S3 export](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/S3ExportTasks.html)
2. Restore a sample plus any critical workload from the retention account using a destination role and destination key. For critical data, use an isolated environment and application-owner signoff.
3. Place approved reports, copy manifests, and restore proof in the private evidence location, such as a restricted `SR-12345/evidence/` prefix. Link the retained records in Freshservice. Keep live inventory, copy receipts, bucket names and resource IDs out of GitHub.
4. Have network and platform owners resolve remaining dependencies and unreadable Regions before closure. Have Finance confirm ongoing retained storage and follow up on the source bill after cleanup. Keep source data and keys available through the restore test and approval.

For a review with no live AWS access, run the planner against the fictional [sample inventory](../examples/inventory.json). For the first authorized pilot, copy one test object and one test EBS snapshot, verify both from the retention account, and show the owner the Freshservice evidence before planning bulk copies.
