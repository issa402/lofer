"""Collect read-only AWS inventory and write evidence for a Freshservice ticket."""

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
import sys


# Each tuple names a fixed read operation, a JMESPath projection, and any
# operation-specific arguments. Keep storage, ownership, and dependency metadata.
REGIONAL = {
    "ebs_volumes": ("ec2", "describe-volumes",
                    "Volumes[].{id:VolumeId,state:State,gib:Size,type:VolumeType,az:AvailabilityZone,"
                    "iops:Iops,throughput:Throughput,encrypted:Encrypted,kms_key:KmsKeyId,"
                    "snapshot:SnapshotId,instances:Attachments[].InstanceId}"),
    "ebs_snapshots": ("ec2", "describe-snapshots",
                      "Snapshots[].{id:SnapshotId,volume:VolumeId,volume_gib:VolumeSize,state:State,"
                      "tier:StorageTier,encrypted:Encrypted,kms_key:KmsKeyId,started:StartTime,"
                      "full_snapshot_bytes:FullSnapshotSizeInBytes}",
                      "--owner-ids", "self"),
    "amis": ("ec2", "describe-images",
             "Images[].{id:ImageId,state:State,created:CreationDate,snapshots:BlockDeviceMappings[].Ebs.SnapshotId}",
             "--owners", "self"),
    "vpc_endpoints": ("ec2", "describe-vpc-endpoints",
                      "VpcEndpoints[].{id:VpcEndpointId,type:VpcEndpointType,service:ServiceName,"
                      "state:State,vpc:VpcId,subnets:SubnetIds,interfaces:NetworkInterfaceIds,route_tables:RouteTableIds}"),
    "transit_gateways": ("ec2", "describe-transit-gateways",
                         "TransitGateways[].{id:TransitGatewayId,owner:OwnerId,state:State}"),
    "tgw_attachments": ("ec2", "describe-transit-gateway-attachments",
                        "TransitGatewayAttachments[].{id:TransitGatewayAttachmentId,tgw:TransitGatewayId,"
                        "tgw_owner:TransitGatewayOwnerId,owner:ResourceOwnerId,resource:ResourceId,"
                        "type:ResourceType,state:State,route_table:Association.TransitGatewayRouteTableId}"),
    "tgw_route_tables": ("ec2", "describe-transit-gateway-route-tables",
                         "TransitGatewayRouteTables[].{id:TransitGatewayRouteTableId,tgw:TransitGatewayId,state:State}"),
    "vpcs": ("ec2", "describe-vpcs", "Vpcs[].{id:VpcId,owner:OwnerId,state:State}"),
    "subnets": ("ec2", "describe-subnets", "Subnets[].{id:SubnetId,vpc:VpcId,owner:OwnerId,az:AvailabilityZone}"),
    "route_tables": ("ec2", "describe-route-tables", "RouteTables[].{id:RouteTableId,vpc:VpcId}"),
    "network_interfaces": ("ec2", "describe-network-interfaces",
                           "NetworkInterfaces[].{id:NetworkInterfaceId,vpc:VpcId,subnet:SubnetId,"
                           "type:InterfaceType,requester_managed:RequesterManaged,state:Status}"),
    "vpc_endpoint_services": ("ec2", "describe-vpc-endpoint-service-configurations",
                              "ServiceConfigurations[].{id:ServiceId,state:ServiceState}"),
    "flow_logs": ("ec2", "describe-flow-logs",
                  "FlowLogs[].{id:FlowLogId,source:ResourceId,destination:LogDestination,state:FlowLogStatus}"),
    "ec2_instances": ("ec2", "describe-instances",
                      "Reservations[].Instances[].{id:InstanceId,type:InstanceType,state:State.Name,vpc:VpcId}"),
    "nat_gateways": ("ec2", "describe-nat-gateways", "NatGateways[].{id:NatGatewayId,state:State,vpc:VpcId,subnet:SubnetId}"),
    "elastic_ips": ("ec2", "describe-addresses", "Addresses[].{id:AllocationId,association:AssociationId,interface:NetworkInterfaceId}"),
    "vpc_peering": ("ec2", "describe-vpc-peering-connections", "VpcPeeringConnections[].VpcPeeringConnectionId"),
    "direct_connect_connections": ("directconnect", "describe-connections", "connections[].connectionId"),
    "vpn_connections": ("ec2", "describe-vpn-connections", "VpnConnections[].VpnConnectionId"),
    "load_balancers": ("elbv2", "describe-load-balancers", "LoadBalancers[].{id:LoadBalancerArn,type:Type,vpc:VpcId}"),
    "classic_load_balancers": ("elb", "describe-load-balancers", "LoadBalancerDescriptions[].{id:LoadBalancerName,vpc:VPCId}"),
    "network_firewalls": ("network-firewall", "list-firewalls", "Firewalls[].FirewallArn"),
    "rds_instances": ("rds", "describe-db-instances",
                      "DBInstances[].{id:DBInstanceIdentifier,engine:Engine,state:DBInstanceStatus,allocated_gib:AllocatedStorage}"),
    "rds_clusters": ("rds", "describe-db-clusters", "DBClusters[].{id:DBClusterIdentifier,engine:Engine,state:Status}"),
    "rds_snapshots": ("rds", "describe-db-snapshots",
                      "DBSnapshots[].{id:DBSnapshotIdentifier,source:DBInstanceIdentifier,type:SnapshotType,"
                      "gib:AllocatedStorage,state:Status}"),
    "rds_cluster_snapshots": ("rds", "describe-db-cluster-snapshots",
                              "DBClusterSnapshots[].{id:DBClusterSnapshotIdentifier,source:DBClusterIdentifier,"
                              "type:SnapshotType,state:Status}"),
    "backup_vaults": ("backup", "list-backup-vaults",
                      "BackupVaultList[].{id:BackupVaultName,arn:BackupVaultArn,recovery_points:NumberOfRecoveryPoints,locked:Locked}"),
    "efs_file_systems": ("efs", "describe-file-systems",
                         "FileSystems[].{id:FileSystemId,bytes:SizeInBytes.Value,state:LifeCycleState}"),
    "fsx_file_systems": ("fsx", "describe-file-systems",
                         "FileSystems[].{id:FileSystemId,gib:StorageCapacity,state:Lifecycle}"),
    "fsx_backups": ("fsx", "describe-backups",
                    "Backups[].{id:BackupId,source:FileSystem.FileSystemId,state:Lifecycle,type:Type}"),
    "dynamodb_tables": ("dynamodb", "list-tables", "TableNames"),
    "dynamodb_backups": ("dynamodb", "list-backups",
                         "BackupSummaries[].{id:BackupArn,source:TableName,bytes:BackupSizeBytes,state:BackupStatus}"),
    "log_groups": ("logs", "describe-log-groups",
                   "logGroups[].{id:logGroupName,bytes:storedBytes,retention_days:retentionInDays}"),
    "eks": ("eks", "list-clusters", "clusters"),
    "ecs": ("ecs", "list-clusters", "clusterArns"),
    "ecr_repositories": ("ecr", "describe-repositories", "repositories[].repositoryName"),
    "lambda": ("lambda", "list-functions", "Functions[].{id:FunctionName,modified:LastModified}"),
    "redshift": ("redshift", "describe-clusters", "Clusters[].ClusterIdentifier"),
    "redshift_snapshots": ("redshift", "describe-cluster-snapshots",
                          "Snapshots[].{id:SnapshotIdentifier,source:ClusterIdentifier,type:SnapshotType,state:Status}"),
    "opensearch": ("opensearch", "list-domain-names", "DomainNames[].DomainName"),
    "transfer_servers": ("transfer", "list-servers", "Servers[].{id:ServerId,type:EndpointType,state:State}"),
    "kms_keys": ("kms", "list-keys", "Keys[].{id:KeyId,arn:KeyArn}"),
}
GLOBAL = {
    # ListBuckets covers general-purpose buckets. A current CLI can also return their Regions.
    "s3_buckets": ("s3api", "list-buckets", "Buckets[].{id:Name,region:BucketRegion,created:CreationDate}"),
    "route53_zones": ("route53", "list-hosted-zones", "HostedZones[].Id"),
    "cloudfront_distributions": ("cloudfront", "list-distributions", "not_null(DistributionList.Items[].Id, `[]`)"),
}


class InventoryError(Exception):
    """Report a failed identity check or AWS read to the CLI boundary."""


def aws(profile, region, service, operation, *arguments, attempts=None):
    """Use CLI pagination and JSON. Pass argument tokens directly to the subprocess."""
    command = [
        "aws", f"--region={region}", "--output=json",
        "--no-cli-pager", "--no-cli-auto-prompt", service, operation, *arguments,
    ]
    if profile:
        command.insert(1, f"--profile={profile}")
    try:
        # Some write APIs lack an idempotency token. Their callers can disable automatic retries.
        env = {**os.environ, "AWS_MAX_ATTEMPTS": str(attempts)} if attempts else None
        completed = subprocess.run(command, capture_output=True, text=True, timeout=90, env=env)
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
    for name, (service, operation, query, *arguments) in operations.items():
        try:
            resources = aws(profile, region, service, operation, *arguments, "--query", query)
            if not isinstance(resources, list):
                raise InventoryError(f"{service} {operation}: expected a resource list")
            results[name] = {"status": "ok", "resources": resources}
        except InventoryError as exc:
            results[name] = {"status": "error", "error": str(exc)}
    return results


def scan_region(profile, region):
    """List recovery points in each visible AWS Backup vault, including copied points."""
    results = scan(profile, region, REGIONAL)
    vaults = results.get("backup_vaults", {})
    if vaults.get("status") == "ok":
        operations = {
            f"backup_recovery_points/{vault['id']}": (
                "backup", "list-recovery-points-by-backup-vault",
                "RecoveryPoints[].{id:RecoveryPointArn,source:ResourceArn,type:ResourceType,"
                "state:Status,bytes:BackupSizeInBytes,vault:BackupVaultName,created:CreationDate}",
                "--backup-vault-name", vault["id"],
            )
            for vault in vaults["resources"]
        }
        if operations:
            results.update(scan(profile, region, operations))
    return results


def cost_view(profile, account, start, end, dimension):
    """Read one account-filtered Cost Explorer view, paging with the original request."""
    arguments = [
        "--time-period", f"Start={start},End={end}", "--granularity", "MONTHLY",
        "--metrics", "UnblendedCost",
        "--filter", json.dumps({"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [account]}}),
        "--group-by", "Type=DIMENSION,Key=SERVICE", f"Type=DIMENSION,Key={dimension}",
        "--no-paginate",
    ]
    totals = {}
    token = None
    seen_tokens = set()
    while True:
        page_args = ["--next-page-token", token] if token else []
        page = aws(profile, "us-east-1", "ce", "get-cost-and-usage", *arguments, *page_args)
        for period in page["ResultsByTime"]:
            for group in period.get("Groups", []):
                service, usage = group["Keys"]
                cost = group["Metrics"]["UnblendedCost"]
                key = (service, usage, cost["Unit"])
                total, estimated = totals.get(key, (Decimal(0), False))
                amount = Decimal(cost["Amount"])
                if not amount.is_finite():
                    raise InventoryError("Cost Explorer returned a non-finite amount.")
                totals[key] = (total + amount, estimated or period.get("Estimated", True))
        token = page.get("NextPageToken")
        if not token:
            break
        if token in seen_tokens:
            raise InventoryError("Cost Explorer returned a repeated pagination token.")
        seen_tokens.add(token)

    # Keep dimensions, currency, adjustments, and precision in the JSON.
    return [
        {"service": service, dimension.lower(): value, "unit": unit,
         "amount": str(amount), "estimated": estimated}
        for (service, value, unit), (amount, estimated) in sorted(
            totals.items(), key=lambda item: (-abs(item[1][0]), item[0])
        )
    ]


def read_costs(profile, account, start, end, skip):
    """A missing or denied billing view stays distinguishable from zero billed usage."""
    result = {"status": "skipped" if skip else "ok", "start": str(start),
              "end_exclusive": str(end), "metric": "UnblendedCost", "views": {}}
    if not skip:
        for dimension in ("USAGE_TYPE", "REGION"):
            try:
                rows = cost_view(profile, account, start, end, dimension)
                result["views"][dimension.lower()] = {"status": "ok", "rows": rows}
            except (InventoryError, KeyError, ValueError, TypeError, InvalidOperation) as exc:
                result["status"] = "incomplete"
                result["views"][dimension.lower()] = {"status": "error", "error": str(exc)}
    return result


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


def collect(account_id, organization_id, organization_profile, member_profile, region, *,
            requested_regions=None, billing_profile=None, cost_start=None, cost_end=None,
            skip_cost=False):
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

    scanned = sorted(set(requested_regions or enabled))
    invalid = sorted(set(scanned) - set(enabled))
    if invalid:
        raise InventoryError(f"Requested Regions are unavailable or disabled: {', '.join(invalid)}.")
    omitted = sorted(set(enabled) - set(scanned))
    regional = {name: scan_region(member_profile, name) for name in scanned}
    global_resources = scan(member_profile, region, GLOBAL)
    all_results = [*regional.values(), global_resources]
    complete = not omitted and all(
        entry["status"] == "ok" for area in all_results for entry in area.values()
    )
    cost_end = cost_end or datetime.now(timezone.utc).date()
    cost_start = cost_start or cost_end - timedelta(days=30)
    billing = read_costs(billing_profile or member_profile, account_id, cost_start, cost_end, skip_cost)
    # A bill can reference a disabled/omitted Region or a Region with blocked reads.
    # Retain AWS's original Region labels in the billing breakdown, including global rows.
    billing["regions_needing_follow_up"] = sorted({
        row["region"] for row in billing["views"].get("region", {}).get("rows", [])
        if Decimal(row["amount"]) != 0 and re.fullmatch(r"[a-z]{2}(?:-[a-z0-9]+)+-\d+", row["region"])
        and (row["region"] not in regional
             or any(entry["status"] != "ok" for entry in regional[row["region"]].values()))
    })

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
        "enabled_regions": enabled,
        "unscanned_regions": omitted,
        "regions": regional,
        "global_resources": global_resources,
        "billing": billing,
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


def write_report(path, contents):
    """Create owner-only evidence without overwriting a previous run."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                   "w", encoding="utf-8") as output:
        output.write(contents)


def markdown_value(value):
    """Keep AWS-supplied names and errors from breaking report formatting."""
    return escape(str(value)).replace("|", "&#124;").replace("\n", " ").replace("\r", " ")


def human_report(report, complete):
    """Show the bill, collection gaps, and live resource details in ticket-ready order."""
    billing = report["billing"]
    result = "Scoped inventory collected" if complete else "Incomplete inventory"
    lines = [
        "# AWS account retirement inventory",
        "",
        f"- Result: **{result}**",
        f"- Account: **{report['account_id']}**",
        f"- Ticket: {markdown_value(report.get('ticket_id', 'unspecified'))}",
        f"- Collected at: {report['collected_at']}",
        f"- Enabled Regions scanned: {len(report['regions'])} of {len(report['enabled_regions'])}",
        "",
        "## Billed usage",
        "",
        f"**{billing['status'].title()}** · {billing['metric']} from {billing['start']} through "
        f"{billing['end_exclusive']} (end date excluded, UTC).",
        "",
        "Costs can include deleted resources, shared services, delayed charges, and adjustments.",
        "Each table groups the same bill differently. Compare them separately.",
    ]
    if billing["status"] == "skipped":
        lines.extend(["", "Cost Explorer was skipped. Collect billing evidence before retirement."])
    for name, label in (("usage_type", "Usage type"), ("region", "Region")):
        view = billing["views"].get(name)
        if view is None:
            continue
        lines.extend(["", f"### Service and {label.lower()}", ""])
        if view["status"] != "ok":
            lines.append(f"Billing read failed. {markdown_value(view['error'])}")
            continue
        if not view["rows"]:
            lines.append("Cost Explorer returned no rows for this view and date range.")
            continue
        lines.extend([f"| Service | {label} | Amount | Unit | Estimated |", "| --- | --- | ---: | --- | --- |"])
        for row in view["rows"]:
            cells = [row["service"], row[name], row["amount"], row["unit"], "Yes" if row["estimated"] else "No"]
            lines.append("| " + " | ".join(map(markdown_value, cells)) + " |")

    lines.extend(["", "## Coverage and follow-up", ""])
    if report["unscanned_regions"]:
        lines.append("- Enabled Regions omitted: " + ", ".join(report["unscanned_regions"]))
    if billing["regions_needing_follow_up"]:
        lines.append("- Billed Regions with missing or failed live reads: "
                     + ", ".join(billing["regions_needing_follow_up"]))
    if report["parent_stable"] is None:
        lines.append("- Verify the OU and account state separately in AWS Organizations.")
    elif not report["parent_stable"]:
        lines.append("- The parent OU changed during collection.")

    areas = {"Global": report["global_resources"], **report["regions"]}
    failed = {}
    for area, checks in areas.items():
        for name, entry in checks.items():
            if entry["status"] != "ok":
                error = failed.setdefault(name, {"areas": [], "example": entry["error"]})
                error["areas"].append(area)
    lines.append(f"- Failed resource reads: {sum(len(item['areas']) for item in failed.values())}")
    for name, issue in failed.items():
        lines.append(f"  - **{markdown_value(name)}** in {', '.join(issue['areas'])}. "
                     f"Example error · <code>{markdown_value(issue['example'])}</code>")
    lines.extend([
        "",
        "## Current resource inventory",
        "",
        "A zero count means a successful read found no matching resources. Review each paid "
        "usage type and identify its owner or record why it has no live resource match.",
        "Get cross-account dependency and restore evidence from the teams that own the hub, "
        "shared VPCs, and backup service.",
    ])
    for area, checks in areas.items():
        lines.extend(["", f"### {area}", ""])
        empty_checks = []
        for name, entry in checks.items():
            title = markdown_value(name.replace("_", " "))
            if entry["status"] != "ok":
                lines.append(f"- **{title}** · Read failed")
                continue
            if not entry["resources"]:
                empty_checks.append(title)
                continue
            lines.append(f"- **{title}** · {len(entry['resources'])}")
            for item in entry["resources"]:
                if isinstance(item, dict):
                    details = ", ".join(
                        f"{key}={json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value}"
                        for key, value in item.items() if key != "id" and value is not None
                    )
                    line = f"  - <code>{markdown_value(item.get('id'))}</code>"
                    lines.append(line + (f" · {markdown_value(details)}" if details else ""))
                else:
                    lines.append(f"  - <code>{markdown_value(item)}</code>")
        if empty_checks:
            lines.append("- Successful checks with zero results · " + ", ".join(empty_checks))
    return "\n".join(lines) + "\n"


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
        f"- Billing evidence: {report['billing']['status']}",
        f"- Parent OU: {parent_status}",
        "",
        "Link this workflow run in the ticket and attach the approved inventory Markdown and JSON.",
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
    parser.add_argument("--member-profile", help="Member read profile. Defaults to the AWS CLI credential chain.")
    parser.add_argument("--region", default="us-east-1", help="Bootstrap AWS CLI Region.")
    parser.add_argument("--regions", nargs="+", metavar="REGION",
                        help="Scan only these enabled Regions. Other enabled Regions are recorded as gaps.")
    parser.add_argument("--billing-profile", help="Cost Explorer read profile. Defaults to the member session.")
    parser.add_argument("--cost-start", type=date.fromisoformat, help="Billing start date, inclusive (YYYY-MM-DD).")
    parser.add_argument("--cost-end", type=date.fromisoformat, help="Billing end date, exclusive (YYYY-MM-DD UTC).")
    parser.add_argument("--skip-cost-explorer", action="store_true", help="Skip billing during an inventory-only test.")
    parser.add_argument("--output", type=Path, required=True, help="Path to a new JSON file.")
    parser.add_argument("--summary", type=Path, help="Append the ticket handoff to a Markdown file.")
    args = parser.parse_args(argv)
    today = datetime.now(timezone.utc).date()
    cost_end = args.cost_end or today
    cost_start = args.cost_start or cost_end - timedelta(days=30)
    if not date(2017, 1, 1) <= cost_start < cost_end <= today:
        parser.error("Use a billing date range with start before end and end on or before today (UTC).")
    if args.output.suffix.lower() != ".json":
        parser.error("--output must end in .json.")
    markdown_path = args.output.with_suffix(".md")
    if args.summary and args.summary.resolve() in {args.output.resolve(), markdown_path.resolve()}:
        parser.error("--summary must differ from the two evidence files.")

    try:
        if not args.output.parent.is_dir():
            raise InventoryError(f"Create the output directory first: {args.output.parent}.")
        for path in (args.output, markdown_path):
            if path.exists() or path.is_symlink():
                raise InventoryError(f"Evidence already exists at {path}. Use a different output path.")
        report = collect(args.account_id, args.organization_id, args.organization_profile,
                         args.member_profile, args.region, requested_regions=args.regions,
                         billing_profile=args.billing_profile, cost_start=cost_start,
                         cost_end=cost_end, skip_cost=args.skip_cost_explorer)
        if args.ticket_id is not None:
            # Record the reference as evidence. Freshservice owns the ticket and approvals.
            report["ticket_id"] = args.ticket_id
        complete = (report["collection_complete"] and report["parent_stable"] is not False
                    and report["billing"]["status"] == "ok"
                    and not report["billing"]["regions_needing_follow_up"])
        markdown = human_report(report, complete)
        write_report(args.output, json.dumps(report, indent=2) + "\n")
        write_report(markdown_path, markdown)
        if args.summary is not None:
            write_job_summary(args.summary, report, complete)
    except (InventoryError, OSError, KeyError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"{'Scoped inventory collected' if complete else 'Incomplete inventory'}: {args.output} and {markdown_path}")
    return 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main())
