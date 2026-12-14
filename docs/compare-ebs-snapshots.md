# Review EBS snapshot sizes and possible duplicates

Start with the **EBS snapshot review** section of the local retention plan. It lists the newest recovery point first for each reported Region and volume ID and shows matching AWS Backup entries and visible AMI references. An EBS entry and an AWS Backup entry with the **same snapshot ID in the same Region** describe one recovery point. Different IDs in the same volume group are separate points. Equal dates and sizes do not establish equal contents. For copied snapshots, the reported volume ID can be arbitrary.

## Read the size

```bash
# Use your approved profile for the retiring account and the snapshots' Region.
aws ec2 describe-snapshots --profile retiring-read --region us-east-1 \
  --owner-ids self \
  --query 'sort_by(Snapshots,&StartTime)[].{Snapshot:SnapshotId,Volume:VolumeId,Created:StartTime,VolumeGiB:VolumeSize,FullSnapshotBytes:FullSnapshotSizeInBytes,Tier:StorageTier}' \
  --output table
```

- **VolumeGiB** is the size of the source disk at the time of the snapshot.
- **FullSnapshotBytes** is the full size of that recovery point. Divide by `1073741824` for GiB. Old inventory JSON may lack this field. Refresh the inventory with the updated collector or use the CLI query above. A missing field means **unknown**.
- **Billed storage** for standard-tier EBS snapshots is incremental, and multiple points can share blocks. Summing full snapshot sizes overstates standard-tier storage. A changed-block count also cannot predict exactly how much storage or cost a deletion would free. Use Cost Explorer for the reported charges and check the storage tier. The archive tier stores full copies.

[AWS snapshot fields](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_Snapshot.html) · [Amazon EBS pricing](https://aws.amazon.com/ebs/pricing/)

## Compare two suspect recovery points

Pick the earlier and later **different** snapshot IDs from a suspected repeat run. Check both are completed and available in the standard tier. EBS direct APIs can compare points from the same volume and eligible incremental copies of the same source snapshot. Use an approved profile that can call `ebs:ListChangedBlocks` on the snapshots. AWS charges per request. API errors or unsupported pairs leave the comparison unverified.

Save the block below as a Bash script and set the example values first. It needs the AWS CLI and `jq`. AWS can return an empty page with a continuation token, so the script follows every page before reporting a result.

```bash
#!/usr/bin/env bash
# Stop if an AWS request or JSON check fails so a partial result cannot look like zero.
set -euo pipefail
profile=retiring-read
region=us-east-1
earlier=snap-0deadbeef00000001
later=snap-0deadbeef00000002
[[ "$earlier" != "$later" ]] || { echo 'Select two different snapshot IDs.' >&2; exit 1; }
total=0
token=''
declare -A seen_tokens=()

while true; do
  # Send no token on the first request, then use the API token on later pages.
  page_args=()
  if [[ -n "$token" ]]; then
    page_args=(--next-token "$token")
  fi
  page=$(aws ebs list-changed-blocks --profile "$profile" --region "$region" \
    --first-snapshot-id "$earlier" --second-snapshot-id "$later" \
    --no-paginate --no-cli-pager --output json "${page_args[@]}")
  # Count changed entries without printing any block tokens or content.
  count=$(jq -er '.ChangedBlocks | if type == "array" then length else error("Missing ChangedBlocks") end' <<<"$page")
  total=$((total + count))
  token=$(jq -er '.NextToken // ""' <<<"$page")
  [[ -n "$token" ]] || break
  [[ -z "${seen_tokens[$token]+seen}" ]] || { echo 'Repeated page token.' >&2; exit 1; }
  seen_tokens["$token"]=1
done

printf 'Changed blocks across all pages: %s\n' "$total"
```

- **Zero changed blocks across all pages** means EBS reported no block differences between those two points. Keep the required recovery dates and record the result in Freshservice before deciding which one to keep.
- **Any changed blocks** means their contents differ at the EBS block level. Ask the owner which recovery dates are needed.
- **AWS Backup or AMI references** need a separate owner check even if contents match. AWS Backup-managed recovery points must be handled through the approved backup workflow. An AMI may need the exact snapshot ID for a launch.

[AWS ListChangedBlocks](https://docs.aws.amazon.com/ebs/latest/APIReference/API_ListChangedBlocks.html) · [Deleting EBS snapshots](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-deleting-snapshot.html)
