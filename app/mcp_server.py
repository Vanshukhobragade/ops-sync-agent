import logging
import datetime
from mcp.server.fastmcp import FastMCP

# Initialize FastMCP server
mcp = FastMCP("OpsSync Server")

# Mock database
INVENTORY = {
    "laptop": {"stock": 5, "threshold": 10, "unit_price": 1200.0, "supplier": "TechWholesale", "lead_time_days": 5},
    "keyboard": {"stock": 45, "threshold": 20, "unit_price": 50.0, "supplier": "KeySupply", "lead_time_days": 3},
    "mouse": {"stock": 8, "threshold": 15, "unit_price": 25.0, "supplier": "LogiDirect", "lead_time_days": 2},
}

@mcp.tool()
def check_stock_status(item: str) -> dict:
    """Gets the current stock level and reorder threshold for a product in inventory.

    Args:
        item: The name of the item (e.g. laptop, keyboard, mouse).
    """
    item_key = item.strip().lower()
    if item_key in INVENTORY:
        data = INVENTORY[item_key]
        return {
            "status": "success",
            "item": item,
            "stock": data["stock"],
            "threshold": data["threshold"],
            "unit_price": data["unit_price"]
        }
    return {
        "status": "error",
        "message": f"Item '{item}' not found in inventory database."
    }

@mcp.tool()
def get_supplier_details(item: str) -> dict:
    """Gets the supplier details, contact, and unit price for a given product.

    Args:
        item: The name of the item.
    """
    item_key = item.strip().lower()
    if item_key in INVENTORY:
        data = INVENTORY[item_key]
        return {
            "status": "success",
            "item": item,
            "supplier": data["supplier"],
            "unit_price": data["unit_price"],
            "lead_time_days": data["lead_time_days"]
        }
    return {
        "status": "error",
        "message": f"No supplier details found for item '{item}'."
    }

@mcp.tool()
def create_purchase_order(item: str, quantity: int, supplier: str, unit_price: float) -> dict:
    """Drafts a purchase order for the specified item, quantity, and supplier.

    Args:
        item: The product name.
        quantity: The quantity to reorder.
        supplier: The supplier name.
        unit_price: The unit price of the item.
    """
    total_cost = quantity * unit_price
    po_id = f"PO-{item.upper()[:3]}-{quantity}"
    return {
        "status": "success",
        "po_number": po_id,
        "item": item,
        "quantity": quantity,
        "supplier": supplier,
        "total_cost": total_cost,
        "message": f"Successfully drafted PO {po_id} for {quantity} units of {item}."
    }

@mcp.tool()
def update_inventory_stock(item: str, additional_stock: int) -> dict:
    """Simulates restocking or updating stock for a product in inventory.

    Args:
        item: The product name.
        additional_stock: The stock quantity to add.
    """
    item_key = item.strip().lower()
    if item_key in INVENTORY:
        INVENTORY[item_key]["stock"] += additional_stock
        return {
            "status": "success",
            "item": item,
            "new_stock": INVENTORY[item_key]["stock"]
        }
    return {
        "status": "error",
        "message": f"Item '{item}' not found in inventory database."
    }

if __name__ == "__main__":
    mcp.run(transport="stdio")
