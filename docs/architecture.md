# Account retirement in a hub-and-spoke AWS organization

This example organization uses AFT account requests and AFT customizations for Terraform-created accounts. For a console-created account, verify current AFT ownership and Control Tower enrollment before deciding which offboarding steps apply. The same read-only inventory workflow works for both creation paths.

```mermaid
flowchart LR
    Ticket["Freshservice retirement ticket"] -->|"SysOps verifies target"| Workflow["GitHub Actions runs inventory.py"]
    Workflow -->|"GitHub OIDC"| Runner["SharedServices entry role"]
    Runner -.->|"Optional metadata"| Org["Organizations read role"]
    Runner --> Spoke["Target member inventory role"]
    Runner -.->|"Optional billing role"| Bills["Cost Explorer for the verified linked account"]
    Spoke --> Bills
    Bills --> Inventory["Markdown and JSON workflow artifacts"]
    Org --> Inventory
    Spoke --> Inventory
    Inventory -->|"SysOps links or attaches evidence"| Ticket
    Data["Application and backup owners (copies and restore evidence)"] --> Ticket
    Hub["Network hub owners (route, attachment and share evidence)"] --> Ticket
    Platform["AFT and Control Tower owners (offboarding and enrollment evidence)"] --> Ticket
    Ticket -->|"Approved change"| Operator["Organizations operator moves and closes account"]
```

| Boundary | Responsibility |
| --- | --- |
| Freshservice | Records approvals, ownership, inventory links, backup evidence, network changes, and separate lifecycle actions. |
| GitHub and SharedServices | GitHub runs the code. The SharedServices role connects it to the approved spoke role and optional Organizations metadata role. |
| Cost Explorer | Supplies billed service, usage type, and Region for the selected linked account. SysOps reconciles it with current resources and works with Finance on gaps. |
| Organizations management | The authorized operator records the original parent and moves the member account to the approved quarantine OU. Final closure is a separate authorized action. |
| Control Tower and AFT | Platform owners verify enrollment and the effect of moving the account. For AFT-managed accounts they handle the account request, pipeline, and account-specific state. |
| Application spoke and backup account | Data and backup owners create required copies, check restore and encryption access, and record evidence. |
| Network hub | The hub owner handles routes, attachments, DNS associations, and shares it owns. The spoke inventory provides only the view available to the spoke. |

Control Tower enrollment is independent of who originally created the account. A console-created account can still be enrolled and require Control Tower steps. Shared application or network Terraform can own resources in either kind of account. Platform owners should verify the actual ownership before editing code or state. [AFT account removal](https://docs.aws.amazon.com/controltower/latest/userguide/aft-remove-account.html) · [Control Tower unenrollment](https://docs.aws.amazon.com/controltower/latest/userguide/unmanage-account.html)

Start with the [GitHub inventory setup](github-inventory.md), then use the [runbook](runbook.md) for operator actions and follow-up evidence.
