# Reuse SharedServices for retirement inventory

Use the existing SharedServices cross-account access. The Freshservice ticket supplies the verified account ID. The existing member role in that account supplies permissions. This works the same way for AFT and console-created accounts once the member role is present and the SharedServices principal can assume it.

In the remediation StackSet pattern, the member role has two policy attachments. The AWS-managed `ReadOnlyAccess` policy supplies broad reads, while the inline policy adds IAM access-key remediation. Both apply. The collector makes read calls only. Use that role only from an environment already approved for its permissions, and use the approved read-only role for GitHub if one is available.

## First run with the existing SharedServices path

Use the profile your team already approves for assuming the member role from SharedServices. The profile name is local to your machine or execution environment. Check it before running inventory.

```bash
aws sts get-caller-identity --profile approved-spoke-profile
```

Verify the returned `Account` matches Freshservice. Then, from the folder that contains `inventory.py`, run the collector with the same profile. Replace the sample identifiers and profile name with the verified values.

```bash
mkdir -p evidence
python3 inventory.py \
  --ticket-id SR-12345 \
  --organization-id o-example1234 --account-id 000000000001 \
  --member-profile approved-spoke-profile \
  --output evidence/spoke-inventory.json --summary evidence/handoff.md
```

The collector independently checks the account ID through STS and uses `DescribeOrganization` to verify the organization. The existing spoke role needs permission for that read. The report leaves the parent OU, account state, and delegated administrator fields empty unless you supply an existing approved `--organization-profile`. Verify those fields in Organizations and record them in Freshservice if the script does not collect them. [AWS DescribeOrganization](https://docs.aws.amazon.com/organizations/latest/APIReference/API_DescribeOrganization.html)

The local run generates Markdown and JSON. Use `--billing-profile` when a separate approved session has access to the account bill. See the [cost and data guide](cost-and-data-inventory.md) for date and Region selection.

## Use the same path from GitHub

Use the GitHub workflow when the company repo has a platform-approved OIDC route into the SharedServices role. The StackSet supplies the member-side trust. Access from GitHub is a separate trust decision because anything that can assume the existing remediation role can exercise its access-key write permissions.

In the private company repository, create the `inventory` environment and restrict it to the approved branch. Set:

| Variable | Value |
| --- | --- |
| `INVENTORY_RUNNER_ROLE_ARN` | ARN of the existing SharedServices OIDC role authorized for the company repo and the approved member roles. |
| `MEMBER_INVENTORY_ROLE_NAME` | Exact name of the approved existing role in the members. Enter the name explicitly. |
| `AWS_ORGANIZATION_ID` | Expected AWS Organizations ID beginning with `o-`. |
| `ORGANIZATIONS_READ_ROLE_ARN` | Optional approved Organizations read role for automatic account state, OU, and delegation checks. |
| `BILLING_READ_ROLE_ARN` | Optional approved billing role for Cost Explorer access, including visibility into the target linked account. The SharedServices entry role needs permission to assume it, and the billing role must trust that principal. When omitted, billing uses the member role. |
| `INVENTORY_RUNNER_LABEL` | Optional approved Linux runner with AWS CLI v2 and Python 3. Defaults to `ubuntu-latest`. |
| `INVENTORY_REGION` | Optional AWS CLI bootstrap Region. Defaults to `us-east-1`. Inventory still scans enabled Regions. |

With the workflow on the default branch, run **Actions → Collect AWS retirement inventory → Run workflow**. Enter the Freshservice reference and account ID. The workflow builds `arn:aws:iam::<ACCOUNT_ID>:role/<MEMBER_INVENTORY_ROLE_NAME>`. IAM still decides whether the existing SharedServices session can assume that role. If GitHub has no approved path yet, run the local command from the approved execution environment. [GitHub OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)

## Save evidence

GitHub shows the handoff summary and uploads `inventory.md` and `inventory.json` when the collector produces evidence. For a local run, both files share the pathname you provide as `--output`, with different extensions. The SysOps assignee attaches the approved report or links the retained copy in Freshservice and records any gaps. Check Control Tower enrollment and hub dependencies separately. [Retirement runbook](runbook.md)
