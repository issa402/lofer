# Find charges and data before closing an AWS account

Run the root `inventory.py` for the member account on the Freshservice ticket. Start with the Markdown report. Use the JSON for exact amounts, resource metadata, and comparisons between runs. The report combines a historical bill with AWS's current view of selected resource types. Compare both before recording a disposition.

## Run the same check you made in Cost Explorer

1. In the AWS Billing console, open **Cost Explorer** and select the linked account from the ticket. Note the exact dates, the cost metric, and any filters. The collector uses **Unblended Cost**, groups by service and usage type, and makes a second view grouped by service and Region. For a comparable console view, use the same metric and dates and clear extra filters, including charge type filters.
2. Sign in with the AWS CLI profile approved for reading the member account. Compare the STS account ID with the ticket. If the member account has no billing visibility, use the approved billing profile for Cost Explorer. It needs `ce:GetCostAndUsage` and visibility into the linked account. In many organizations the billing profile is in the payer/management account. The collector still uses the member profile for resource discovery, and both billing requests filter on the verified member account ID. [AWS Cost Explorer access](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-access.html)
3. From the directory that contains `inventory.py`, run this example with your verified IDs, case reference, and profiles. The example covers November 1 to November 30 UTC. Use an output name you have never used for this ticket.

```bash
aws sts get-caller-identity --profile approved-spoke-profile
mkdir -p evidence
python3 inventory.py \
  --account-id 000000000002 --organization-id o-example1234 --ticket-id SR-12345 \
  --member-profile approved-spoke-profile --billing-profile approved-billing-profile \
  --cost-start 2026-11-01 --cost-end 2026-12-01 \
  --output evidence/SR-12345-inventory.json
```

- When the member session can read its own costs, omit `--billing-profile`. You can omit `--member-profile` when the approved member session is already active through the AWS CLI credential chain. STS still verifies the account. Use your team's approved temporary credentials.
- Without dates the report uses the previous 30 full UTC days. AWS treats the end date as exclusive. Recent billed usage can lag and current-period figures can be estimated. Cost Explorer may return no data when your report filter or billing view has no matching usage. Check the same account and period in the console before accepting a zero-cost period. [AWS GetCostAndUsage](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_GetCostAndUsage.html)
- On the primary billing view, AWS lists **$0.01 per Cost Explorer API request**. The collector makes two initial requests, about **$0.02 before pagination**, plus $0.01 for each additional page. Your organization's configured billing access, applicable pricing, and other AWS usage can affect the final bill. The GitHub workflow uses the member billing view by default and accepts an optional approved billing role. [AWS Cost Explorer pricing](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/)
- Add `--regions us-east-1 us-west-2` only for a scoped pilot if those Regions are enabled. This lists omitted enabled Regions as gaps and still reads the full member account bill. For a resource-only development test, add `--skip-cost-explorer`. A skipped bill leaves the combined report incomplete.
- The command creates owner-readable/writable `.json` and `.md` files next to each other. Exit **0** means the configured scope and both billing views succeeded. Exit **2** saves partial evidence, including denied reads, omitted Regions, billed Regions needing follow-up, skipped billing, or a detected OU change. Use the coverage section to find the gap. Fatal collection/setup errors return **1**. Incorrect CLI input also uses argparse's exit **2**, with the usage error in the terminal and no completed report.

## Reconcile the three sides of the review

| What you see | Where to look and what to record |
| --- | --- |
| EBS volume charges, provisioned IOPS or throughput | Find the EBS volume in the reported Region. Record its ID, type, size, attachment, encryption key, and owner. An unattached volume or a volume attached to a stopped EC2 instance can still incur storage charges. |
| EBS snapshot storage or archive charges | Review the account-owned EBS snapshots, source volumes, storage tiers, and AMIs that reference snapshots. Snapshot source-volume size in GiB is not actual billed snapshot storage. Check AWS Backup recovery points and Rubrik as separate inventories. |
| Endpoint hourly or data processing charges | Check VPC endpoint type and Region, then match the endpoint's AWS service, VPC, interfaces, and subnets. AWS gateway endpoints for S3 and DynamoDB carry no additional endpoint charge. Interface endpoints can carry hourly and per-GB charges. [AWS PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/) |
| Transit Gateway attachment hours or traffic | Compare the gateway, attachment, owners, and route table. Ask the network owner to verify hub-account gateways, attachment/route dependencies, and which account pays each charge. Spoke credentials can have a limited view of hub resources. [AWS Transit Gateway pricing](https://aws.amazon.com/transit-gateway/pricing/) |
| S3 storage, transfer, requests, or retrieval fees | Use the report's bucket names and the S3 console's **Storage Lens** or per-bucket storage metrics to confirm sizes, versions, and storage classes. Review accounts and Regions with retention obligations. The script lists general-purpose buckets without reading their objects. S3 charge rows do not identify a bucket. [AWS S3 Storage Lens](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage_lens.html) |
| Backup, logs, disk or database fees | Look at the listed backup vaults and recovery points, log groups, file systems, database snapshots, and applicable data services. Record who owns cleanup or retention and where the retained copy will be billed. |
| Other service charges, data transfer, or an unmatched row | Keep the exact service, usage type, period, amount and Region, even if no live object matches. Review with the billing/service owner. If configured and available for the line item, request a resource-level Cost and Usage Report or AWS Data Exports query. Some charges have no resource ID, and some sit on a different AWS account's bill. [AWS Data Exports](https://docs.aws.amazon.com/cur/latest/userguide/what-is-data-exports.html) |
| Denied resource reads | Leave the affected resource types and Regions open. Confirm approved visibility with the service or organization owner, or ask the team with existing authorized access for evidence. An explicit Organizations SCP deny applies even if an IAM role otherwise has permission. A successful read with zero returned rows is reported separately. |

Cost Explorer's usage-type view catches charge categories outside the resource API list. It provides no guarantee of capturing unbilled data, deleted historical resource IDs, or things charged entirely to another account. The operator still checks the network hub, managed backups, and service-specific retention. The report does not read object bodies, change any AWS resources, remove AFT state, or post to Freshservice.

## Pilot pass criteria

1. Use a non-production member with a few known resources, including an EBS volume and snapshot, a VPC endpoint, a Transit Gateway or attachment where available, and an S3 bucket. Open the same AWS Region and confirm the IDs in **Current resource inventory**.
2. Compare the bill table with Cost Explorer for a period that already contains usage. Reconcile each of the three line items originally used to flag discrepancies by recording service, usage type, date window, amount, and disposition. A charge for an already removed resource can pass reconciliation with evidence of when it was removed.
3. Confirm one incomplete case in a test account or with a Region-scoped run. Both files should be created, status should be incomplete, and the reason should be visible in Markdown.
4. Place the approved report in the Freshservice ticket or link the approved evidence store. Add a disposition and owner for unmatched charges, retained data, hub dependencies, and any unreadable Regions. [Rubrik and AWS retention runbook](rubrik-retention.md)
