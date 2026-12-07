# Build the working AWS retirement inventory repo

Use one private SysOps repository. GitHub Actions needs the workflow file and the Python collector at the paths shown below. Keep the IAM deployment templates and a short README with the project so the next operator can see where its AWS access comes from. The rest of the learning repo is useful reference material while you set it up.

## 1. What to create on your computer

For example, make the working folder `~/GA_AWS/aws-account-retirement-ops`. This is what goes inside it:

```text
aws-account-retirement-ops/
├── README.md
├── .gitignore
├── .github/
│   └── workflows/
│       └── aws-inventory.yml
├── reference/
│   └── inventory.py
├── iam/
│   ├── inventory-runner.yml
│   ├── inventory-organizations.yml
│   └── inventory-member.yml
└── tests/
    └── test_inventory.py
```

**Keep `reference/inventory.py` at that path.** The folder is retained from the learning repo, but this is the working copy of the script. The workflow explicitly calls `python3 reference/inventory.py` from the repository root. If you rename it later, update that path in the workflow and tests. GitHub searches for workflow YAML under the root `.github/workflows/`, so do not nest this project as a subfolder of the GitHub repo.

### What each working file does

| File | Job |
| --- | --- |
| `README.md` | Document the repository's purpose, who operates it, and where the approved Freshservice evidence belongs. The setup commands below make a small README for the working copy. |
| `.gitignore` | Keeps generated reports, local account cases, Python caches, and local environments out of Git. The `evidence/` folder is created when a run needs it. |
| `.github/workflows/aws-inventory.yml` | Adds **Actions → Collect AWS retirement inventory → Run workflow**. Accepts a ticket reference and account ID, signs in through OIDC, creates temporary AWS CLI profiles, runs the collector, and uploads the JSON report. |
| `reference/inventory.py` | Checks Organizations and STS identities before reading resources. Uses AWS CLI v2 to scan enabled Regions plus the global checks. Writes the JSON and summarizes missing coverage or a parent OU change. |
| `iam/inventory-runner.yml` | Deploy in **SharedServices**. Creates the entry role that trusts the approved GitHub repository and its `inventory` environment. Its policy names the exact destination role ARNs it can assume. |
| `iam/inventory-organizations.yml` | Deploy in **Organizations management** or an authorized delegated-admin account that can perform all the required reads. Creates the role used for organization membership, OU, and delegation checks. |
| `iam/inventory-member.yml` | Deploy in each **approved member account**. Creates `AccountInventoryRead`, which trusts the SharedServices runner. Use the same template for AFT and console-created accounts. |
| `tests/test_inventory.py` | Optional for running the workflow. Keep it to test account verification, incomplete reads, and report output without contacting AWS. |

### Copy the files

Run this on your own computer. It creates a separate working folder and leaves the learning checkout available for comparison. If you already cloned `lofer`, set `source_dir` to that checkout's location and skip the clone.

```bash
(
  set -eu
  base="$HOME/GA_AWS"
  source_dir="$base/lofer-learning"
  work_dir="$base/aws-account-retirement-ops"

  mkdir -p "$base"
  if [ ! -e "$source_dir" ]; then
    git clone https://github.com/issa402/lofer.git "$source_dir"
  fi
  mkdir "$work_dir"
  mkdir -p "$work_dir/.github/workflows" "$work_dir/reference" \
    "$work_dir/iam" "$work_dir/tests"

  cp "$source_dir/.gitignore" "$work_dir/.gitignore"
  cp "$source_dir/.github/workflows/aws-inventory.yml" "$work_dir/.github/workflows/"
  cp "$source_dir/reference/inventory.py" "$work_dir/reference/"
  cp "$source_dir/iam/inventory-runner.yml" "$source_dir/iam/inventory-organizations.yml" \
    "$source_dir/iam/inventory-member.yml" "$work_dir/iam/"
  cp "$source_dir/tests/test_inventory.py" "$work_dir/tests/"

  cat > "$work_dir/README.md" <<'EOF'
# AWS Retirement Inventory

From an approved Freshservice ticket, verify the account ID and run
**Collect AWS retirement inventory** in GitHub Actions. Attach the JSON or link
the approved retained copy in the ticket.

See the [setup guide](https://github.com/issa402/lofer/blob/main/docs/github-inventory.md)
for the AWS roles and GitHub environment. Preserve real inventory reports in the
approved evidence location.
EOF

  cd "$work_dir"
  python3 -m unittest discover -s tests -v
)
```

`mkdir "$work_dir"` stops the copy if that working directory already exists. If you already have an approved SysOps checkout, copy the listed files into that repo's root through its usual review process. Use a private operational repo and configure its actual AWS account values in the GitHub environment, since the `lofer` examples contain fictional values.

### What stays in the learning repo

| File | Use it for |
| --- | --- |
| [`starter/inventory.py`](../starter/inventory.py) | A guided exercise to write the collector yourself. |
| [`examples/inventory.json`](../examples/inventory.json) | An example of the report format with fictional data. |
| [`docs/learn.md`](learn.md) | The order to build and test the code if you start from scratch. |
| [`docs/github-inventory.md`](github-inventory.md) | Detailed setup for the roles, AWS CLI profiles, and a pilot run. |
| [`docs/architecture.md`](architecture.md) | The AWS account boundaries and who owns each part of the retirement. |
| [`docs/runbook.md`](runbook.md) | The operator steps for backups, networking, quarantine, and eventual closure. |
| [`docs/lucidchart-prompt.txt`](lucidchart-prompt.txt) | The detailed Lucidchart AI prompt for the team diagram. |

## 2. Connect the working repo and AWS once

1. **Freshservice.** Route your existing account retirement request type to SysOps using Workflow Automator. Use the existing ticket approvals. The operator verifies the target and starts inventory in GitHub. [Freshservice setup](../README.md#1-set-up-the-freshservice-ticket-automation)
2. **SharedServices.** Verify the GitHub OIDC provider, then deploy `inventory-runner.yml` with the exact private GitHub repository name and intended destination role ARNs. The destination role ARNs can be entered before those roles exist.
3. **Organizations and one pilot member.** Deploy `inventory-organizations.yml` and `inventory-member.yml` using the SharedServices runner ARN as the trusted principal. A member can be scanned when the runner policy allows its exact role ARN and the member role trusts that runner.
4. **GitHub.** Create the `inventory` environment and restrict it to the approved branch. Set the environment variables `AWS_ORGANIZATION_ID`, `INVENTORY_RUNNER_ROLE_ARN`, and `ORGANIZATIONS_READ_ROLE_ARN`. The workflow defaults to `ubuntu-latest` and the bootstrap Region `us-east-1`. Use `INVENTORY_RUNNER_LABEL` or `INVENTORY_REGION` if your approved setup differs. Place the workflow on the repo’s default branch so GitHub exposes **Run workflow**.

## 3. Follow one ticket through the system

```mermaid
sequenceDiagram
    participant FS as Freshservice
    actor Ops as SysOps operator
    participant GH as GitHub Actions + inventory.py
    participant SS as AWS SharedServices
    participant ORG as AWS Organizations
    participant SP as Target member account

    FS->>Ops: Route the retirement request and record approvals
    Ops->>GH: Run inventory with ticket reference and verified account ID
    GH->>SS: Exchange GitHub OIDC token for temporary AWS credentials
    GH->>ORG: Assume Organizations read role through SharedServices
    ORG-->>GH: Organization membership, parent OU, and delegation details
    alt Organization and target match
        GH->>SP: Assume AccountInventoryRead through SharedServices
        SP-->>GH: STS caller identity
        alt Caller account matches the ticket account
            GH->>SP: Read enabled Regions and listed AWS services
            SP-->>GH: Resource identifiers and any read failures
            GH-->>Ops: Upload inventory.json and show the handoff summary
            Ops->>FS: Link the workflow run and attach or link approved evidence
        else Role assumption fails or caller account differs
            GH-->>Ops: Stop before scanning resources
        end
    else Account or organization check fails
        GH-->>Ops: Stop and check the ticket or AWS profiles
    end
```

The account ID selects the spoke role by its ARN. For example, fictional account `000000000001` selects `arn:aws:iam::000000000001:role/AccountInventoryRead`. It also gives the collector an account ID to verify with STS before scanning.

A complete scoped scan returns exit code **0**. A partial scan or a parent change returns exit code **2** and still uploads the JSON if available. An early identity or access failure returns exit code **1**. Read the failed step before deciding whether the account was inspected.

**The workflow ends at evidence collection.** The SysOps assignee records the report in Freshservice. Data owners handle snapshots and restore checks. Network owners verify the retiring spoke's connections from the hub side. AFT and Control Tower owners handle offboarding as applicable, and an authorized Organizations operator handles the quarantine move and eventual closure. [Who owns the follow-up work](runbook.md#who-does-what-and-where-the-evidence-goes)
