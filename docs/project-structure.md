# Build the company project by copying files

Use `lofer` as the reference. Open the files there and copy them into your company folder. You can do this in your editor without cloning the learning repository.

## Company folder layout

```text
aws-account-retirement/
├── README.md
├── .gitignore
├── inventory.py
├── retention_plan.py              # Plans what owners need to review
├── archive_transfer.py            # Copies one approved item and verifies its receipt
├── infra/
│   └── retirement-archive.yml     # Optional new destination S3 bucket
├── .github/
│   └── workflows/
│       └── aws-inventory.yml      # Add when GitHub access is approved
└── tests/
    └── test_inventory.py          # Optional local test suite
```

If the company repo already exists, put these paths at its root. If you are creating a new folder on your ThinkPad, open `~/GA_AWS/aws-account-retirement` or whatever folder your team chooses. GitHub requires the workflow under `.github/workflows/` at the repo root, and the checked-in workflow calls `python3 inventory.py` from that root.

| File | What to do with it |
| --- | --- |
| [`inventory.py`](../inventory.py) | Copy into the root. This is the working Python script. It verifies the AWS identity and organization and reads the inventory. You can run it locally before setting up GitHub. |
| [`.github/workflows/aws-inventory.yml`](../.github/workflows/aws-inventory.yml) | Copy into the same path if the company repo has an authorized OIDC route into SharedServices. GitHub uses this YAML to sign in, select the member role, run the Python script, and upload the evidence. |
| [`.gitignore`](../.gitignore) | Copy into a new repo or merge the lines you need into the existing file. `evidence/` is generated output and belongs in approved evidence storage. |
| `README.md` | Add a short operator guide in the company repo. Copy the relevant steps from this repo’s [README](../README.md), including where your team starts the run and records evidence. |
| [`tests/test_inventory.py`](../tests/test_inventory.py) | Optional. Copy it into `tests/` to run the inventory tests without AWS access. |

The working copy uses the **member role that an existing SharedServices StackSet already deploys**. You do not need an `iam/` folder or a separate project for each account. Leave `starter/`, `examples/`, and the learning notes in `lofer` unless someone wants them for training.

## Copy in this order

1. Open [`inventory.py`](../inventory.py) in `lofer`, select **Raw**, and save that text as `inventory.py` in the root of your company folder.
2. Copy or merge [`.gitignore`](../.gitignore) and add your company README. If you want the tests, make the `tests/` folder and copy [`test_inventory.py`](../tests/test_inventory.py).
3. Run `python3 inventory.py --help` from the company folder. With the tests copied, run `python3 -m unittest discover -s tests -v`. Then try one verified account using the [existing SharedServices access instructions](github-inventory.md#first-run-with-the-existing-sharedservices-path).
4. When the GitHub path is approved, create the hidden `.github/workflows/` folder and copy [`aws-inventory.yml`](../.github/workflows/aws-inventory.yml). Configure the private repo’s `inventory` environment using the [GitHub settings](github-inventory.md#use-the-same-path-from-github).
5. For native AWS retention, copy [`retention_plan.py`](../retention_plan.py) beside `inventory.py`. Copy [`infra/retirement-archive.yml`](../infra/retirement-archive.yml) if you are creating a destination S3 archive. Then follow the [native AWS retention runbook](native-aws-retention.md) with your inventory JSON and approved destination.
6. Copy [`archive_transfer.py`](../archive_transfer.py) beside the current `inventory.py`. Use the [copy runbook](run-archive-transfer.md) to preview, submit, and verify one item at a time.

## How it runs

```mermaid
sequenceDiagram
    participant FS as Freshservice
    actor Ops as SysOps operator
    participant Run as Local CLI or approved GitHub job
    participant SS as Existing SharedServices role
    participant SP as Member account from the ticket

    FS->>Ops: Assign ticket and record approvals
    Ops->>Run: Provide ticket reference and verified account ID
    Run->>SS: Use approved local session or GitHub OIDC access
    Run->>SP: Assume the member role through SharedServices
    Run->>SP: Check STS account ID and AWS organization
    alt Identity and organization match
        Run->>SP: List resources in enabled Regions and global services
        SP-->>Run: Return resources and read errors
        Run-->>Ops: Produce inventory.md, inventory.json, and the handoff summary
        Ops->>FS: Attach or link evidence and record any gaps
    else Role access or identity check fails
        Run-->>Ops: Stop before the resource scan
    end
```

The script runs the same AWS reads whether the operator starts it locally or from GitHub. The optional Organizations profile adds account state, OU, and delegation information. If you omit it, record those checks separately in the ticket.

**The inventory ends at evidence collection.** Backup, hub cleanup, AFT/Control Tower offboarding, the quarantine OU move, and closure go through their assigned owners and the approved change. [Owner handoffs](runbook.md#who-does-what-and-where-the-evidence-goes)
