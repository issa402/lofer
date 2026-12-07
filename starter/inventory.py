"""Your exercise: verify AWS identity, then collect read-only inventory."""

# 1. Sketch the report you want before calling AWS. Use examples/inventory.json.
# 2. Pick two calls first: STS GetCallerIdentity and EC2 DescribeRegions.
# 3. Keep the operation and its arguments separate for subprocess.run. Set output
#    to JSON and leave CLI pagination enabled. Keep test runs against a mock.
# 4. Expand the scan after you can distinguish a denied read from a successful
#    empty result. Put Regional and global operations in separate mappings.


class InventoryError(Exception):
    """An account mismatch, failed AWS call, or unexpected response."""


def aws(profile, region, service, operation, *arguments):
    # TODO: Run the CLI with a list of arguments. Capture stdout, stderr, and the
    # exit code. Parse stdout as JSON and raise InventoryError on a failed read.
    raise NotImplementedError("Implement aws() using a mocked subprocess result first.")


def collect(account_id, organization_id, organization_profile, member_profile, region):
    # TODO: Verify the Organizations ID and membership before trusting its report.
    # Reject a management account as a target and verify that the spoke profile
    # returns the exact target account ID. Resolve the parent and delegations.
    # TODO: Discover enabled Regions. Start with one EC2 read and one global S3
    # read, then add the remaining documented reads. Record failed scans explicitly.
    raise NotImplementedError("Implement collect() against mocked AWS responses.")


def main():
    # TODO: Parse the account ID, ticket reference, profiles, and output path.
    # Call collect() and create a new JSON file. Keep incomplete scans visible.
    raise NotImplementedError("Connect the collector to a command-line entry point.")


if __name__ == "__main__":
    main()
