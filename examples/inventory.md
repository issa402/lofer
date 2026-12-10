> Fictional example report.

# AWS account retirement inventory

- Result: **Incomplete inventory**
- Account: **000000000002**
- Ticket: SR-12345
- Collected at: 2027-02-10T15:00:00+00:00
- Enabled Regions scanned: 1 of 2

## Billed usage

**Ok** · UnblendedCost from 2027-01-01 through 2027-02-01 (end date excluded, UTC).

Costs can include deleted resources, shared services, delayed charges, and adjustments.
Each table groups the same bill differently. Compare them separately.

### Service and usage type

| Service | Usage type | Amount | Unit | Estimated |
| --- | --- | ---: | --- | --- |
| Amazon Elastic Compute Cloud - Compute | USE1-EBS:VolumeUsage.gp3 | 5.80 | USD | No |
| Amazon Virtual Private Cloud | USE1-VpcEndpoint-Hours | 3.00 | USD | No |
| Amazon Virtual Private Cloud | USW2-TransitGateway-Hours | 2.50 | USD | No |

### Service and region

| Service | Region | Amount | Unit | Estimated |
| --- | --- | ---: | --- | --- |
| Amazon Elastic Compute Cloud - Compute | us-east-1 | 5.80 | USD | No |
| Amazon Virtual Private Cloud | us-east-1 | 3.00 | USD | No |
| Amazon Virtual Private Cloud | us-west-2 | 2.50 | USD | No |

## Coverage and follow-up

- Enabled Regions omitted: us-west-2
- Billed Regions with missing or failed live reads: us-east-1, us-west-2
- Failed resource reads: 1
  - **tgw_attachments** in us-east-1. Example error · <code>AccessDenied (fictional example)</code>

## Current resource inventory

A zero count means a successful read found no matching resources. Review each paid usage type and identify its owner or record why it has no live resource match.
Get cross-account dependency and restore evidence from the teams that own the hub, shared VPCs, and backup service.

### Global

- **s3 buckets** · 1
  - <code>example-retirement-bucket</code> · region=us-east-1

### us-east-1

- **ebs volumes** · 1
  - <code>vol-0deadbeef00000001</code> · state=available, gib=100, type=gp3, encrypted=True, instances=[]
- **ebs snapshots** · 1
  - <code>snap-0deadbeef00000001</code> · volume=vol-0deadbeef00000001, tier=standard, state=completed, encrypted=True
- **vpc endpoints** · 1
  - <code>vpce-0deadbeef00000001</code> · type=Interface, service=com.amazonaws.us-east-1.logs, state=available
- **transit gateways** · 1
  - <code>tgw-0deadbeef00000001</code> · owner=000000000002, state=available
- **tgw attachments** · Read failed
- Successful checks with zero results · rds instances
