from fastapi import APIRouter, Depends
from database import db_instance
from models import DashboardStats
from auth import admin_required

router = APIRouter(prefix="/stats", tags=["Stats"])

@router.get("/", response_model=DashboardStats)
async def get_stats(_ = Depends(admin_required)):
    # Total Users
    total_users = await db_instance.db["users"].count_documents({})
    
    # Total Sellers
    total_sellers = await db_instance.db["users"].count_documents({"role": "SELLER"})
    
    # Total Products
    total_products = await db_instance.db["products"].count_documents({"isDeleted": False})
    
    # Total Orders
    total_orders = await db_instance.db["orders"].count_documents({})
    
    # Collected revenue (see docs/business-metrics.md): captured payments minus refunds, per order,
    # excluding cancelled orders and capped at the order's grand total. Never the sum of order values.
    pipeline = [
        {"$match": {"status": {"$in": ["CAPTURED", "REFUNDED"]}}},
        {"$group": {"_id": "$orderId", "collected": {"$sum": {"$subtract": ["$amount", {"$ifNull": ["$refundedAmount", 0]}]}}}},
        {"$lookup": {"from": "orders", "localField": "_id", "foreignField": "_id", "as": "order"}},
        {"$unwind": "$order"},
        {"$match": {"order.status": {"$ne": "CANCELLED"}}},
        {"$group": {"_id": None, "total": {"$sum": {"$min": ["$collected", "$order.grandTotal"]}}}},
    ]
    revenue_data = await db_instance.db["payments"].aggregate(pipeline).to_list(length=1)
    total_revenue = max(revenue_data[0]["total"], 0.0) if revenue_data else 0.0

    return {
        "total_users": total_users,
        "total_sellers": total_sellers,
        "total_products": total_products,
        "total_orders": total_orders,
        "total_revenue": total_revenue
    }
