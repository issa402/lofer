# AWS Account Retirement

Read-only AWS inventory for a Freshservice retirement ticket. Freshservice holds the request, approvals, and evidence links. GitHub Actions runs the collector. The owning teams handle backups, shared network changes, AFT/Control Tower offboarding, the quarantine OU move, and closure.

Building the working repo on your computer? Start with the [project structure and workflow diagram](docs/project-structure.md). It shows which files to copy and where each piece runs.

## 1. Set up the Freshservice ticket automation

Use a **ticket routing workflow** first. This assigns the ticket to SysOps. The assignee verifies the account ID and starts the GitHub inventory run manually.

1. In Freshservice, open **Admin → Automation & Productivity → Automations → Workflow Automator**. In a multi-workspace setup, choose the workspace where your AWS retirement requests land. Create a **Ticket** workflow named `AWS account retirement intake`.
2. Add the **Event** node for **Ticket is created**. Add a **Condition** that identifies only your existing retirement request. For a catalog request, check **Type is Service Request** and **requested service item includes your AWS Account Retirement item**. If your team uses a category or custom ticket field instead, use that exact field and value. Use the actual item or field in your tenant.
3. Add an **Action** to assign the ticket to the **SysOps** group. For the pilot, also assign the agent who owns the work. Use the existing approval workflow and ticket status. This routing rule only assigns ownership.
4. Test a matching retirement request and a regular ticket in the appropriate workspace. Verify the matching ticket routes to SysOps and the regular ticket follows its normal route. If the rule doesn't run, check the event, condition values, rule order, and **Workflow Automator → Execution Logs**. Activate the rule after reviewing the pilot behavior.

On your existing ticket form, use fields for the **12-digit AWS account ID**, account name or alias, environment, and owner. If the ticket was raised before the routing rule existed, assign it manually. There is no Freshservice API credential or webhook required for this setup. [Freshservice Workflow Automator](https://support.freshservice.com/support/solutions/articles/232139-workflow-automator-an-overview)

## 2. Have the platform owner deploy the AWS read roles

Pick one approved non-production spoke for the pilot. Use one private SysOps GitHub repo for this project. The AWS roles live in their respective accounts.

1. In **SharedServices → IAM → Identity providers**, verify the GitHub.com OIDC provider at `token.actions.githubusercontent.com`. An AWS administrator can set up the provider if necessary. The runner template references it.
2. In SharedServices, deploy [`iam/inventory-runner.yml`](iam/inventory-runner.yml). Set the exact GitHub `OWNER/REPO`, the intended Organizations read-role ARN, and the exact `AccountInventoryRead` ARN for the pilot spoke. The GitHub trust is limited to that repo's `inventory` environment. The role's cross-account permissions are limited to the specified role ARNs.
3. Take the runner role ARN from the stack output. Deploy [`iam/inventory-organizations.yml`](iam/inventory-organizations.yml) in the Organizations management account or an authorized delegated-admin account, and [`iam/inventory-member.yml`](iam/inventory-member.yml) in the pilot spoke. Both take the runner role ARN. Review the named IAM roles when deploying these templates. For broader rollout use the platform team's normal StackSet process. Include only approved spoke role ARNs in the SharedServices allowlist.

In this example, Terraform-created accounts use AFT. AFT and console-created accounts use the same inventory path when the spoke role and allowlist entry are present. The existing remediation roles remain distinct from these inventory roles. [Detailed role setup](docs/github-inventory.md)

## 3. Configure the GitHub environment

In the SysOps repository, go to **Settings → Environments** and create `inventory`. Restrict the environment to your approved branch. Add these **environment variables**.

| Variable | Value |
| --- | --- |
| `AWS_ORGANIZATION_ID` | Your verified AWS Organizations ID beginning with `o-`. |
| `INVENTORY_RUNNER_ROLE_ARN` | The role ARN output from the SharedServices runner stack. |
| `ORGANIZATIONS_READ_ROLE_ARN` | The role ARN output from the Organizations read stack. |
| `INVENTORY_REGION` | Optional AWS CLI bootstrap Region. Defaults to `us-east-1`. |
| `INVENTORY_RUNNER_LABEL` | Optional approved Linux runner label. Defaults to `ubuntu-latest`. It needs Python 3 and AWS CLI v2. |

Place [the workflow](.github/workflows/aws-inventory.yml) at the repo root under `.github/workflows/`, with `reference/inventory.py` in the expected path. Once the workflow is on the default branch, GitHub shows the **Run workflow** button. GitHub exchanges its OIDC token for temporary AWS credentials at runtime. The variables above contain identifiers, so there's no AWS access key to paste. [GitHub OIDC for AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)

## 4. Run the inventory and attach evidence

1. Open the Freshservice request. Confirm the exact account ID in AWS Organizations and compare it to the ticket. In GitHub open **Actions → Collect AWS retirement inventory → Run workflow**. Enter the Freshservice reference, for example `SR-12345`, and the verified 12-digit member account ID.
2. Read the run's **Freshservice inventory handoff** summary. It gives the ticket, the identity AWS returned, the result, Regions scanned, failed reads, and whether the parent OU changed. The **Artifacts** section contains `inventory.json` when the collector produced a report.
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

- **Data and backup owners** save required snapshots and records in the approved AWS retention location. Record backup IDs and restore evidence in Freshservice.
- **Hub and workload owners** verify dependencies and remove approved account-specific routes, shares, or attachments through the repository or process that owns them.
- **Platform owners** verify AFT and Control Tower status. Check Control Tower in the Organizations management account and the landing zone's home Region. Follow the approved offboarding procedure.
- **Authorized Organizations operator** moves the account to the approved quarantine OU in the change window, records the result, and handles eventual closure as a separately recorded action.

The workflow performs the inventory reads and evidence upload to GitHub. It does not modify AWS resources or post to Freshservice. If you later integrate the two products, trigger inventory from an explicit **Ready for Inventory** ticket state after target verification. Keep the OU move behind a separate approved change. [Owner handoffs and retirement runbook](docs/runbook.md) · [Architecture](docs/architecture.md)

## Run the same collector locally

Use Python 3.11+, AWS CLI v2, and existing authenticated read profiles. Replace the example IDs and profiles with verified values.

```bash
mkdir -p evidence
python3 reference/inventory.py \
  --ticket-id SR-12345 \
  --organization-id o-example1234 --account-id 000000000001 \
  --organization-profile org-read --member-profile spoke-read \
  --output evidence/spoke-inventory.json --summary evidence/handoff.md

python3 -m unittest discover -s tests -v
```

Exit code 0 means the scoped reads completed and the parent was stable. Exit code 2 produces an incomplete report. Exit code 1 means the command failed. The collector scans enabled Regions and the global services listed in the code. Owners verify resources outside that scope, including hub dependencies.

## Files to start with

- [`reference/inventory.py`](reference/inventory.py) is the working inventory command.
- [`starter/inventory.py`](starter/inventory.py) is the exercise. Follow the [learning guide](docs/learn.md) alongside it.
- [`examples/inventory.json`](examples/inventory.json) is a fictional report. [Tests](tests/test_inventory.py) use mocked AWS responses.
- [Lucidchart prompt](docs/lucidchart-prompt.txt) shows both routine operations and setup.
