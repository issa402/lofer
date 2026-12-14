"""Turn the inventory JSON into a review checklist using local files only."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

from inventory import account_id, markdown_value, write_report


# The resource API determines the possible path. The data owner decides what to keep.
PATHS = {
    "s3_buckets": ("S3 objects", "Confirm owner, prefixes, versions, storage classes and legal holds. "
                   "Copy the approved data into a bucket owned by the retention account."),
    "ebs_volumes": ("Live EBS volumes", "Check the latest recovery point against the write cutoff. "
                    "Create a final snapshot only where the current data must survive."),
    "backup_recovery_points": ("Other AWS Backup points", "Review the source resource and vault policy. "
                               "Use AWS Backup cross-account copy for approved, supported recovery points."),
    "amis": ("EC2 machine images", "Check block-device snapshot dependencies. If a bootable image is required, "
             "plan an AMI copy or recreate it from approved retained snapshots and test launch."),
    "ec2_instances": ("EC2 instances", "Record shutdown and write cutoff. Confirm whether application data, "
                      "boot configuration, or instance-store data requires a separate recovery path."),
    "log_groups": ("Log groups", "Check retention requirements and the organization archive first. "
                   "Export approved date ranges or link an existing retained copy."),
    "route53_zones": ("Route 53 zones", "Record needed configuration and confirm who owns the live DNS dependencies."),
    "lambda": ("Lambda functions", "Locate the deployment repository and required configuration. "
               "Handle secrets through the approved secret migration path."),
    "kms_keys": ("KMS keys", "Identify retained data that still needs each key. Verify destination-owned keys "
                 "can decrypt the copies before retiring any source key."),
    "vpc_endpoints": ("VPC endpoints", "Send the endpoint and dependencies to the network owner for an approved change."),
    "transit_gateways": ("Transit Gateways", "Confirm gateway ownership and the hub-side dependency plan."),
    "tgw_attachments": ("Transit Gateway attachments", "Send the attachment and gateway IDs to the hub owner. "
                        "Confirm routes and other consumers before cleanup."),
}

# Match a native snapshot ID or its full EC2 ARN. Dates and source volume IDs alone do not prove a match.
SNAPSHOT_ID = re.compile(
    r"(?:arn:aws:ec2:(?P<region>[a-z0-9-]+):(?:[0-9]{12})?:snapshot/)?(?P<id>snap-[0-9a-f]+)"
)


def snapshot_review(candidates, matching_points):
    """Group by reported volume and expose exact Backup and visible AMI references."""
    groups = defaultdict(list)
    amis = defaultdict(list)
    for region, image in candidates["amis"]:
        for snapshot_id in image.get("snapshots") or []:
            amis[region, snapshot_id].append(image["id"])
    for region, snapshot in candidates["ebs_snapshots"]:
        groups[region, snapshot.get("volume")].append(snapshot)
    if not groups:
        return []

    lines = ["", "### EBS snapshot review", "",
             "Equal volume sizes or dates cannot establish equal data. Reported volume IDs on copied "
             "snapshots can be arbitrary. Treat this grouping as a way to shortlist pairs.",
             "Volume GiB is capacity. Full snapshot GiB is the size of all blocks written in the "
             "recovery point. AWS bills standard snapshot storage incrementally.",
             "Review retention and AMI dependencies before selecting any points for disposal."]
    for (region, volume), snapshots in groups.items():
        label = volume or "No reported volume ID"
        lines.extend(["", f"#### {markdown_value(region)} / {markdown_value(label)} ({len(snapshots)} points)", "",
                      "| Snapshot | Started (UTC) | Volume GiB | Full snapshot GiB | Tier | AWS Backup entry | Visible AMIs |",
                      "| --- | --- | ---: | ---: | --- | --- | --- |"])
        for item in sorted(snapshots, key=lambda row: row.get("started") or "", reverse=True):
            snapshot_id = item["id"]
            size = item.get("full_snapshot_bytes")
            cells = (
                snapshot_id, item.get("started") or "—", item.get("volume_gib", "—"),
                f"{size / (1024 ** 3):,.2f}" if size is not None else "—",
                item.get("tier") or "—", ", ".join(matching_points.get((region, snapshot_id), ())) or "—",
                ", ".join(amis.get((region, snapshot_id), ())) or "—",
            )
            lines.append("| " + " | ".join(map(markdown_value, cells)) + " |")
    return lines


def build_plan(report, destination):
    """Group visible items and link a Backup recovery point to an exact native snapshot."""
    source = report["account_id"]
    if not re.fullmatch(r"[0-9]{12}", source) or source == destination:
        raise ValueError("Use a valid source account and a different retention account.")

    # A successful check produces candidates. A failed check becomes a coverage item.
    candidates = defaultdict(list)
    gaps = []
    areas = {"global": report["global_resources"], **report["regions"]}
    for region, checks in areas.items():
        for check, reply in checks.items():
            if reply["status"] != "ok":
                gaps.append(f"{region} / {check}")
                continue
            kind = check.split("/", 1)[0]  # Vault recovery-point reads use a per-vault check name.
            for resource in reply["resources"]:
                item = resource if isinstance(resource, dict) else {"id": resource}
                candidates[kind].append((region, item))

    # Index by both Region and ID. Keep the native resource and the Backup evidence in the same row.
    snapshots = {(region, item["id"]) for region, item in candidates["ebs_snapshots"]}
    matching_points = defaultdict(list)
    other_points = []
    for region, point in candidates["backup_recovery_points"]:
        match = SNAPSHOT_ID.fullmatch(point["id"]) if point.get("type") == "EBS" else None
        if match and match["region"] in (None, region) and (region, match["id"]) in snapshots:
            matching_points[region, match["id"]].append(point["id"])
        else:
            other_points.append((region, point))
    candidates["backup_recovery_points"] = other_points

    lines = [
        "# AWS account retirement retention plan",
        "",
        f"- Ticket: {markdown_value(report.get('ticket_id', 'unspecified'))}",
        f"- Source account: `{source}`",
        f"- Retention account to verify: `{destination}`",
        f"- Inventory timestamp: {markdown_value(report['collected_at'])}",
        f"- Regions scanned: {len(report['regions'])} of {len(report['enabled_regions'])}",
        "",
        "## Coverage to resolve",
        "",
        "Review each candidate in the ticket. Record the owner, approved keep or dispose decision, "
        "destination and key, retention date, and restore result where applicable.",
    ]
    omitted = report["unscanned_regions"]
    if omitted:
        lines.append("- Enabled Regions omitted · " + ", ".join(map(markdown_value, omitted)))
    for gap in gaps:
        lines.append(f"- Failed read · {markdown_value(gap)}")
    if not report["collection_complete"]:
        lines.append("- Resource inventory is incomplete.")
    billing = report["billing"]
    billed_gaps = billing["regions_needing_follow_up"]
    if billed_gaps:
        lines.append("- Billed Regions with missing or failed live reads · "
                     + ", ".join(map(markdown_value, billed_gaps)))
    if billing["status"] != "ok":
        lines.append(f"- Billing evidence · {markdown_value(billing['status'])}. Follow up with Finance.")
    if report["parent_stable"] is not True:
        lines.append("- Verify source parent OU and account state with the Organizations owner.")

    lines.extend(["", "## Candidates for owner review", "",
                  f"Matched AWS Backup EBS entries · {sum(map(len, matching_points.values()))}. "
                  "They appear alongside the corresponding EBS snapshot IDs below."])
    lines.extend(snapshot_review(candidates, matching_points))
    for kind, resources in candidates.items():
        if not resources or kind == "ebs_snapshots":
            continue
        title, instruction = PATHS.get(kind, (kind.replace("_", " ").title(),
                                              "Ask the service owner whether to retain data, export configuration, or retire it."))
        lines.extend(["", f"### {markdown_value(title)} ({len(resources)})", "", instruction, "",
                      "| Region | Resource | Inventory context |",
                      "| --- | --- | --- |"])
        for region, item in resources:
            # IDs and selected metadata come from the private JSON. No object data or credentials are read.
            context = [f"{key}={value}" for key, value in item.items()
                       if key != "id" and value is not None]
            cells = (item.get("region") or region, item["id"], " · ".join(context))
            lines.append("| " + " | ".join(map(markdown_value, cells)) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    # argparse validates the retention account ID before opening the inventory.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path, help="Existing inventory.py JSON report.")
    parser.add_argument("--destination-account", required=True, type=account_id)
    parser.add_argument("--output", required=True, type=Path, help="New Markdown path in a private folder.")
    args = parser.parse_args(argv)
    if args.output.suffix.lower() != ".md":
        parser.error("--output must end in .md.")
    try:
        report = json.loads(args.inventory.read_text(encoding="utf-8"))
        # The shared writer makes a new owner-only file and refuses to replace existing evidence.
        write_report(args.output, build_plan(report, args.destination_account))
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        print(f"Could not write retention plan: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote owner review plan to {args.output}")
    return 0


# Importing the planner for tests leaves the CLI idle.
if __name__ == "__main__":
    sys.exit(main())
