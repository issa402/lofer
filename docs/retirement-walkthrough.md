# AWS account retirement walkthrough and manager briefing

## What to say in the meeting

> Today we receive the account retirement request and approvals in Freshservice, then collect AWS evidence by hand. The first improvement is a repeatable inventory. Freshservice routes the request to SysOps. We verify the account ID and run a read-only collector through the SharedServices access we already have. It gives us one report of what was found and which reads failed. We retain that evidence with the ticket. The data, network, and platform owners still carry out their parts of the retirement. An authorized Organizations operator handles quarantine and final closure under the approved change.
>
> I’m asking for one non-production pilot, a named owner for each handoff, and agreement on where to retain the evidence. We’ll test ticket routing and compare the inventory with AWS before deciding whether to run it from GitHub or automate anything else.

For a five-minute walkthrough, start at the ticket, trace one account ID through SharedServices into the spoke, open the report, then point out where automation stops. Close by asking for the pilot account, the approved execution profile or GitHub trust owner, and the evidence retention owner.

## What each service does

| Service or component | Job in this process |
| --- | --- |
| **Freshservice** | Tracks the retirement request, existing approvals, assignee, evidence, and work done by each team. |
| **Freshservice Workflow Automator** | Matches the retirement request type and assigns it to SysOps. The assignee starts inventory manually in the current design. |
| **GitHub Actions** | Provides an optional repeatable runner once the company repo has an approved OIDC path into SharedServices. Takes the ticket reference and verified account ID and publishes the report and summary. |
| **GitHub OIDC, AWS IAM, and STS** | OIDC identifies the approved workflow to AWS, IAM determines which roles it can use, and STS supplies temporary credentials and confirms the actual account identity. Local runs use an existing authenticated AWS CLI profile instead. |
| **SharedServices and its existing StackSet** | Provide the existing cross-account route. The ticket account ID selects the member role the workflow attempts to assume. AFT and console-created accounts use the same inventory path where access is already deployed and authorized. |
| **AWS Organizations** | Answers organization membership and management-account identity. With an authorized metadata profile, also provides account state, parent OU, and delegation evidence. The management account owns the authorized OU move and member closure. |
| **AWS Control Tower** | Governs enrolled accounts. An operator checks enrollment and drift in the landing zone home Region and reviews what happens to controls when the account moves or unenrolls. |
| **AFT** | Owns the account request and account customizations for AFT-managed accounts. The platform owner coordinates account-specific offboarding and state retention. |
| **Workload and hub teams** | Retire services and account-specific network dependencies in their own accounts and Terraform workspaces. The member scan can only report what its role can see. |
| **Backup, archive, and billing services** | Preserve approved recovery copies and audit logs outside the retiring account where required, and provide billing evidence such as retained charges and commitments. Owners verify access and restore. |

The existing remediation role has broad reads **and** access-key write permissions. The collector makes read calls. For GitHub, use an existing role and trust explicitly approved for that repository and work. For the first local pilot, use the existing approved execution environment. [SharedServices and GitHub setup](github-inventory.md)

## What happens to one account from start to finish

| Stage | Who does it and what happens | Evidence to record |
| --- | --- | --- |
| **1. Intake** | Freshservice routes a matching retirement request to SysOps. The assignee confirms the account ID, environment, owner, existing approvals, and current OU. Identify platform and delegated-admin accounts before treating one as an ordinary spoke. | Ticket number, verified account ID and name, owner, original parent OU, approval links, and accountable teams. |
| **2. Read-only inventory** | The assignee runs `inventory.py` locally, or manually starts the approved GitHub workflow. The script checks the AWS account and organization before scanning enabled Regions and global services. It produces evidence even when some resource reads fail. | Markdown and JSON reports, the run link, billed usage, failed reads, and separately verified Organizations details. [Cost and data pilot](cost-and-data-inventory.md) |
| **3. Preserve and plan** | The application and backup owners decide which snapshots, logs, and records must be kept. Validate restore or access using the approved destination, including decryption. The hub owner checks both sides of routes, shares, DNS, and Transit Gateway attachments. Agree what is retired before quarantine and what must remain available during it. | Retention destination, backup identifiers, restore evidence, dependency owners, planned removals, rollback notes. |
| **4. Quarantine** | The authorized Organizations operator checks the destination OU and Control Tower auto-enrollment behavior. In the approved window, move the account to the designated quarantine OU and verify the new parent and effective controls. Record the start date and preserve the approved access paths still needed. | Original and destination OU IDs, verified parent, operator, change record, time, and effective control checks. |
| **5. Offboard and settle dependencies** | The correct owners complete the agreed cleanup. The AFT owner handles account-specific request, pipeline, and state if the account is actively managed by AFT. The Control Tower owner handles applicable unenrollment. Hub, workload, identity, security, and finance owners confirm their dispositions. If unenrollment moves the account or changes controls, recheck the parent and security posture. | AFT PR and pipeline evidence where applicable, enrollment outcome, hub changes, access changes, outstanding costs or retained commitments. |
| **6. Closure and follow-up** | After verification and the approved quarantine period, the authorized Organizations operator reconfirms the account ID and performs closure under the approved change. Record the resulting account state and follow up on retained evidence and charges. | Who acted, when, change/CloudTrail evidence, post-request account state, follow-up owner. |

The inventory report is a scoped list of findings. A successful run establishes that those configured reads completed. It does not prove the account has no dependencies or that closure is approved. An approved OU called **Suspended** or **Quarantine** is a destination. Moving into it is different from closing an account or observing the Organizations state `SUSPENDED`. [Operational runbook](runbook.md) · [AWS account closure](https://docs.aws.amazon.com/accounts/latest/reference/manage-acct-closing.html)

## What each file is for

| File | Use it for |
| --- | --- |
| [`README.md`](../README.md) | Start here when setting up Freshservice, configuring the repo, running inventory, and attaching evidence. |
| [`inventory.py`](../inventory.py) | The only working Python script. `main()` reads your options, `collect()` verifies the target and runs the inventory, `scan()` records results or errors, and the writers save the report and summary, and `read_costs()` collects two Cost Explorer views for the member. |
| [`.github/workflows/aws-inventory.yml`](../.github/workflows/aws-inventory.yml) | Manual GitHub entry point. Validates inputs, gets temporary credentials, selects AWS profiles, invokes `inventory.py`, and uploads evidence. |
| [`.gitignore`](../.gitignore) | Keeps the generated `evidence/` folder, local cases, and caches out of Git. |
| [`tests/test_inventory.py`](../tests/test_inventory.py) | Tests wrong-account and wrong-organization detection, disabled Regions, OU changes, denied reads, and evidence output using mocked AWS responses. |
| [`starter/inventory.py`](../starter/inventory.py) | Learning exercise for writing the collector yourself. The live workflow runs the root `inventory.py`. |
| [`examples/inventory.json`](../examples/inventory.json) | Fictional example of the JSON report. Use it in a demo to show what a reviewer sees. |
| [`docs/project-structure.md`](project-structure.md) | Exact company repo layout and the files to copy by hand. |
| [`docs/code-guide.md`](code-guide.md) | Every Python function, GitHub Actions step, and test explained in execution order. |
| [`docs/github-inventory.md`](github-inventory.md) | How to use the existing SharedServices profiles locally and configure GitHub after access is approved. |
| [`docs/architecture.md`](architecture.md) | Diagram of account boundaries and ownership. |
| [`docs/runbook.md`](runbook.md) | Operational handoffs, changes, closure, recovery, and evidence responsibilities. |
| [`docs/learn.md`](learn.md) | Small exercises for learning how the collector was built. |
| [`docs/lucidchart-prompt.txt`](lucidchart-prompt.txt) | Detailed instructions to paste into Lucidchart AI for a swimlane diagram. |

## Pilot it in this order

### 1. Run the offline tests

From a folder containing `inventory.py` and the `tests/` directory, run:

```bash
python3 inventory.py --help
python3 -m unittest discover -s tests -v
```

**Pass condition:** seven tests succeed. Show your manager the wrong-account test and the test that distinguishes `AccessDenied` from an empty result. No AWS credentials are needed here.

### 2. Test Freshservice routing

1. Open **Admin → Automation & Productivity → Automations → Workflow Automator** in the servicedesk workspace that owns retirement requests. Create a **Ticket** workflow for retirement intake.
2. Set **Event** to ticket creation. For a catalog request, make the **Condition** check both **Type is Service Request** and the exact existing retirement catalog item. If your tenant routes by a dedicated request field instead, match that field and value.
3. Set **Action** to assign the ticket to **SysOps** or your actual approved group. Leave your existing approval workflow and statuses in place. The job trigger remains a manual **Run workflow** by the assignee after the target is verified.
4. Test one matching request and one ordinary request in a test workspace if available. Otherwise use a narrowly scoped approved test rule. Check assignment and **Execution Logs**. Reassign tickets already raised before the routing rule if needed.

**Pass condition:** the matching request reaches SysOps, the unrelated request stays on its normal route, and the existing approval record behaves normally. Save a test ticket reference and show the rule or execution log in the demo. [Freshservice Workflow Automator](https://support.freshservice.com/support/solutions/articles/232139-workflow-automator-an-overview)

### 3. Run one approved non-production inventory locally

Use an existing SharedServices path approved for the selected account. Confirm the live account via STS. Use a test ticket and replace the fictional examples with the verified values.

```bash
aws sts get-caller-identity --profile approved-spoke-profile

mkdir -p evidence
python3 inventory.py \
  --ticket-id SR-12345 \
  --account-id 000000000001 --organization-id o-example1234 \
  --member-profile approved-spoke-profile \
  --output evidence/pilot-inventory.json \
  --summary evidence/pilot-summary.md
```

**Pass condition:** the report names the requested account and ticket, lists the enabled Regions it scanned, and records any read failures. Compare one known resource or empty service with the console using the same account and Region. If the optional Organizations profile was omitted, verify OU and delegation separately. An exit code of `2` or a denied call means you have a gap to resolve, not permission to retire the account.

### 4. Repeat from GitHub if the existing access is approved

Use the company repo’s protected `inventory` environment. Set `AWS_ORGANIZATION_ID`, `INVENTORY_RUNNER_ROLE_ARN`, and `MEMBER_INVENTORY_ROLE_NAME` to approved values. Set `ORGANIZATIONS_READ_ROLE_ARN` only if using an existing separate metadata role. Use the same verified account and test ticket in **Actions → Collect AWS retirement inventory → Run workflow**.

**Pass condition:** the workflow uses the intended roles, verifies the correct account, and produces the handoff summary and Markdown and JSON artifacts. The SysOps assignee links the run and attaches or links the approved evidence copy in Freshservice. Record which checks remain manual. If GitHub cannot assume the role, keep the local pilot path and have the platform owner review trust. [GitHub setup](github-inventory.md)

### 5. Rehearse the owner handoffs

With the test ticket, show where the backup owner records restore evidence, the hub owner records dependency disposition, and the Organizations operator would record the OU move. Stop the first pilot after evidence collection and the rehearsal. An actual move or closure is an approved operation on a specific account.

## Questions your manager may ask

| Question | Answer |
| --- | --- |
| What are we approving now? | A read-only pilot in one non-production account, a Freshservice routing rule to test, named owners, and an agreed evidence location. |
| Does a ticket start a delete? | The rule routes the request. The assignee starts inventory. An authorized operator performs closure only through the approved change. |
| Why GitHub if a local profile works? | The local run proves the collector and permissions first. GitHub adds an auditable run and an evidence artifact if the existing approved OIDC path is available. |
| What if the report says zero? | Review per-service status. An empty list after a successful read is evidence for that check. A denied or unavailable call remains a gap. |
| Does this require new roles everywhere? | Use the existing SharedServices path and approved member roles. Verify GitHub trust separately. The optional Organizations role is only for additional metadata. |
| What is different for a console-created account? | The same member-role inventory works. Platform owners verify its current Control Tower enrollment and whether any AFT or workload Terraform still manages it. |
| Where’s the audit trail? | Freshservice holds the ticket, approvals, owner notes, and evidence links. Preserve the report in the approved retention location and record changes in the owning AWS systems and repositories. |

## Make the visual

Copy the [Lucidchart AI prompt](lucidchart-prompt.txt) as one block. It draws the read-only path in one section, the human-owned retirement stages in another, and a pilot strip so the diagram makes clear what is proposed for the first run.
