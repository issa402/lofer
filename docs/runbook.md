# AWS account retirement and closure

**Draft for the retirement process review.** Proposed owner is SysOps Engineering. The platform, security, networking, and finance owners should confirm change policy and evidence storage. The proposed quarantine durations are 30 days for sandbox, development, and test and 90 for production. The AWS post-closure period starts later.

For a manager-ready explanation and step-by-step pilot, start with the [retirement walkthrough](retirement-walkthrough.md).

## Who does what and where the evidence goes

| Work | Owner | Record in Freshservice |
| --- | --- | --- |
| Collect inventory | SysOps ticket assignee starts GitHub Actions. The job uploads the Markdown and JSON reports as an Actions artifact. | The assignee attaches the report or links an approved retained copy, and records the GitHub run. |
| Save required backups and logs | Application/data owners and the backup or log archive team, according to who owns the data and destination. | Snapshot or backup IDs, archive destination, retention date, and restore or access test evidence. Store actual data and snapshots in the approved AWS retention location. |
| Retire shared network dependencies | The hub/network team handles the routes, shares, DNS, and attachments it owns. The spoke owner handles its side. Terraform-managed changes go through the owning repository. | Dependency disposition, responsible team, linked change or PR, and verification. Review other spokes before removing anything shared. |
| Move to your quarantine OU | Operator using an authorized role in the Organizations management account. | Source and destination OU IDs, verified parent after the move, timestamp, and applicable Control Tower checks. |
| Offboard AFT and handle closure | AFT and Control Tower owners handle offboarding. The authorized Organizations operator performs final closure. | Request and pipeline evidence where applicable, approved change, and the resulting Organizations state. |

The current inventory workflow uploads evidence to GitHub. The assignee records it in Freshservice. Snapshot creation, shared-network cleanup, the OU move, and closure are operator work in this version.

## 1. Intake and identity

- Open or use the Freshservice retirement ticket and link the inventory workflow run and approved evidence location there. Follow your existing Freshservice approvals. [GitHub inventory setup](github-inventory.md)
- Record account name and ID, organization ID, existing parent OU, business owner, cost center, environment, request date, and retirement reason in the change.
- Obtain application-owner and security approvals, finance approval if applicable, and workload retirement or migration signoff. Cloud Engineering reviews the ownership path and closure.
- Match Organizations and STS IDs. Check delegated administrators. Identify the hub, log archive, audit/security, identity, AFT management, and backup accounts separately. Route proposed retirement of a platform account to its owners.
- Your Terraform-created accounts use AFT account requests and customizations. Verify active AFT ownership and Control Tower enrollment separately for both AFT-created and console-created accounts. Coordinate any workload or hub Terraform changes with its state owner.

## 2. Inventory, retention, and dependencies

- Run read inventory in the spoke and reconcile billed usage with current resources. Assign each unmatched charge and coverage gap to an owner. Supplemental checks include Config, CloudTrail, DNS Resolver, AWS Marketplace, commitments, and account-specific services. [Cost and data inventory](cost-and-data-inventory.md)
- Copy required backups and records to an approved account that will remain open. Record destination, backup IDs, retention, and restore validation. Verify retained copies can be read and decrypted without a key or a role that only exists in the closing account. [Rubrik retention and restore instructions](rubrik-retention.md)
- Ask hub owners to locate both sides of Transit Gateway, peering, PrivateLink, DNS/Resolver, shared VPC/RAM, VPN, and Direct Connect dependencies. Capture owners, the exact planned removals, consumers in other spokes, and rollback plans.

## 3. Quarantine

- Confirm whether the quarantine OU is registered in Control Tower and whether auto-enrollment is active. A move to an unregistered OU can unenroll the account when auto-enrollment is active. Verify the final parent and effective policies after moves. [Control Tower unenrollment behavior](https://docs.aws.amazon.com/controltower/latest/userguide/unmanage-account.html)
- Move the account to the approved quarantine OU in the change window using an IAM role with `organizations:MoveAccount` in the management account. AWS account root credentials are unnecessary for the move. The quarantine OU is a named destination. Moving there changes the parent and applicable policies. Record original and new parent IDs, operator, change, and timestamp. Test effective SCPs with representative roles. SCPs limit permissions. They do not grant access. Keep the approved read, security, billing, and recovery paths needed to finish the retirement. [AWS MoveAccount](https://docs.aws.amazon.com/organizations/latest/APIReference/API_MoveAccount.html) · [AWS SCP effects](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_policies_scps.html)
- Remove account-specific Identity Center or IdP assignments and review IAM users, keys, roles, and automation. Preserve shared permission sets and groups other accounts use. Record any approved temporary break-glass access.

## 4. Offboard management and shared services

- **AFT-managed:** Confirm the installed AFT version and identify the request, customization pipeline, and exact backend state locations. Preserve required state securely first. AWS documents removing the account request, relevant AFT backend state, and HCP Terraform or Terraform Enterprise workspaces where applicable. Record the approved PR, pipeline result, backend disposition, and owners. AWS describes AFT offboarding as irreversible and potentially lossy. [AWS AFT removal](https://docs.aws.amazon.com/controltower/latest/userguide/aft-remove-account.html)
- **Console-created:** If the platform owner confirms there is no active AFT ownership, skip AFT offboarding. Continue the common checklist and verify Control Tower enrollment.
- **Workload and hub Terraform:** Either creation path can have separately managed workloads or networking. The owner of that state reviews and applies the approved route, share, attachment, or workload changes.
- **Control Tower enrolled:** Follow supported unenrollment before closure. AWS documents that unenrollment can move the account to root and remove controls and landing-zone resources. Coordinate the timing and expected root or OU with Cloud Engineering and verify the intermediate controls. [Control Tower unenrollment](https://docs.aws.amazon.com/controltower/latest/userguide/unmanage-account.html)
- Remove account-specific shared integrations in their owning accounts after owner signoff. Consider monitoring, GuardDuty, Security Hub, Inspector where applicable, logging, cost, DNS, network, and Identity Center evidence. Review late usage, retained costs, and commitments with Finance.

## 5. Human closure and verification

1. Attach the packet to the change and validate underlying evidence, elapsed quarantine, actual restore test, financial review, and final approval. Use the ticket checklist and existing approval process to flag missing evidence.
2. In the approved window, have the authorized operator use the Organizations management account and the AWS Organizations console to close the exact member account. Reconfirm its ID before the final action and check the current AWS quota. Record operator, timestamp, change, and CloudTrail event or request evidence. [AWS CloseAccount API and quotas](https://docs.aws.amazon.com/organizations/latest/APIReference/API_CloseAccount.html) · [AWS closure procedure](https://docs.aws.amazon.com/accounts/latest/reference/manage-acct-closing.html)
3. Use Organizations `State` to verify progress from `PENDING_CLOSURE` to `CLOSED`. `SUSPENDED` represents a different state. The closed account can still appear in Organizations during the post-closure period. Track billing and verify retained evidence remains accessible. [Organizations account states](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_accounts_account_state.html)

## Recovery

Before irreversible changes, use the recorded original OU, roles, integration settings, and workload/state owners to plan recovery. Re-adding an AFT request cannot be relied on to reconstruct removed state. After a closure request, follow the AWS reopening process with Support within the documented 90-day post-closure window. Archive change approvals, inventory, restore evidence, and closure records under the agreed retention policy. [AWS post-closure period](https://docs.aws.amazon.com/accounts/latest/reference/manage-acct-closing.html)

## Future option: move to the quarantine OU after change approval

Start with a separate, manually dispatched GitHub job for the OU move after the team agrees on the process. Freshservice records the approved action and the prerequisites. The move job uses a narrowly scoped role in the Organizations management account, separate from the read-only inventory roles.

1. Have the operator enter the Freshservice reference and verified account ID after the change has been approved for the move. Record that backups and dependent services were addressed before the effective quarantine policies take hold.
2. Resolve the approved quarantine OU to a fixed OU ID in configuration. Check the account's current parent and block unexpected source OUs and platform accounts. Confirm how the destination behaves in Control Tower.
3. If the account is already in the intended OU, record that outcome. Otherwise request the move using the observed source parent and the configured destination. Reread the parent and record the CloudTrail evidence before marking the job successful.
4. The operator links the result in Freshservice. Later, if the team wants automatic ticket handling, start it from a distinct approved-for-OU-move step, and verify the ticket's scope and idempotence. Keep the final close action separate.

No move workflow or write role is included in the inventory project. Moving into an OU called Suspended is separate from an AWS Organizations `SUSPENDED` account state and from closing the account. [AWS MoveAccount](https://docs.aws.amazon.com/organizations/latest/APIReference/API_MoveAccount.html) · [Account states](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_accounts_account_state.html)
