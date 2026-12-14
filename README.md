# AWS Account Retirement

Read-only AWS inventory for a Freshservice retirement ticket. Freshservice holds the request, approvals, and evidence links. GitHub Actions runs the collector. The owning teams handle backups, shared network changes, AFT/Control Tower offboarding, the quarantine OU move, and closure.

Building the company project on your computer? Use the [copy-by-hand layout and workflow diagram](docs/project-structure.md). Start with the root-level `inventory.py` from this repo.

Reconciling Cost Explorer with live resources? Start with the [cost and data inventory guide](docs/cost-and-data-inventory.md). For EBS snapshots and S3 before closure, use the [Rubrik retention runbook](docs/rubrik-retention.md).

Have a destination AWS account for long-term retention? Use the [native AWS retention runbook](docs/native-aws-retention.md). It walks through the local `retention_plan.py`, an optional encrypted S3 bucket template, and S3 and EBS copy/restore pilots.

Use [`archive_transfer.py`](archive_transfer.py) to preview and submit an approved S3 object or EBS snapshot copy and verify the destination receipt. [Copy commands and access setup](docs/run-archive-transfer.md)

Want to understand the code? Start with the [file-by-file and function-by-function guide](docs/code-guide.md).

Preparing for a manager review? Read the [end-to-end retirement walkthrough and pilot plan](docs/retirement-walkthrough.md), then use the [Lucidchart AI prompt](docs/lucidchart-prompt.txt) for the diagram.

## 1. Set up the Freshservice ticket automation

Use a **ticket routing workflow** first. This assigns the ticket to SysOps. The assignee verifies the account ID and starts the GitHub inventory run manually.

```text
Ticket created → matches the account retirement request? → yes → assign to SysOps
                                                        → no  → leave normal routing in place

SysOps verifies the account ID → starts GitHub inventory → records the evidence in Freshservice
```

1. In Freshservice, open **Admin → Automation & Productivity → Automations → Workflow Automator**. In a multi-workspace setup, choose the workspace where your AWS retirement requests land. Create a **Ticket** workflow named `AWS account retirement intake`.
2. Add the **Event** node for **Ticket is created**. Add a **Condition** that identifies only your existing retirement request. For a catalog request, check **Type is Service Request** and **requested service item includes your AWS Account Retirement item**. If your team uses a category or custom ticket field instead, use that exact field and value. Use the actual item or field in your tenant.
3. Add an **Action** to assign the ticket to the **SysOps** group. For the pilot, also assign the agent who owns the work. Use the existing approval workflow and ticket status. This routing rule only assigns ownership.
4. Validate the rule in a Freshservice test workspace if available. Otherwise, activate the narrowly scoped rule and submit a test account retirement request using the exact item or field you matched. Verify it routes to SysOps. Submit a regular test ticket and verify it follows its normal route. If the rule doesn't run, check the event, condition values, rule order, and **Workflow Automator → Execution Logs**.

On your existing ticket form, use fields for the **12-digit AWS account ID**, account name or alias, environment, and owner. If the ticket was raised before the routing rule existed, assign it manually. There is no Freshservice API credential or webhook required for this setup. [Freshservice Workflow Automator](https://support.freshservice.com/support/solutions/articles/232139-workflow-automator-an-overview)

## 2. Use the existing SharedServices route

Start with the existing cross-account access that already reaches the member accounts. The account ID selects the member role. An Organizations metadata role is optional. The member profile itself can verify its organization ID. Have the operator verify OU and delegation in Freshservice when no separate Organizations profile is configured.

If GitHub has an approved OIDC route into SharedServices, configure the existing approved entry role and member role name. If it does not, run the collector in the approved SharedServices execution environment for the pilot. The remediation role has IAM access-key write permissions, so validate use of a scoped read role before onboarding this repo to that path. This project uses the existing member role deployment through the SharedServices StackSet. [Full setup](docs/github-inventory.md)

## 3. Configure the GitHub environment

Create the protected `inventory` environment in the operational repo. Set `AWS_ORGANIZATION_ID`, `INVENTORY_RUNNER_ROLE_ARN`, and `MEMBER_INVENTORY_ROLE_NAME` for your approved access path. Enter the approved existing member role name explicitly. Set `ORGANIZATIONS_READ_ROLE_ARN` only to also collect account state, OU, and delegation. See the [GitHub setup guide](docs/github-inventory.md#use-the-same-path-from-github) for runner and Region options. The workflow must be on the default branch for **Run workflow**.

## 4. Run the inventory and attach evidence

1. Open the Freshservice request. Confirm the exact account ID in AWS Organizations and compare it to the ticket. In GitHub open **Actions → Collect AWS retirement inventory → Run workflow**. Enter the Freshservice reference, for example `SR-12345`, and the verified 12-digit member account ID.
2. Read the run's **Freshservice inventory handoff** summary. It gives the ticket, the identity AWS returned, the result, Regions scanned, failed reads, billing status, and whether the parent OU changed when that check is enabled. **Artifacts** contains both `inventory.md` and `inventory.json` when the collector produced a report. Start with the Markdown billing table and match those rows to the live resource inventory or record an explanation.
3. In Freshservice, add an internal note linking the GitHub run. Attach the report if approved for your ticket, or link the retained copy in your team's evidence location. A GitHub artifact expires under your repository's retention settings, so keep the approved audit copy for the retention period required by the change process.
4. If the run reports **Incomplete**, retain the report and resolve the errors with the owners. An `AccessDenied` result does not establish an empty account. If no report was generated, inspect the failed Actions step for OIDC, role trust, organization mismatch, or target account mismatch.

Suggested ticket note:

```text
AWS inventory date:
Verified account ID:
GitHub run link:
Evidence link or attachment:
Result and known gaps:
Backup/data owner:
Shared network owner:
AFT and Control Tower owner:
```

## 5. Complete the retirement using the runbook

- **Data and backup owners** save required snapshots and records in an approved destination that will survive account closure. Record backup IDs, retention, and a successful restore in Freshservice. [Rubrik and AWS backup steps](docs/rubrik-retention.md)
- **Hub and workload owners** verify dependencies and remove approved account-specific routes, shares, or attachments through the repository or process that owns them.
- **Platform owners** verify AFT and Control Tower status. Check Control Tower in the Organizations management account and the landing zone's home Region. Follow the approved offboarding procedure.
- **Authorized Organizations operator** moves the account to the approved quarantine OU in the change window, records the result, and handles eventual closure as a separately recorded action.

The workflow performs the inventory reads and evidence upload to GitHub. It does not modify AWS resources or post to Freshservice. If you later integrate the two products, trigger inventory from an explicit **Ready for Inventory** ticket state after target verification. Keep the OU move behind a separate approved change. [Owner handoffs and retirement runbook](docs/runbook.md) · [Architecture](docs/architecture.md)

## Run the same collector locally

Use Python 3.11+, AWS CLI v2, and existing authenticated read profiles. Replace the example IDs and profiles with verified values.

```bash
mkdir -p evidence
python3 inventory.py \
  --ticket-id SR-12345 \
  --organization-id o-example1234 --account-id 000000000001 \
  --member-profile spoke-read \
  --output evidence/spoke-inventory.json --summary evidence/handoff.md

python3 -m unittest discover -s tests -v
```

The command creates `evidence/spoke-inventory.md` next to the JSON. It scans enabled Regions and shows the previous 30 full UTC days of Cost Explorer charges. Pass `--billing-profile approved-billing-profile` when the member session lacks billing access. Exit code 0 means the configured checks and billing reads succeeded. Exit code 2 with reports means evidence remains incomplete. Exit code 1 means collection failed. [Match an exact Cost Explorer date range and troubleshoot gaps](docs/cost-and-data-inventory.md)

## Files to start with

The [code guide](docs/code-guide.md) explains every Python function, each GitHub Actions step, and what each test proves.

- [`inventory.py`](inventory.py) is the working inventory command.
- [`starter/inventory.py`](starter/inventory.py) is the exercise. Follow the [learning guide](docs/learn.md) alongside it.
- See fictional examples in [Markdown](examples/inventory.md) and [JSON](examples/inventory.json). [Tests](tests/test_inventory.py) use mocked AWS responses.
- [Lucidchart prompt](docs/lucidchart-prompt.txt) shows both routine operations and setup.
