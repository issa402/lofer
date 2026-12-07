# Freshservice to AWS inventory

Use one GitHub repo for the SysOps workflow, Python scripts, and setup references. **SharedServices is an AWS account that hosts the entry role.** The GitHub repo can be an existing approved SysOps repo. The AFT, deploy-infra, and deploy-platform workflows keep their own IAM and deployment responsibilities.

## Which role goes where

| AWS location | CloudFormation template | Role and scope |
| --- | --- | --- |
| SharedServices | [inventory-runner.yml](../iam/inventory-runner.yml) | `AccountRetirementInventoryRunner` trusts GitHub OIDC for the exact repo and `inventory` environment. Its policy can assume the configured Organizations role and explicitly listed spoke role ARNs. |
| Organizations management account or authorized delegated administrator | [inventory-organizations.yml](../iam/inventory-organizations.yml) | `AccountRetirementOrganizationsRead` trusts only the SharedServices runner role. It reads organization membership, parent OU, and delegated administrators. |
| Each approved member account | [inventory-member.yml](../iam/inventory-member.yml) | `AccountInventoryRead` trusts only the SharedServices runner role and can make the inventory list and describe calls. Use your normal StackSet process when expanding beyond the pilot. |

The existing remediation StackSet is a model for the trust pattern. Its member role has IAM access-key write permissions, so this design uses separate inventory roles. An account ID in a ticket selects a role ARN. It gains access only if the ARN is approved in the runner role and the member role trusts it.

## Set up one pilot account

1. Select one approved non-production member account and confirm its ID and current OU using the Freshservice case and Organizations. Decide which SysOps GitHub repo owns the code. On GitHub create the `inventory` environment and restrict it to the approved branch. GitHub environment protections can support any review your team already expects for use of that AWS role.
2. In SharedServices, verify the existing GitHub.com OIDC provider at `token.actions.githubusercontent.com`. The runner template refers to that provider in SharedServices. Confirm the actual issuer before using it if your enterprise uses a different GitHub hostname or issuer. The runner role checks the audience `sts.amazonaws.com` and the exact `repo:OWNER/REPO:environment:inventory` subject. [GitHub OIDC with AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
3. Have the AWS owner deploy the runner template first. Supply the repo, the intended Organizations read-role ARN, and the exact pilot member ARN `arn:aws:iam::<PILOT_ACCOUNT_ID>:role/AccountInventoryRead`. Those policy ARNs can be specified before the destination roles exist. Then use the runner ARN output as the trusted principal when the AWS owners deploy the Organizations and pilot member templates. These templates create named IAM roles. Review the changes and acknowledge `CAPABILITY_NAMED_IAM` when deploying with CloudFormation. Confirm that a delegated account, if selected for the Organizations role, can actually run all five Organizations reads.
4. In the GitHub `inventory` environment, set `INVENTORY_RUNNER_ROLE_ARN`, `ORGANIZATIONS_READ_ROLE_ARN`, and `AWS_ORGANIZATION_ID`. The workflow defaults to `ubuntu-latest` and uses Python 3 and AWS CLI v2. Set `INVENTORY_RUNNER_LABEL` if you use an approved Linux runner with those tools. Set `INVENTORY_REGION` if your AWS CLI needs a different bootstrap Region. This setting does not select the Control Tower home Region or limit the inventory to one Region.
5. Commit [the workflow](../.github/workflows/aws-inventory.yml) with the project files to the repo root and follow your usual review process. From the Freshservice ticket, verify the target. In GitHub Actions, select **Collect AWS retirement inventory → Run workflow** and enter the ticket reference and account ID.

## What happens when someone clicks Run workflow

1. GitHub validates the fields and gets temporary AWS credentials for the SharedServices role using GitHub OIDC. No stored AWS access key is required.
2. The workflow creates two temporary AWS CLI profiles using those credentials. `org-read` assumes the fixed Organizations role. `spoke-read` uses the verified numeric account ID to build the spoke role ARN. AWS enforces the SharedServices allowlist and each destination trust policy. [AWS CLI role profiles](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-role.html)
3. The Python collector checks the organization ID, member record, and parent OU with the Organizations role. It checks STS identity with the spoke role before scanning enabled Regions and applicable global services.
4. The job writes the Freshservice handoff summary and uploads `inventory.json` with the Freshservice reference and the observed account ID. If some service reads failed or the OU changed during inventory, the job keeps the report and returns an incomplete result. If profile setup, role assumption, or identity verification fails early, use the failed job log to diagnose the setup. A blocked read is not evidence that a service is empty.
5. The SysOps ticket assignee downloads the artifact as needed and attaches it to Freshservice or copies it to the approved evidence location and links it. Record the GitHub run in the ticket. Keep AWS inventory within the appropriate repository or evidence permissions and retention policy. There is no automatic Freshservice postback in the current workflow. Backups and shared-network cleanup have [separate owners](runbook.md#who-does-what-and-where-the-evidence-goes).

## Console-created accounts and Control Tower

This example assumes Terraform-created accounts use AFT. The workflow uses the same IAM path for AFT and console-created accounts. A console-created account with the inventory role and approval in the runner allowlist works the same way. If it lacks access, the platform owner can deploy the role using the existing StackSet approach. An approved operator with AWS IAM Identity Center read profiles can run the collector locally for the pilot and attach the evidence to the ticket.

**Control Tower is checked by the retirement operator.** In the AWS Organizations management account, open **AWS Control Tower** in your landing zone’s **home Region**, then open **Organization**, find the account by ID, and record its enrollment and OU. Check **Landing zone settings** for auto-enrollment behavior when planning quarantine. The GitHub collector reads the Organizations parent OU, which is a different check from Control Tower enrollment. Handle applicable Control Tower and AFT/Terraform offboarding in the approved change. [View accounts in Control Tower](https://docs.aws.amazon.com/controltower/latest/userguide/view-your-accounts.html) · [Control Tower home Region](https://docs.aws.amazon.com/controltower/latest/userguide/region-how.html)

Copy the [Lucidchart AI prompt](lucidchart-prompt.txt) to make the diagram. Use the [retirement runbook](runbook.md) for approval, quarantine, offboarding, and closure after inventory.
