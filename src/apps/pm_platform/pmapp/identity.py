"""Who is using the app and what may they do.

Databricks Apps forward the signed-in user in request headers (``X-Forwarded-Email``,
``X-Forwarded-Access-Token`` when on-behalf-of-user authorization is enabled). Entitlements are not
re-implemented here: they are read *through Unity Catalog* as that user -
* LP portal: the investors the user can see in ``consumption.investors`` (row filter
  ``governance.investor_row_visible``);
* GP workbench: ``governance.gp_role()`` (ADMIN / INVESTOR_RELATIONS / ANALYST, from account groups).
The app additionally scopes every LP query and every Lakebase write to those investor ids
(defence in depth, and required for Lakebase, which has no UC row filters).

Local mode substitutes demo personas.
"""

from __future__ import annotations

from dataclasses import dataclass, field

GP_ROLES = ("ADMIN", "INVESTOR_RELATIONS", "ANALYST")
APPROVER_ROLES = ("ADMIN", "INVESTOR_RELATIONS")


@dataclass(frozen=True)
class User:
    email: str
    display_name: str
    token: str | None = None
    is_demo: bool = False


@dataclass
class LPContext:
    user: User
    investors: dict[str, str] = field(default_factory=dict)  # investor_id -> name
    is_gp_preview: bool = False

    @property
    def investor_ids(self) -> list[str]:
        return sorted(self.investors)


@dataclass
class GPContext:
    user: User
    role: str | None

    @property
    def allowed(self) -> bool:
        return self.role in GP_ROLES

    @property
    def can_approve(self) -> bool:
        return self.role in APPROVER_ROLES

    @property
    def sees_all_investors(self) -> bool:
        return self.role in APPROVER_ROLES


# --- demo personas (local mode only; fictional, .example domains) -------------------------------
DEMO_LP_USERS = {
    "cio@northbridge-pension.example": {"name": "Dana Whitfield (LP001)", "investors": ["LP001"]},
    "investments@aster-foundation.example": {"name": "Sam Okoro (LP002)", "investors": ["LP002"]},
    "advisor@meridian-consulting.example": {"name": "Lee Park - consultant (LP003, LP004, LP005)", "investors": ["LP003", "LP004", "LP005"]},
    "ir.preview@halcyon-crest.example": {"name": "IR preview - all LPs (GP staff)", "investors": "*"},
}
DEMO_GP_USERS = {
    "maria.chen@halcyon-crest.example": {"name": "Maria Chen - COO (ADMIN)", "role": "ADMIN"},
    "james.okafor@halcyon-crest.example": {"name": "James Okafor - Investor Relations", "role": "INVESTOR_RELATIONS"},
    "priya.raman@halcyon-crest.example": {"name": "Priya Raman - Analyst", "role": "ANALYST"},
    "outsider@example.com": {"name": "Not GP staff", "role": None},
}


def user_from_headers(headers) -> User | None:
    email = headers.get("X-Forwarded-Email") or headers.get("x-forwarded-email")
    if not email:
        return None
    name = headers.get("X-Forwarded-Preferred-Username") or email
    token = headers.get("X-Forwarded-Access-Token") or headers.get("x-forwarded-access-token")
    return User(email=email, display_name=name, token=token)


def resolve_lp_context(user: User, backend) -> LPContext:
    if user.is_demo:
        spec = DEMO_LP_USERS[user.email]
        df = backend.query("SELECT investor_id, investor_name FROM {cons}.investors ORDER BY investor_id")
        if spec["investors"] != "*":
            df = df[df["investor_id"].isin(spec["investors"])]
        return LPContext(user, dict(zip(df["investor_id"], df["investor_name"])), is_gp_preview=spec["investors"] == "*")
    df = backend.query("SELECT investor_id, investor_name FROM {cons}.investors ORDER BY investor_id")  # row-filtered by UC
    preview = False
    try:
        preview = bool(backend.query("SELECT {gov}.can_see_all_investors() AS v")["v"].iloc[0])
    except Exception:  # noqa: BLE001
        pass
    return LPContext(user, dict(zip(df["investor_id"], df["investor_name"])), is_gp_preview=preview)


def resolve_gp_context(user: User, backend) -> GPContext:
    if user.is_demo:
        return GPContext(user, DEMO_GP_USERS[user.email]["role"])
    try:
        role = backend.query("SELECT {gov}.gp_role() AS role")["role"].iloc[0]
    except Exception:  # noqa: BLE001
        role = None
    return GPContext(user, role if isinstance(role, str) else None)
