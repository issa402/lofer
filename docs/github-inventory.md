# Reuse SharedServices for retirement inventory

If SharedServices already reaches member accounts through a cross-account role deployment, the inventory can use that existing route. The account ID on the Freshservice ticket tells the workflow which member role ARN to use. Existing and newly provisioned members follow the same path after the role is in place and the SharedServices principal is authorized to assume it.

```text
Freshservice ticket → verified member account ID
                       ↓
Approved execution identity in SharedServices
                       ↓
Existing member role in that particular account
                       ↓
inventory.py verifies account and organization → inventory.json → Freshservice
```

## First run with the existing SharedServices path

Run the collector from an execution environment that is already approved to use the SharedServices principal. Use an AWS CLI profile that can assume the member role in the requested account.

```bash
mkdir -p evidence
python3 reference/inventory.py \
  --ticket-id SR-12345 \
  --organization-id o-example1234 --account-id 000000000001 \
  --member-profile approved-spoke-profile \
  --output evidence/spoke-inventory.json --summary evidence/handoff.md
```

The collector uses STS to verify the spoke account ID and calls `DescribeOrganization` from that spoke to verify its organization. This works with member credentials that have `organizations:DescribeOrganization`. Without a separate Organizations profile, the report leaves the parent OU, account state, and delegated administrator fields empty. The operator verifies those items in Organizations and records them in Freshservice. If an existing approved Organizations read profile is available, pass `--organization-profile` to include those checks. [AWS DescribeOrganization](https://docs.aws.amazon.com/organizations/latest/APIReference/API_DescribeOrganization.html)

The remediation role in the StackSet example can change or delete IAM access keys. This script only issues read calls. The role's full permissions still apply to whatever can assume it. Use that existing access only in a context already approved for it, and prefer an existing scoped read role where it already has the required trust and permissions.

## Use the same path from GitHub

Configure GitHub only if there is an approved way for this repo to enter the existing SharedServices path. Being able to assume a role in the member is independent of the SharedServices role trusting a GitHub workflow. Verify the trusted principal and repository before configuring the GitHub environment.

In the private operational repository create the `inventory` environment, restrict it to the approved branch, and set these environment variables.

| Variable | Purpose |
| --- | --- |
| `INVENTORY_RUNNER_ROLE_ARN` | Existing SharedServices OIDC role approved for this repo and authorized to assume the member inventory role. |
| `MEMBER_INVENTORY_ROLE_NAME` | Approved role name deployed in the spokes. The default name is `AccountInventoryRead`. The account ID selects one particular instance of that role. |
| `AWS_ORGANIZATION_ID` | Expected organization ID. The collector checks it before scanning. |
| `ORGANIZATIONS_READ_ROLE_ARN` | Optional. Use an existing approved Organizations read role if you want the workflow to record account state, OU, and delegation automatically. |
| `INVENTORY_RUNNER_LABEL` | Optional approved Linux runner label. The runner needs Python 3 and AWS CLI v2. |
| `INVENTORY_REGION` | Optional bootstrap Region, default `us-east-1`. It does not limit the scan to one Region. |

Run **Actions → Collect AWS retirement inventory → Run workflow** with the verified account ID and ticket reference. The job uses that ID to form `arn:aws:iam::<ACCOUNT_ID>:role/<MEMBER_INVENTORY_ROLE_NAME>`. AWS decides whether the SharedServices session may assume it. If the existing SharedServices role can reach the member but this repo has no approved OIDC entry, use the existing execution environment for the pilot. [GitHub OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)

## Optional templates for missing access

If your platform team decides it needs a separate read-only member role, upload [inventory-member.yml](../iam/inventory-member.yml) **once as a StackSet**, using the same deployment model as remediation. Target approved OUs with service-managed permissions. Use one stack instance Region because IAM roles are global within an account. Auto-deployment adds the role for future accounts in the target OUs. AWS says auto-deployment ignores account-level filters, so use a fully approved OU or leave auto-deployment disabled for a single-account pilot. [AWS StackSet deployment](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/stacksets-orgs-associate-stackset-with-org.html) · [AWS StackSet auto-deployment](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/stacksets-orgs-manage-auto-deployment.html)

Use [inventory-runner.yml](../iam/inventory-runner.yml) for one SharedServices OIDC role only if that entry is missing and needs to be created. Use [inventory-organizations.yml](../iam/inventory-organizations.yml) only if you want automatic OU and delegation checks and lack an existing approved role. These templates are optional. The member StackSet controls where the role exists. The chosen SharedServices role policy still controls which member roles the workflow can assume.

## Evidence and follow-up

GitHub posts a handoff summary and retains `inventory.json` as a workflow artifact when the collector produces one. The SysOps assignee links the workflow and attaches or links the retained report in Freshservice. An incomplete scan remains visible. Control Tower enrollment and hub dependencies are separate checks by the owners. Open Control Tower in the Organizations management account and landing-zone home Region to verify enrollment. [Retirement runbook](runbook.md) · [Control Tower account view](https://docs.aws.amazon.com/controltower/latest/userguide/view-your-accounts.html)
