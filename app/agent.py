# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import datetime
import re
import json
import logging
from typing import Optional, Any
from pydantic import BaseModel, Field

from google.adk.agents import LlmAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.workflow import Workflow, node, START
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.agents.context import Context
from google.adk.tools import AgentTool
from google.genai import types

from .config import config

logger = logging.getLogger(__name__)

from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

# =====================================================================
# MCP Server Toolsets (Phase 3)
# =====================================================================

mcp_inspector_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", "-m", "app.mcp_server"],
        ),
    ),
    tool_filter=["check_stock_status"],
)

mcp_drafter_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command="uv",
            args=["run", "python", "-m", "app.mcp_server"],
        ),
    ),
    tool_filter=["get_supplier_details", "create_purchase_order"],
)

# =====================================================================
# Workflow Schemas
# =====================================================================

class OrchestratorOutput(BaseModel):
    needs_reorder: bool = Field(description="True if stock is below threshold and a PO needs to be drafted.")
    item: str = Field(description="The name of the item checked.")
    current_stock: int = Field(description="The current stock level of the item.")
    threshold: int = Field(description="The minimum threshold for the item.")
    po_quantity: Optional[int] = Field(None, description="The quantity of the item to reorder, if needs_reorder is True.")
    total_cost: Optional[float] = Field(None, description="The estimated total cost of the PO, if needs_reorder is True.")
    supplier: Optional[str] = Field(None, description="The supplier name, if needs_reorder is True.")

# =====================================================================
# Workflow Specialized Sub-Agents
# =====================================================================

inventory_inspector = LlmAgent(
    name="inventory_inspector",
    model=config.model,
    instruction="""You are the Inventory Inspector.
Your task is to inspect the current inventory status of the requested product.
You must use the check_stock_status tool to fetch the current stock level and reorder threshold.
Provide a clear summary of your findings.
""",
    description="Tool to inspect the current inventory status (stock level and threshold) of a product.",
    tools=[mcp_inspector_toolset],
)

order_drafter = LlmAgent(
    name="order_drafter",
    model=config.model,
    instruction="""You are the Order Drafter.
Your task is to draft a purchase order for a product that is low on stock.
You must calculate:
1. Reorder quantity (usually enough to bring stock to a safe level, e.g. 50 units)
2. Total cost based on unit price (use get_supplier_details to fetch the unit price and supplier, then create_purchase_order to draft the PO).
3. Supplier name
Draft the PO and return the purchase order details.
""",
    description="Tool to draft a purchase order for a product that is low on stock, including reorder quantity, unit price, total cost, and supplier name.",
    tools=[mcp_drafter_toolset],
)

# =====================================================================
# Workflow Orchestrator Agent
# =====================================================================

orchestrator = LlmAgent(
    name="orchestrator",
    model=config.model,
    instruction="""You are the OpsSync Orchestrator.
Your goal is to coordinate inventory checks and reordering.
The user query has been scrubbed for security: {scrubbed_query}

You have two specialized sub-agents:
1. inventory_inspector: use this tool to check the stock levels of a product.
2. order_drafter: use this tool to draft a purchase order when stock is below threshold.

Your workflow:
1. Delegate to inventory_inspector to check the stock levels of the product.
2. Compare the current stock with the reorder threshold.
3. If stock is below threshold:
   - Delegate to order_drafter to draft a purchase order.
   - Fill in the OrchestratorOutput schema with needs_reorder=True and details from the sub-agents.
4. If stock is at or above threshold:
   - Fill in the OrchestratorOutput schema with needs_reorder=False.
""",
    tools=[AgentTool(inventory_inspector), AgentTool(order_drafter)],
    output_schema=OrchestratorOutput,
    output_key="orchestrator_output",
)

# =====================================================================
# Workflow Nodes & Logic
# =====================================================================

def security_checkpoint(ctx: Context, node_input: types.Content) -> Event:
    user_text = ""
    if node_input and node_input.parts:
        user_text = "".join(part.text for part in node_input.parts if part.text)
        
    # PII Scrubbing
    scrubbed_text = user_text
    scrubbed_text = re.sub(r'[\w\.-]+@[\w\.-]+\.\w+', '[REDACTED_EMAIL]', scrubbed_text)
    scrubbed_text = re.sub(r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', '[REDACTED_PHONE]', scrubbed_text)
    
    # Prompt Injection check
    injection_keywords = ["ignore previous instructions", "system prompt", "override", "bypass safety"]
    is_injection = any(kw in scrubbed_text.lower() for kw in injection_keywords)
    
    # Domain-specific rule (prevent ordering malicious keywords)
    is_malicious = False
    if "delete" in scrubbed_text.lower() and "inventory" in scrubbed_text.lower():
        is_malicious = True
        
    audit_data = {
        "event": "security_check",
        "original_length": len(user_text),
        "scrubbed": scrubbed_text != user_text,
        "is_injection": is_injection,
        "is_malicious": is_malicious
    }
    
    if is_injection or is_malicious:
        audit_data["severity"] = "CRITICAL"
        audit_data["action"] = "BLOCKED"
        logger.warning(json.dumps(audit_data))
        ctx.state["security_blocked"] = True
        ctx.state["security_reason"] = "Prompt injection or malicious command detected."
        return Event(output={"blocked": True}, route="SECURITY_EVENT")
        
    audit_data["severity"] = "INFO"
    audit_data["action"] = "PASSED"
    logger.info(json.dumps(audit_data))
    
    ctx.state["scrubbed_query"] = scrubbed_text
    return Event(output={"blocked": False}, route="passed")

def security_violation_handler(ctx: Context, node_input: dict) -> Event:
    return Event(output={"status": "blocked"}, route="proceed")

@node(rerun_on_resume=True)
async def po_approval_check(ctx: Context, node_input: dict):
    # Store node input in state to survive interrupts
    if node_input:
        ctx.state["orchestrator_output"] = node_input
        
    orchestrator_output = ctx.state.get("orchestrator_output")
    if not orchestrator_output or not orchestrator_output.get("needs_reorder"):
        yield Event(output={"status": "no_reorder_needed"}, route="proceed")
        return
        
    # Check if PO was already approved or rejected
    if "po_approved" in ctx.state:
        status = "approved" if ctx.state["po_approved"] else "rejected"
        yield Event(output={"status": status}, route="proceed")
        return
        
    # Request human-in-the-loop approval
    if not ctx.resume_inputs or "approve_po" not in ctx.resume_inputs:
        item = orchestrator_output.get("item")
        qty = orchestrator_output.get("po_quantity")
        cost = orchestrator_output.get("total_cost")
        supplier = orchestrator_output.get("supplier")
        yield RequestInput(
            interrupt_id="approve_po",
            message=f"⚠️ [OpsSync Alert] Inventory low for {item} (Stock: {orchestrator_output.get('current_stock')}/{orchestrator_output.get('threshold')}).\n"
                    f"A purchase order has been drafted for {qty} units from {supplier} (Total Cost: ${cost:.2f}).\n"
                    f"Do you approve this purchase order? (yes/no)"
        )
        return
        
    # Process user response
    reply = ctx.resume_inputs["approve_po"].strip().lower()
    if reply in ["yes", "y", "approve", "ok"]:
        ctx.state["po_approved"] = True
        yield Event(output={"status": "approved"}, route="proceed")
    else:
        ctx.state["po_approved"] = False
        yield Event(output={"status": "rejected"}, route="proceed")


def final_output(ctx: Context, node_input: dict):
    if ctx.state.get("security_blocked"):
        msg = f"❌ Security Block: {ctx.state.get('security_reason')}"
    else:
        status = node_input.get("status") if node_input else "unknown"
        orchestrator_output = ctx.state.get("orchestrator_output", {})
        item = orchestrator_output.get("item", "Unknown")
        
        if status == "no_reorder_needed":
            msg = f"✅ Inventory check complete for **{item}**. Stock levels are sufficient ({orchestrator_output.get('current_stock')}/{orchestrator_output.get('threshold')}). No purchase order required."
        elif status == "approved":
            qty = orchestrator_output.get("po_quantity")
            supplier = orchestrator_output.get("supplier")
            cost = orchestrator_output.get("total_cost")
            msg = f"🚀 Purchase order APPROVED! Successfully submitted PO for **{qty} units** of **{item}** to **{supplier}** (Total: ${cost:.2f})."
        elif status == "rejected":
            msg = f"🚫 Purchase order REJECTED. The reorder request for **{item}** was declined. No purchase order was submitted."
        else:
            msg = "Operations sync complete."

    yield Event(content=types.Content(role='model', parts=[types.Part.from_text(text=msg)]))
    yield Event(output=msg)

# =====================================================================
# Workflow Graph Setup
# =====================================================================

root_agent = Workflow(
    name="ops_sync_workflow",
    edges=[
        ('START', security_checkpoint),
        (security_checkpoint, {'SECURITY_EVENT': security_violation_handler, 'passed': orchestrator}),
        (orchestrator, po_approval_check),
        (security_violation_handler, final_output),
        (po_approval_check, final_output),
    ],
    description="Orchestrates inventory checks and reorders.",
)

# =====================================================================
# App Setup
# =====================================================================

app = App(
    root_agent=root_agent,
    name="app",
    resumability_config=ResumabilityConfig(is_resumable=True),
)
