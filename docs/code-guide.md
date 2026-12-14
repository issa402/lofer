# What each code file does

The collector reads AWS and writes an inventory report. Freshservice holds the ticket and approvals. A ticket reference such as `SR-12345` is a label the operator supplies. The script copies it into the report. See the [Freshservice automation setup](../README.md#1-set-up-the-freshservice-ticket-automation) for ticket routing and [the project structure](project-structure.md) for the files to copy into the company repo.

| File | When to use it |
| --- | --- |
| [`inventory.py`](../inventory.py) | Run the actual inventory locally with approved AWS profiles, or let GitHub run the same command. |
| [`retention_plan.py`](../retention_plan.py) | Read the private inventory JSON and write a Markdown checklist for data and network owners. |
| [`archive_transfer.py`](../archive_transfer.py) | Preview and copy one approved object or shared snapshot into the destination account, then verify it from its receipt. |
| [`infra/retirement-archive.yml`](../infra/retirement-archive.yml) | Optionally provision an encrypted S3 bucket from the retention account using its approved KMS key. |
| [`.github/workflows/aws-inventory.yml`](../.github/workflows/aws-inventory.yml) | Use when the company repo has an approved GitHub OIDC route into SharedServices and you want a reusable inventory run and evidence artifact. |
| [`starter/inventory.py`](../starter/inventory.py) | Use for practice when you want to build the collector from scratch. Its functions contain exercises. |
| [`tests/test_inventory.py`](../tests/test_inventory.py) | Run to check account verification, errors, and output locally with mocked AWS responses. |

[`.gitignore`](../.gitignore) keeps generated evidence and Python caches out of Git. [`examples/inventory.json`](../examples/inventory.json) shows the shape of a report using fictional data.

## inventory.py

Start at the bottom. When Python runs this file directly, the `if __name__ == "__main__"` guard calls `main()` and passes its result to `sys.exit()`. Importing the file from a test lets you call one function at a time without starting a scan.

```text
main()
  ├─ Validate the text passed on the command line
  ├─ collect()
  │    ├─ Verify AWS account and organization
  │    ├─ Read optional Organizations metadata
  │    ├─ Discover enabled Regions, scan each, and run global checks
  │    ├─ Read account-filtered billing by usage type and Region
  │    └─ Return a report dictionary
  ├─ Add the ticket label, format human_report(), and write both reports
  └─ write_job_summary() if requested
```

### Every function and its use case

| Function | What the code does | Why it exists |
| --- | --- | --- |
| `main(argv=None)` | Uses `argparse` to read the flags, calls `collect()`, adds the supplied ticket reference, and writes the output. | Gives GitHub and a local operator the same entry point. Tests can pass a list of arguments directly. |
| `account_id(value)` | Uses a regular expression to require 12 digits. | Catches typos in `--account-id` before making an AWS request. STS checks the actual account later. |
| `organization_id(value)` | Checks the expected `o-` format for `--organization-id`. | Separates input validation from verifying which organization AWS returns. |
| `ticket_id(value)` | Checks that the optional ticket label uses allowed characters and length. | Keeps the identifier safe to carry into the report and summary. It is not used to fetch a Freshservice ticket. |
| `collect(account_id, organization_id, organization_profile, member_profile, region)` | Verifies the organization and spoke identity, rejects the Organizations management account as a target, discovers enabled Regions, runs Regional and global checks, and builds the report. If given an Organizations profile, it rereads the parent after the scan. | Coordinates one complete run and catches a wrong account or an OU move during inventory. |
| `identity(profile, region)` | Calls STS `GetCallerIdentity` through `aws()`. | Tells the collector which account and principal the profile actually uses before it inspects resources. |
| `read_organization_details(organization_profile, region, account_id)` | Reads the account name and state, parent OU, and delegated administrator information. | Adds governance context when an approved Organizations profile is supplied. Without that profile, membership is verified from the spoke and those optional fields are empty. |
| `scan(profile, region, operations)` | Runs each named operation through `aws()`, expects a list, and records success or error under the operation's name. | Distinguishes “AWS returned zero resources” from “AWS denied access” and keeps scanning the other services. |
| `aws(profile, region, service, operation, *arguments)` | Builds a list of AWS CLI arguments, calls `subprocess.run()`, and parses stdout as JSON. Raises `InventoryError` if the process is unavailable, times out, fails, or returns invalid JSON. | Centralizes command execution and the error format. `*arguments` accepts extra flags such as `--query`. |
| `scan_region(profile, region)` | Runs the fixed Regional checks, then lists recovery points from each accessible AWS Backup vault. | Keeps vault and retention dependencies visible. |
| `cost_view(profile, account, start, end, dimension)` | Pages through a single Cost Explorer query filtered by linked account. Adds costs with Decimal and keeps currency and estimate status. | Reconciles billed usage without losing pages or mixing currencies. |
| `read_costs(profile, account, start, end, skip)` | Reads the usage-type and Region views independently. | Preserves one view when the other fails and records skipped billing. |
| `markdown_value(value)` | Escapes AWS-provided text before putting it in Markdown or a table. | Keeps names and errors readable when they contain Markdown or HTML characters. |
| `human_report(report, complete)` | Formats bills, gaps, and live AWS resources for operators. | Makes it possible to reconcile costs and resource IDs without reading raw JSON. |
| `write_report(path, contents)` | Creates a JSON or Markdown file with owner-only permissions on Linux and fails if it already exists. | Preserves a prior evidence file when you accidentally reuse its filename. |
| `write_job_summary(path, report, complete)` | Appends Markdown with the ticket, verified account, completion result, Region count, failed-read count, and OU check status. | Gives the operator a short handoff without putting AWS resource names in the GitHub summary. The full inventory appears in the Markdown and JSON files. |

`InventoryError` is the custom exception used for expected inventory failures. In `scan()`, a read failure becomes a report entry. A fatal identity or setup error reaches `main()` and returns exit code 1. A partial scan, incomplete billing evidence, or detected OU change returns exit code 2 with the evidence preserved. Exit code 0 means the configured checks completed. It does not approve account retirement.

### Read one line in scan()

The `REGIONAL` and `GLOBAL` dictionaries define the checks. Each entry contains a **report label** and a tuple with the **AWS CLI service, operation, and projection**, plus optional arguments.

```python
operations = {
    "ebs_volumes": ("ec2", "describe-volumes", "Volumes[].VolumeId"),
}
for name, (service, operation, query, *arguments) in operations.items():
    # name is "ebs_volumes" and service is "ec2"
    # operation is "describe-volumes" and query is "Volumes[].VolumeId"
    print(name, service, operation, query)
```

`.items()` gives Python a key and a tuple. The left side names the report key and unpacks the tuple. `*arguments` collects optional flags such as `--owner-ids self` for snapshots. The real volume projection captures IDs, size, type, encryption, and attachment metadata. If the call succeeds with no volumes, that entry has `"status": "ok", "resources": []`. An access error has `"status": "error"` and the error message. A test covers that difference because it matters when deciding whether a ticket has complete evidence.

## retention_plan.py

| Function or file section | What it does |
| --- | --- |
| `PATHS` | Maps inventory check names to an owner review action. For example, EBS snapshots need a recovery date and restore check, while Transit Gateway attachments need the hub owner. |
| `SNAPSHOT_ID` | Extracts an exact AWS snapshot ID from a Backup ID or EC2 snapshot ARN. |
| `snapshot_review(candidates, matching_points)` | Lists EBS points by Region and reported volume with timestamps, sizes, exact Backup matches, and visible AMI dependencies. |
| `build_plan(report, destination)` | Walks the global and Regional reads, retains coverage gaps, and lists a Backup EBS point alongside a matching Regional native snapshot. Recovery points without an exact match stay in the plan. Every row is a candidate for human review. |
| `main(argv=None)` | Validates arguments, opens the JSON, and uses the inventory writer to create a fresh owner-only Markdown file. Copy commands live in the runbook and run under the operator's approved AWS profiles. |

The CloudFormation template uses an existing key in the destination account. It enables versioning and Bucket Owner Enforced ownership, blocks public access, and retains the bucket if its stack is removed. See the commented code and the copy/verification instructions. [Native AWS retention runbook](native-aws-retention.md)

## archive_transfer.py

| Function | What it does |
| --- | --- |
| `destination_identity()` | Verifies which account the active destination profile actually uses. |
| `prepare()` | Checks the destination key and the exact source object or snapshot. Builds the metadata preview before any copy. |
| `request_copy()` | Calls S3 CopyObject with source and destination conditions, or EC2 CopySnapshot with the archive key and transfer tag. |
| `verify()` | Looks up the exact retained version or snapshot and checks its size, encryption, and completion. |
| `finish_receipt()` | Replaces the local JSON receipt atomically and preserves owner-only file permissions. |
| `main()` | Parses the copy arguments and requires an explicit `--execute` flag and a new receipt path for writes. |

[Archive transfer commands](run-archive-transfer.md)

## aws-inventory.yml

This YAML defines a manual GitHub Actions job. `workflow_dispatch` makes **Run workflow** available. `contents: read` lets checkout read the repository. `id-token: write` lets the job request a GitHub OIDC token. The AWS IAM trust and permissions still decide which roles the job can use. Repository environment variables identify the approved roles. [GitHub and SharedServices setup](github-inventory.md#use-the-same-path-from-github)

| Step in the YAML | What happens and why |
| --- | --- |
| Validate the request and environment settings | Rejects malformed ticket IDs, account IDs, and role settings before AWS access. The ticket supplies the account ID. The GitHub environment supplies the role name. |
| Check out the inventory code | Makes the repository files available to the runner so it can call `inventory.py` from the root. |
| Get temporary SharedServices credentials through OIDC | GitHub proves its identity and the action obtains an AWS session for the approved SharedServices role. |
| Verify identity and collect inventory | Creates temporary AWS CLI profiles for the selected member and optional Organizations and billing roles. Runs `inventory.py` with the ticket reference. Records whether it produced a report even if some reads failed. |
| Upload the inventory evidence | Uploads `inventory.md` and `inventory.json` when evidence exists. The SysOps assignee then links or attaches approved evidence to the ticket. |

## starter/inventory.py

| Exercise | What to build |
| --- | --- |
| `InventoryError` | Give expected AWS read failures a recognizable exception that your scan can catch. |
| `aws()` | Start with a fake JSON response and test a nonzero exit code. Then implement the shared CLI wrapper. |
| `collect()` | Start with a profile from the right account and one from the wrong account. Add one Regional check and one global check once those behave correctly. |
| `main()` | Accept the arguments and write a report. Try a repeated output filename so you can decide how to preserve earlier evidence. |

Read the [learning sequence](learn.md) to build this in small steps.

## test_inventory.py

`InventoryTests` simulates AWS replies. `CommandTests` exercises the CLI and creates output files in a temporary directory. With `@patch("inventory.aws")`, a test replaces the real AWS helper. The `side_effect` list gives it a different return value or error for each expected call, so the test can exercise the sequence without AWS credentials.

| Test function | Case it protects |
| --- | --- |
| `test_existing_spoke_role_can_verify_membership_without_org_profile` | The collector can verify its organization using the spoke profile and leave optional OU fields empty. |
| `test_spoke_in_wrong_organization_stops_before_inventory` | A mismatched organization stops the run before reading resources. |
| `test_enabled_regions_and_parent_change_are_recorded` | The collector skips a disabled Region, records a failed read, and flags a change to the parent OU. |
| `test_access_failure_is_distinct_from_an_empty_collection` | A denied read stays visibly different from a successful check that found nothing. |
| `test_management_account_is_rejected_before_scanning` | The collector refuses its organization’s management account as a scan target. |
| `test_wrong_member_identity_stops_before_regional_inventory` | Credentials for another account fail the STS identity check before Regions are scanned. |
| `test_cli_keeps_an_incomplete_report_with_the_ticket_reference` | A partial scan still writes evidence, includes the ticket label, returns code 2, and keeps resource names out of the short summary. |

The suite also covers billing pagination and account filters, billed Regions omitted from the scan, EBS and network resource reads, backup vault scope, and the default credential chain. From the repo root, run the suite with `python3 -m unittest discover -s tests -v`.
