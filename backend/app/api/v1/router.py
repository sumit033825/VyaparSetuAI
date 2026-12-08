from fastapi import APIRouter

from app.api.v1 import (
    action_center,
    dashboard,
    financial_intelligence,
    goods_receipts,
    health,
    investigations,
    notifications,
    purchase_orders,
    reconciliation,
    records,
    semantic_search,
    vendors,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(vendors.router)
api_v1_router.include_router(purchase_orders.router)
api_v1_router.include_router(goods_receipts.router)
api_v1_router.include_router(reconciliation.router)
api_v1_router.include_router(semantic_search.router)
api_v1_router.include_router(investigations.router)
api_v1_router.include_router(investigations.approvals_router)
api_v1_router.include_router(financial_intelligence.router)
api_v1_router.include_router(action_center.vendor_risk_router)
api_v1_router.include_router(action_center.action_center_router)
api_v1_router.include_router(notifications.notifications_router)
api_v1_router.include_router(notifications.preferences_router)
api_v1_router.include_router(records.router)
