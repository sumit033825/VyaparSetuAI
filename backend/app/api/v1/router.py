from fastapi import APIRouter, Depends

from app.api.deps import get_current_workspace
from app.api.v1 import (
    action_center,
    auth,
    dashboard,
    financial_intelligence,
    goods_receipts,
    health,
    investigations,
    notifications,
    purchase_orders,
    reconciliation,
    records,
    reports,
    semantic_search,
    vendors,
    workspaces,
)

api_v1_router = APIRouter()
# Public health & auth/workspace discovery endpoints
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(workspaces.router)

# Protected business endpoints (require verified user + active workspace membership)
_protected = [Depends(get_current_workspace)]
api_v1_router.include_router(dashboard.router, dependencies=_protected)
api_v1_router.include_router(vendors.router, dependencies=_protected)
api_v1_router.include_router(purchase_orders.router, dependencies=_protected)
api_v1_router.include_router(goods_receipts.router, dependencies=_protected)
api_v1_router.include_router(reconciliation.router, dependencies=_protected)
api_v1_router.include_router(semantic_search.router, dependencies=_protected)
api_v1_router.include_router(investigations.router, dependencies=_protected)
api_v1_router.include_router(investigations.approvals_router, dependencies=_protected)
api_v1_router.include_router(financial_intelligence.router, dependencies=_protected)
api_v1_router.include_router(action_center.vendor_risk_router, dependencies=_protected)
api_v1_router.include_router(action_center.action_center_router, dependencies=_protected)
api_v1_router.include_router(notifications.notifications_router, dependencies=_protected)
api_v1_router.include_router(notifications.preferences_router, dependencies=_protected)
api_v1_router.include_router(records.router, dependencies=_protected)
api_v1_router.include_router(reports.router, dependencies=_protected)
