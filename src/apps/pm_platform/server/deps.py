"""Request-scoped dependencies: settings, identity, analytics backend (on behalf of the user), ops store,
LP / GP contexts. In Databricks Apps the user comes from the X-Forwarded-* headers set by the Apps proxy;
locally a demo persona is selected with the X-PM-Demo-User header (the persona switcher in the UI)."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, Header, HTTPException, Request

from pmapp.backends import AnalyticsBackend, make_backend
from pmapp.config import Settings, settings
from pmapp.identity import DEMO_GP_USERS, DEMO_LP_USERS, GPContext, LPContext, User, resolve_gp_context, resolve_lp_context, user_from_headers
from pmapp.ops_store import OpsStore

DEFAULT_LP_DEMO = "cio@northbridge-pension.example"
DEFAULT_GP_DEMO = "maria.chen@halcyon-crest.example"


def get_settings() -> Settings:
    return settings()


@lru_cache(maxsize=4)
def _store(app: str) -> OpsStore:
    store = OpsStore.for_settings(settings(), app)
    store.migrate()
    return store


def get_store() -> OpsStore:
    return _store("platform")


def get_user(request: Request, x_pm_demo_user: str | None = Header(default=None), s: Settings = Depends(get_settings)) -> User:
    if not s.is_local:
        u = user_from_headers(request.headers)
        if u is None:
            raise HTTPException(401, "No forwarded identity - the app must run behind Databricks Apps authentication")
        return u
    path = request.url.path
    default = DEFAULT_GP_DEMO if path.startswith("/api/gp") else DEFAULT_LP_DEMO
    email = x_pm_demo_user or default
    if email not in DEMO_LP_USERS and email not in DEMO_GP_USERS:
        raise HTTPException(400, f"Unknown demo persona {email}")
    spec = DEMO_LP_USERS.get(email) or DEMO_GP_USERS.get(email)
    return User(email=email, display_name=spec["name"], is_demo=True)


def get_backend(user: User = Depends(get_user), s: Settings = Depends(get_settings)) -> AnalyticsBackend:
    return make_backend(s, user.token)


def get_lp(user: User = Depends(get_user), backend: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)) -> LPContext:
    if s.experience == "gp":
        raise HTTPException(404, "The LP portal is not enabled in this deployment")
    if user.is_demo and user.email not in DEMO_LP_USERS:
        raise HTTPException(403, "This persona is not an LP user")
    ctx = resolve_lp_context(user, backend)
    if not ctx.investors:
        raise HTTPException(403, "You are not entitled to any investor")
    return ctx


def get_gp(user: User = Depends(get_user), backend: AnalyticsBackend = Depends(get_backend), s: Settings = Depends(get_settings)) -> GPContext:
    if s.experience == "lp":
        raise HTTPException(404, "The GP workbench is not enabled in this deployment")
    if user.is_demo and user.email not in DEMO_GP_USERS:
        raise HTTPException(403, "This persona is not GP staff")
    ctx = resolve_gp_context(user, backend)
    if not ctx.allowed:
        raise HTTPException(403, "GP workbench access requires a GP role (ADMIN, INVESTOR_RELATIONS or ANALYST)")
    return ctx


def selected_investor(lp: LPContext, requested: str | None) -> str:
    """The investor the LP user is looking at (consultants / IR preview may hold several)."""
    if requested:
        if requested not in lp.investors:
            raise HTTPException(403, "Not entitled to this investor")
        return requested
    return lp.investor_ids[0]
