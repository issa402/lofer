# Build the inventory collector yourself

This project has one operational Python file. The goal is to take a verified AWS account ID and collect evidence for a Freshservice retirement ticket. Freshservice, the account owners, and the change operator handle approvals and the retirement actions.

## 1. Design the output first

Inspect [the fictional inventory report](../examples/inventory.json). Write down what lets a reviewer trust it: the intended and observed account identity, parent OU, Regions scanned, successful reads, and failed reads. A denied API call should look different from a successful search that found zero resources.

## 2. Verify identity before scanning

Start by faking the return value from `aws sts get-caller-identity`. Inspect the `Account` field and compare it to the expected account ID. Use the Organizations read profile for membership and OU. Use the spoke profile for AWS resources. Simulate a mismatch and make sure it stops before Regions are scanned.

## 3. Add just two reads

Use `subprocess.run` with separate command arguments. Start with one Regional call, such as `ec2 describe-instances`, and one global call, such as `s3api list-buckets`. Parse JSON, keep the AWS CLI paginator available, and store the identifiers the report needs. Then expand the operation map.

## 4. Give the script an entry point

Use `argparse` to accept the ticket reference, account ID, organization ID, both profile names, and the output path. GitHub and an operator’s local CLI should call the same function. Use exclusive file creation so a repeat run cannot overwrite earlier evidence. Test passing, incomplete, and failed runs.

Try the [commented starter](../starter/inventory.py) first, then compare it with the [working inventory script](../reference/inventory.py). [Tests](../tests/test_inventory.py)
