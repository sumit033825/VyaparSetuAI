import uuid
from datetime import datetime, timezone

import pytest

from app.api.deps import WorkspaceContext, get_current_user, get_current_workspace, require_verified_user
from app.db.models import UserProfileORM, WorkspaceORM
from app.main import app


def _test_verified_user() -> UserProfileORM:
    now = datetime.now(timezone.utc)
    return UserProfileORM(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        email="legacy-test@vyaparsetu.local",
        full_name="Legacy Test User",
        is_active=True,
        email_verified=True,
        last_login_at=now,
        created_at=now,
        updated_at=now,
    )


def _test_workspace_ctx(user: UserProfileORM) -> WorkspaceContext:
    now = datetime.now(timezone.utc)
    ws = WorkspaceORM(
        id=uuid.UUID("22222222-2222-4222-8222-222222222222"),
        workspace_code="WSP-TEST-001",
        name="Legacy Test Workspace",
        slug="legacy-test-workspace",
        owner_user_id=user.id,
        is_demo_workspace=False,
        is_active=True,
        settings_json={},
        created_at=now,
        updated_at=now,
    )
    return WorkspaceContext(user=user, workspace=ws, workspace_id=ws.id, role="owner")


@pytest.fixture(autouse=True)
def _legacy_auth_override(request):
    """Pytest-only override for Phase 1-3.6 tests; bypassed in test_auth.py and test_workspaces.py."""
    if request.node.get_closest_marker("no_auth_override"):
        yield
        return

    user = _test_verified_user()
    ws_ctx = _test_workspace_ctx(user)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[require_verified_user] = lambda: user
    app.dependency_overrides[get_current_workspace] = lambda: ws_ctx
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(require_verified_user, None)
        app.dependency_overrides.pop(get_current_workspace, None)
