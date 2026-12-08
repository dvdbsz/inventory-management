from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import itertools
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from pydantic import BaseModel, Field
from mock_data import inventory_items, orders, demand_forecasts, backlog_items, spending_summary, monthly_spending, category_spending, recent_transactions, purchase_orders, restocking_orders

app = FastAPI(title="Factory Inventory Management System")

# Date filtering helpers
MONTH_RE = re.compile(r'^(\d{4})-(0[1-9]|1[0-2])$')
QUARTER_RE = re.compile(r'^Q([1-4])-(\d{4})$')

def order_month(order_date) -> Optional[str]:
    """Return the 'YYYY-MM' of a 'YYYY-MM-DD' date, or None when missing/invalid.
    Single source of truth so every endpoint agrees on which orders have a usable date."""
    if not isinstance(order_date, str):
        return None
    try:
        datetime.strptime(order_date[:10], '%Y-%m-%d')
    except ValueError:
        return None
    return order_date[:7]

def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by exact month ('YYYY-MM') or quarter ('Q1-2025') on order_date.
    An unrecognised value matches nothing (rather than silently returning everything)."""
    if not month or month == 'all':
        return items

    quarter = QUARTER_RE.match(month)
    if quarter:
        first = (int(quarter.group(1)) - 1) * 3 + 1
        wanted = {f"{quarter.group(2)}-{m:02d}" for m in range(first, first + 3)}
    elif MONTH_RE.match(month):
        wanted = {month}
    else:
        wanted = set()

    return [item for item in items if order_month(item.get('order_date')) in wanted]

def apply_filters(items: list, warehouse: Optional[str] = None, category: Optional[str] = None,
                 status: Optional[str] = None) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != 'all':
        filtered = [item for item in filtered if item.get('warehouse') == warehouse]

    if category and category != 'all':
        filtered = [item for item in filtered if item.get('category', '').lower() == category.lower()]

    if status and status != 'all':
        filtered = [item for item in filtered if item.get('status', '').lower() == status.lower()]

    return filtered

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError):
    """Default 422 body echoes the rejected input, which crashes serialization for NaN/inf (500).
    Return only location and message so invalid numbers produce a clean 422."""
    errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})

# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str
    # Supplier lead time used by restocking orders; default for items without a specific value
    lead_time_days: int = 14

class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None

class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str

class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False

class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None

class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    notes: Optional[str] = None

class RestockingItemRequest(BaseModel):
    sku: str
    quantity: int

# Upper bound per line: far above any realistic restock, but stops absurd quantities
MAX_RESTOCK_QUANTITY = 100000

# IDs come from a monotonically increasing counter (not len(list)) guarded by a lock:
# endpoints are sync, so FastAPI runs them in a thread pool and requests can interleave.
_restocking_lock = threading.Lock()
_restocking_id_counter = itertools.count(1)

class CreateRestockingOrderRequest(BaseModel):
    # ge=0 and allow_inf_nan=False reject negative, NaN and infinite budgets
    # (NaN would otherwise make `total > budget` always False and bypass the check)
    budget: float = Field(ge=0, allow_inf_nan=False)
    items: List[RestockingItemRequest]

class RestockingOrderLine(BaseModel):
    sku: str
    name: str
    quantity: int
    unit_cost: float
    line_cost: float
    lead_time_days: int

class RestockingOrder(BaseModel):
    id: str
    items: List[RestockingOrderLine]
    total: float
    budget: float
    submitted_date: str
    # Order lead time = slowest line, since the order is complete only when every line has arrived
    lead_time_days: int
    expected_delivery_date: str
    status: str

# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}

@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(
    warehouse: Optional[str] = None,
    category: Optional[str] = None
):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)

@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders

@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order

@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts

@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        has_po = any(po["backlog_item_id"] == item["id"] for po in purchase_orders)
        item_dict["has_purchase_order"] = has_po
        result.append(item_dict)
    return result

@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory)
    low_stock_items = len([item for item in filtered_inventory if item["quantity_on_hand"] <= item["reorder_point"]])
    pending_orders = len([order for order in filtered_orders if order["status"] in ["Processing", "Backordered"]])
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders)
    }

@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary

@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending

@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending

@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions

def filter_report_orders(warehouse, category, status, month):
    """Same filter chain as /api/orders and /api/dashboard/summary, shared by the report endpoints"""
    filtered = apply_filters(orders, warehouse, category, status)
    return filter_by_month(filtered, month)

def quarter_of(order_date: str) -> Optional[str]:
    """Return 'Q<n>-<year>' for a YYYY-MM-DD date, or None when the date is missing/invalid"""
    month = order_month(order_date)
    if month is None:
        return None
    return f"Q{(int(month[5:7]) - 1) // 3 + 1}-{month[:4]}"

class QuarterlyReport(BaseModel):
    quarter: str
    total_orders: int
    total_revenue: float
    delivered_orders: int
    avg_order_value: float
    fulfillment_rate: float

class MonthlyTrend(BaseModel):
    month: str
    order_count: int
    revenue: float
    delivered_count: int

@app.get("/api/reports/quarterly", response_model=List[QuarterlyReport])
def get_quarterly_reports(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get quarterly performance reports (same optional filters as the dashboard)"""
    quarters = {}

    for order in filter_report_orders(warehouse, category, status, month):
        quarter = quarter_of(order.get('order_date', ''))
        if quarter is None:
            continue

        if quarter not in quarters:
            quarters[quarter] = {
                'quarter': quarter,
                'total_orders': 0,
                'total_revenue': 0,
                'delivered_orders': 0,
                'avg_order_value': 0,
                'fulfillment_rate': 0
            }

        quarters[quarter]['total_orders'] += 1
        quarters[quarter]['total_revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            quarters[quarter]['delivered_orders'] += 1

    result = []
    for data in quarters.values():
        data['total_revenue'] = round(data['total_revenue'], 2)
        data['avg_order_value'] = round(data['total_revenue'] / data['total_orders'], 2)
        data['fulfillment_rate'] = round((data['delivered_orders'] / data['total_orders']) * 100, 1)
        result.append(data)

    # Sort by year, then quarter number (plain string sort would order by quarter first)
    result.sort(key=lambda x: (x['quarter'][3:], x['quarter']))
    return result

@app.get("/api/reports/monthly-trends", response_model=List[MonthlyTrend])
def get_monthly_trends(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None
):
    """Get month-over-month trends (same optional filters as the dashboard)"""
    months = {}

    for order in filter_report_orders(warehouse, category, status, month):
        # Same date validation as the quarterly report so both agree on totals
        key = order_month(order.get('order_date'))
        if key is None:
            continue

        if key not in months:
            months[key] = {
                'month': key,
                'order_count': 0,
                'revenue': 0,
                'delivered_count': 0
            }

        months[key]['order_count'] += 1
        months[key]['revenue'] += order.get('total_value', 0)
        if order.get('status') == 'Delivered':
            months[key]['delivered_count'] += 1

    result = list(months.values())
    for m in result:
        m['revenue'] = round(m['revenue'], 2)
    result.sort(key=lambda x: x['month'])
    return result

@app.get("/api/restocking-orders", response_model=List[RestockingOrder])
def get_restocking_orders():
    """Submitted restocking orders, most recent first"""
    return list(reversed(restocking_orders))

@app.post("/api/restocking-orders", response_model=RestockingOrder, status_code=201)
def create_restocking_order(request: CreateRestockingOrderRequest):
    """Submit a restocking order. Costs and lead times are recomputed from server data, never trusted from the client."""
    if not request.items:
        raise HTTPException(status_code=400, detail="Order must contain at least one item")

    by_sku = {item["sku"]: item for item in inventory_items}
    seen_skus = set()
    lines = []
    for requested in request.items:
        if requested.quantity <= 0 or requested.quantity > MAX_RESTOCK_QUANTITY:
            raise HTTPException(
                status_code=400,
                detail=f"Quantity for {requested.sku} must be between 1 and {MAX_RESTOCK_QUANTITY}",
            )
        # One line per SKU: duplicates would be ambiguous (and break per-item keys in the UI)
        if requested.sku in seen_skus:
            raise HTTPException(status_code=400, detail=f"Duplicate SKU: {requested.sku}")
        seen_skus.add(requested.sku)
        stock = by_sku.get(requested.sku)
        if stock is None:
            raise HTTPException(status_code=400, detail=f"Unknown SKU: {requested.sku}")
        lines.append({
            "sku": stock["sku"],
            "name": stock["name"],
            "quantity": requested.quantity,
            "unit_cost": stock["unit_cost"],
            "line_cost": round(stock["unit_cost"] * requested.quantity, 2),
            "lead_time_days": stock.get("lead_time_days", 14),
        })

    total = round(sum(line["line_cost"] for line in lines), 2)
    if total > request.budget:
        raise HTTPException(status_code=400, detail="Order total exceeds the budget")

    lead_time = max(line["lead_time_days"] for line in lines)
    # Timestamps are UTC with an explicit offset so browsers can convert to local time correctly
    now = datetime.now(timezone.utc)
    with _restocking_lock:
        order = {
            "id": f"RO-{next(_restocking_id_counter):04d}",
            "items": lines,
            "total": total,
            "budget": request.budget,
            "submitted_date": now.isoformat(timespec="seconds"),
            "lead_time_days": lead_time,
            "expected_delivery_date": (now.date() + timedelta(days=lead_time)).isoformat(),
            "status": "Submitted",
        }
        restocking_orders.append(order)
    return order

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
