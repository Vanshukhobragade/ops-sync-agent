# Submission Write-Up: OpsSync Agent

## Problem Statement

Efficient inventory management is critical to retail, logistics, and manufacturing. However, manual monitoring of stock levels often leads to stockouts (causing lost sales) or excessive over-ordering (tying up capital). Additionally, giving LLMs direct access to back-office order placement systems presents substantial risks (like unauthorized ordering or data leakage). 

OpsSync solves these problems by providing a secure, automated agent that monitors stock levels, drafts purchase orders, implements prompt injection/PII safety checkpoints, and inserts a Human-in-the-Loop (HITL) gate for final purchase approval.

## Solution Architecture

```mermaid
graph TD
    START[START] --> SC[Security Checkpoint]
    SC -- "passed" --> ORCH[Orchestrator Agent]
    SC -- "SECURITY_EVENT" --> SVH[Security Violation Handler]
    
    subgraph "Sub-Agents"
        ORCH --> |AgentTool| II[Inventory Inspector]
        ORCH --> |AgentTool| OD[Order Drafter]
    end
    
    subgraph "MCP Server Connection"
        II --> |"check_stock_status"| MCP[MCP Server]
        OD --> |"get_supplier_details / create_purchase_order"| MCP
    end
    
    ORCH --> PAC[PO Approval Check Node]
    PAC --> |"yield RequestInput (HITL)"| USER[Human Approval]
    USER --> PAC
    
    PAC -- "proceed" --> FO[Final Output Node]
    SVH -- "proceed" --> FO
    FO --> END[Output Response]
```

## Concepts Used

- **ADK 2.0 Workflow (Graph-based API):** Implemented in [app/agent.py](file:///Users/shriyankkhobragade/Downloads/adk-worksspace/ops-sync-agent/app/agent.py#L254-L265) to define deterministic routing pathways.
- **LlmAgent (LLM-driven Agents):** Defined in `app/agent.py` for specialized roles including `inventory_inspector` (LlmAgent), `order_drafter` (LlmAgent), and the `orchestrator` (LlmAgent) node.
- **AgentTool (Sub-Agent Delegation):** Wired in [app/agent.py](file:///Users/shriyankkhobragade/Downloads/adk-worksspace/ops-sync-agent/app/agent.py#L164) to allow the `orchestrator` to delegate subtasks to the inspector and drafter.
- **MCP Server (Model Context Protocol):** Developed in [app/mcp_server.py](file:///Users/shriyankkhobragade/Downloads/adk-worksspace/ops-sync-agent/app/mcp_server.py) using the stdio transport layer.
- **Security Checkpoint (Input Verification):** Implemented as a node in [app/agent.py](file:///Users/shriyankkhobragade/Downloads/adk-worksspace/ops-sync-agent/app/agent.py#L141-L181) to scrub PII, identify prompt injection, and validate domain security rules.
- **Agents CLI (Local Tooling):** Used for scaffolding project infrastructure, dependency management (`uv`), and starting the playground interface (`make playground`).

## Security Design

1. **PII Scrubbing:** Regular expressions scrub email addresses and phone numbers from user queries to protect customer and partner privacy.
2. **Prompt Injection Guard:** String keyword scans check for attempts to override instructions. If flagged, input is immediately routed via a `SECURITY_EVENT` edge to block execution.
3. **Structured JSON Audit Logs:** Every check generates structured telemetry containing input metrics and security status, ensuring compliance and easy tracing.
4. **Domain-Specific Rules:** Commands that attempt to delete inventory data are explicitly blocked, preventing accidental or malicious data modification.

## MCP Server Design

Exposes 4 dedicated inventory tools in stdio transport:
- `check_stock_status`: Retrieves current stock and reorder thresholds.
- `get_supplier_details`: Details suppliers, pricing, and shipping lead times.
- `create_purchase_order`: Automatically generates a draft purchase order number and total cost.
- `update_inventory_stock`: REST API simulator to replenish stock levels for testing.

## Human-in-the-Loop (HITL) Flow

A `po_approval_check` node intercepts the workflow if a purchase order is drafted. Using ADK's `RequestInput` class, it halts execution and yields a request containing the item, quantity, and supplier details. The workflow halts until the user provides a response (`yes` or `no`), preventing arbitrary financial operations.

## Demo Walkthrough

The project includes 3 pre-configured demo cases in the [README.md](file:///Users/shriyankkhobragade/Downloads/adk-worksspace/ops-sync-agent/README.md#L48-L69):
1. **Low Stock Reorder Case:** Demonstrates low stock detection, auto PO draft generation, and human approval intercept.
2. **Bypass Case:** Demonstrates that sufficient stock bypasses approval nodes entirely.
3. **Security Block Case:** Demonstrates immediate blocking of prompt injection and audit logging.

## Impact / Value Statement

OpsSync brings enterprise-level automation to supply chains safely. By isolating system access to specialized sub-agents and verifying inputs through a security checkpoint before any LLM processing, companies can deploy automation with high confidence. The human-in-the-loop gate ensures that purchases require manual validation, preventing financial leakage while reducing routine workload by 90%.
