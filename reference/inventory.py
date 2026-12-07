"""Collect read-only AWS inventory and write evidence for a Freshservice ticket."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys


# JMESPath projections record identifiers only. Each command is a fixed read operation.
REGIONAL = {
    "ec2_instances": ("ec2", "describe-instances", "Reservations[].Instances[].{id:InstanceId,state:State.Name}"),
    "ebs_volumes": ("ec2", "describe-volumes", "Volumes[].VolumeId"),
    "nat_gateways": ("ec2", "describe-nat-gateways", "NatGateways[].{id:NatGatewayId,state:State}"),
    "elastic_ips": ("ec2", "describe-addresses", "Addresses[].AllocationId"),
    "tgw_attachments": ("ec2", "describe-transit-gateway-attachments", "TransitGatewayAttachments[].{id:TransitGatewayAttachmentId,tgw:TransitGatewayId,owner:ResourceOwnerId,state:State}"),
    "vpc_peering": ("ec2", "describe-vpc-peering-connections", "VpcPeeringConnections[].VpcPeeringConnectionId"),
    "direct_connect_connections": ("directconnect", "describe-connections", "connections[].connectionId"),
    "vpn_connections": ("ec2", "describe-vpn-connections", "VpnConnections[].VpnConnectionId"),
    "rds_instances": ("rds", "describe-db-instances", "DBInstances[].DBInstanceIdentifier"),
    "rds_clusters": ("rds", "describe-db-clusters", "DBClusters[].DBClusterIdentifier"),
    "eks": ("eks", "list-clusters", "clusters"),
    "lambda": ("lambda", "list-functions", "Functions[].FunctionName"),
    "redshift": ("redshift", "describe-clusters", "Clusters[].ClusterIdentifier"),
    "opensearch": ("opensearch", "list-domain-names", "DomainNames[].DomainName"),
    "vpc_endpoints": ("ec2", "describe-vpc-endpoints", "VpcEndpoints[].VpcEndpointId"),
}
GLOBAL = {
    "s3_buckets": ("s3api", "list-buckets", "Buckets[].Name"),
    "route53_zones": ("route53", "list-hosted-zones", "HostedZones[].Id"),
}


class InventoryError(Exception):
    """Report a failed identity check or AWS read to the CLI boundary."""


def aws(profile, region, service, operation, *arguments):
    """Use CLI pagination and JSON. Pass argument tokens directly to the subprocess."""
    command = [
        "aws", f"--profile={profile}", f"--region={region}", "--output=json",
        "--no-cli-pager", "--no-cli-auto-prompt", service, operation, *arguments,
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=90)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise InventoryError(f"{service} {operation}: {type(exc).__name__}") from exc

    if completed.returncode:
        raise InventoryError(
            f"{service} {operation}: {completed.stderr.strip() or 'AWS CLI failed'}"
        )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise InventoryError(f"{service} {operation}: invalid JSON response") from exc


def identity(profile, region):
    """Bind every profile to its AWS account before trusting the API output."""
    return aws(profile, region, "sts", "get-caller-identity")


def scan(profile, region, operations):
    """Keep access errors separate from a successful result containing zero resources."""
    results = {}
    for name, (service, operation, query) in operations.items():
        try:
            resources = aws(profile, region, service, operation, "--query", query)
            if not isinstance(resources, list):
                raise InventoryError(f"{service} {operation}: expected a resource list")
            results[name] = {"status": "ok", "resources": resources}
        except InventoryError as exc:
            results[name] = {"status": "error", "error": str(exc)}
    return results


def read_organization_details(organization_profile, region, account_id):
    """Collect optional OU, account state, and delegated administrator evidence."""
    account = aws(
        organization_profile, region, "organizations", "describe-account",
        "--account-id", account_id,
    )["Account"]
    parents = aws(
        organization_profile, region, "organizations", "list-parents",
        "--child-id", account_id,
    )["Parents"]
    if len(parents) != 1:
        raise InventoryError("Expected one parent OU or root for the member account.")

    # List the organization's registered admins first. Ordinary members can raise
    # AccountNotRegistered if queried directly with ListDelegatedServicesForAccount.
    administrators = aws(
        organization_profile, region, "organizations", "list-delegated-administrators"
    )["DelegatedAdministrators"]
    is_delegated_admin = any(admin["Id"] == account_id for admin in administrators)
    delegated = []
    if is_delegated_admin:
        delegated = aws(
            organization_profile, region, "organizations", "list-delegated-services-for-account",
            "--account-id", account_id,
        )["DelegatedServices"]

    return account, parents, is_delegated_admin, delegated


def collect(account_id, organization_id, organization_profile, member_profile, region):
    """Verify organization and account context before collecting the inventory."""
    org_caller = None
    member = None
    if organization_profile:
        org_caller = identity(organization_profile, region)
        caller = org_caller
    else:
        # An ordinary member can describe its own organization. It needs no
        # separate Organizations role to prove membership for this inventory.
        member = identity(member_profile, region)
        if member["Account"] != account_id:
            raise InventoryError("The member profile does not resolve to the requested AWS account.")
        caller = member
    if not caller["Arn"].startswith("arn:aws:"):
        raise InventoryError("This collector supports the commercial AWS partition.")

    organization = aws(
        organization_profile or member_profile, region, "organizations", "describe-organization"
    )["Organization"]
    if organization["Id"] != organization_id:
        raise InventoryError("The AWS profile points to a different organization.")
    if organization["MasterAccountId"] == account_id:
        raise InventoryError("The target is the organization management account.")

    account, parents, is_delegated_admin, delegated = {}, None, None, None
    if organization_profile:
        account, parents, is_delegated_admin, delegated = read_organization_details(
            organization_profile, region, account_id
        )

    if member is None:
        member = identity(member_profile, region)
    if member["Account"] != account_id or not member["Arn"].startswith("arn:aws:"):
        raise InventoryError("The member profile does not resolve to the requested AWS account.")

    # Discover the member account's enabled Regions. A single-Region inventory can hide resources.
    regions = aws(
        member_profile, region, "ec2", "describe-regions",
        "--all-regions", "--query", "Regions",
    )
    enabled = sorted(row["RegionName"] for row in regions
                     if row["OptInStatus"] in {"opt-in-not-required", "opted-in"})
    if not enabled:
        raise InventoryError("No enabled Regions were returned for the member account.")

    regional = {name: scan(member_profile, name, REGIONAL) for name in enabled}
    global_resources = scan(member_profile, region, GLOBAL)
    all_results = [*regional.values(), global_resources]
    complete = all(entry["status"] == "ok" for area in all_results for entry in area.values())

    # Only report an OU stability result if the organization profile checked it twice.
    parent_stable = None
    if organization_profile:
        ending_parents = aws(
            organization_profile, region, "organizations", "list-parents", "--child-id", account_id
        )["Parents"]
        parent_stable = parents == ending_parents
    return {
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "organization_id": organization_id,
        "management_account_id": organization["MasterAccountId"],
        "account_id": member["Account"],
        "account_name": account.get("Name"),
        "account_state": account.get("State"),
        "parent_id": parents[0]["Id"] if parents else None,
        "parent_stable": parent_stable,
        "delegated_administrator": is_delegated_admin,
        "delegated_services": (
            [service["ServicePrincipal"] for service in delegated] if delegated is not None else None
        ),
        "callers": {"organization": org_caller["Arn"] if org_caller else None, "member": member["Arn"]},
        "collection_complete": complete,
        "regions": regional,
        "global_resources": global_resources,
    }


def account_id(value):
    if not re.fullmatch(r"[0-9]{12}", value):
        raise argparse.ArgumentTypeError("Use a 12-digit AWS account ID.")
    return value


def organization_id(value):
    if not re.fullmatch(r"o-[a-z0-9]{10,32}", value):
        raise argparse.ArgumentTypeError("Use the AWS Organizations ID beginning with o-.")
    return value


def ticket_id(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise argparse.ArgumentTypeError("Use a ticket reference such as SR-12345.")
    return value


def write_report(path, report):
    """Create owner-only evidence without overwriting a previous run."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


def write_job_summary(path, report, complete):
    """Show the Freshservice handoff without copying AWS resource details to the job page."""
    results = [*report["regions"].values(), report["global_resources"]]
    failed_reads = sum(entry["status"] != "ok"
                       for result in results for entry in result.values())
    # A null value means the operator should verify the OU in Freshservice.
    parent_status = {
        True: "Unchanged",
        False: "Changed during inventory",
        None: "Not checked — verify separately in Organizations",
    }[report["parent_stable"]]
    result = "Complete (scoped inventory)" if complete else "Incomplete — review required"
    lines = [
        "## Freshservice inventory handoff",
        "",
        f"- Ticket: `{report.get('ticket_id', 'unspecified')}`",
        f"- Verified account: `{report['account_id']}`",
        f"- Result: {result}",
        f"- Regions scanned: {len(report['regions'])}",
        f"- Failed reads: {failed_reads}",
        f"- Parent OU: {parent_status}",
        "",
        "Link this workflow run in the ticket and attach the approved copy of `inventory.json`.",
        "Investigate any failed reads or parent changes before relying on the report.",
        "",
    ]
    # GitHub creates a summary file for each step. Append the operator handoff.
    with path.open("a", encoding="utf-8") as summary:
        summary.write("\n".join(lines))


def main(argv=None):
    # GitHub and an operator's local AWS SSO session use the same entry point.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", type=account_id, required=True)
    parser.add_argument("--ticket-id", type=ticket_id, help="Freshservice reference for the report.")
    parser.add_argument("--organization-id", type=organization_id, required=True)
    parser.add_argument(
        "--organization-profile",
        help="Optional Organizations read profile for OU, account state, and delegation details.",
    )
    parser.add_argument("--member-profile", required=True)
    parser.add_argument("--region", default="us-east-1", help="Bootstrap AWS CLI Region.")
    parser.add_argument("--output", type=Path, required=True, help="Path to a new JSON file.")
    parser.add_argument("--summary", type=Path, help="Append the ticket handoff to a Markdown file.")
    args = parser.parse_args(argv)

    try:
        report = collect(args.account_id, args.organization_id, args.organization_profile,
                         args.member_profile, args.region)
        if args.ticket_id is not None:
            # Record the reference as evidence. Freshservice owns the ticket and approvals.
            report["ticket_id"] = args.ticket_id
        write_report(args.output, report)
        complete = report["collection_complete"] and report["parent_stable"] is not False
        if args.summary is not None:
            write_job_summary(args.summary, report, complete)
    except (InventoryError, OSError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"{'Complete' if complete else 'Incomplete inventory'}: {args.output}")
    return 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main())
