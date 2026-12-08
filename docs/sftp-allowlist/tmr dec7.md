# tmr dec7

The code paths below are relative to the separate SFTP allowlist project.

## How Lambda syncs the prefix list to the new AWS JSON

The sync is already in the Lambda. The source of truth for the desired CIDRs is the latest validated AWS `ip-ranges.json`. The source of truth for the currently allowed CIDRs is the EC2 prefix list. Each run reads both, compares the exact CIDRs, and applies only the differences.

Suppose A, B, C, and D stand for different CIDRs:

```text
EC2 prefix list now:       A, B, C
New AWS JSON wants:        A, B, D
Lambda's change plan:      add D, remove C
Desired final prefix list: A, B, D
```

Lambda leaves A and B alone. In write mode, it adds D and verifies that EC2 has applied it. It then removes C if the removal guard allows it. The security group still points to the same prefix list ID throughout the sync.

## Where to read the code

| Code | What it does |
| --- | --- |
| `lambda/feed.py`, `download()` and `ranges()` | Fetches the current AWS JSON into memory and selects the exact `GLOBALACCELERATOR` CIDRs for the configured address family. The IPv4 deployment reads the IPv4 section. |
| `lambda/reconciler.py`, `reconcile()` | Reads the DynamoDB state, validates the publication, reads the current EC2 list, and calculates the new and stale entries. |
| `lambda/reconciler.py`, `snapshot()` | Reads the actual entries from a single EC2 prefix list version, including all pages. |
| `lambda/reconciler.py`, `apply()` and `modify()` | Checks capacity, writes additions before removals, and reads back each change to verify it. EC2 checks the list version on every write. |
| `terraform/main.tf`, `aws_dynamodb_table.state` | Creates the table and passes its name to Lambda as `STATE_TABLE`. |
| `lambda/reconciler.py`, `save_state()` | Writes or replaces the DynamoDB row for this prefix list. |

The set comparison in `reconcile()` is what turns the new JSON into the sync plan:

```python
desired = ranges(raw, self.family)
metadata, current = self.snapshot()
additions, removals = desired - current, current - desired
```

- `desired - current` gives you D, the new range absent from EC2.
- `current - desired` gives you C, the stale range absent from the validated feed.
- When both sets are empty, the prefix list already matches. Lambda makes no EC2 update.

## What the literal three-entry example does today

There is a **10% default removal guard**. Removing C from a three-entry list would remove **one third of the current list**, which exceeds that threshold.

| Condition | Actual result |
| --- | --- |
| Dry-run | Reports `add D, remove C`. The list stays A, B, C. |
| Write mode, at least four slots available | Adds and verifies D. Holds C for review and raises an error for the alarm. The list stays A, B, C, D until the stale entry is reviewed. |
| Write mode, space for only three entries | Stops before changing the list. Adding first would require four slots. |
| One removal out of ten existing entries, enough room for the addition, and no prior hold | Adds and verifies D, then removes and verifies C. The final list matches the feed. |

The percentage is calculated against the list **before** adding D. An active hold stays in DynamoDB across retries and later publications while stale CIDRs remain. That prevents a blocked removal from slipping through after an earlier run increased the list size. The default comes from `max_removal_percent` in `terraform/variables.tf`.

## What DynamoDB remembers

The table has one live row keyed by the prefix list ID. It records the latest accepted AWS publication token, the SHA-256 fingerprint of the file that was accepted, and the removal hold. The JSON and the CIDRs are processed in memory. EC2 stores the actual allowlist.

The stored token helps Lambda skip an older SNS notice. The same accepted publication can run again. Lambda reads the **live** EC2 list each time, so a retry after a successful addition can see that D is already present and work only on what remains. Saving the token means the publication was accepted. It does not mean every EC2 change has finished.

## Try it in order

1. Run the two local tests below from the project root. The first simulates a replacement that passes the guard. The second demonstrates that Lambda can add new ranges and preserve the hold across publications. Neither test calls AWS.

   ```bash
   python3 -m unittest discover -s tests -p test_reconciler.py -k small_removal -v
   python3 -m unittest discover -s tests -p test_reconciler.py -k guard -v
   ```

2. For a live non-production dry-run, start with `enable_triggers = false`, `dry_run = true`, and `security_group_ids = []` in `terraform/terraform.tfvars`. Invoke Lambda manually with `{"trigger":"daily-compliance"}`. Check the `reconciliation_plan` log and DynamoDB state.
3. For the live write test, keep the list unattached and triggers disabled, then set `dry_run = false` through Terraform and invoke Lambda again. An empty list will be seeded with the current AWS ranges. The local tests are the repeatable way to simulate a later A/B/C → A/B/D feed change.

For the full rollout and rollback steps, see `docs/rollout.md` in the SFTP allowlist project.
