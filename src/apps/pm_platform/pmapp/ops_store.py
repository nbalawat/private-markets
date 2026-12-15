"""Operational store for app workflows: Lakebase (managed Postgres) on Databricks, SQLite locally.

Every write runs in one transaction together with its audit-log row. Authorisation rules that
Lakebase cannot enforce itself (it has no Unity Catalog row filters) are enforced here:
LP-side calls must pass the caller's entitled investor ids, GP approvals check role and four-eyes.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

import pandas as pd

from . import workflows as wf

_SCHEMA_FILE = os.path.join(os.path.dirname(__file__), "ops_schema.sql")
_NAMED = re.compile(r"%\((\w+)\)s")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _id() -> str:
    return uuid.uuid4().hex[:16]


def _d(x) -> str | None:
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else str(x)[:10]


class LakebaseConnector:
    """Postgres connection to Lakebase. Databricks Apps inject PGHOST / PGPORT / PGDATABASE / PGUSER /
    PGSSLMODE for an attached database resource; the password is a short-lived OAuth token of the
    app's service principal, refreshed every 30 minutes."""

    dialect = "postgres"

    def __init__(self):
        self.host = os.environ["PGHOST"]
        self.port = int(os.getenv("PGPORT", "5432"))
        self.dbname = os.getenv("PGDATABASE", "databricks_postgres")
        self.user = os.getenv("PGUSER") or os.getenv("DATABRICKS_CLIENT_ID")
        self._token, self._expires = None, 0.0

    def _password(self) -> str:
        if os.getenv("PGPASSWORD"):
            return os.environ["PGPASSWORD"]
        if time.time() >= self._expires:
            from databricks.sdk import WorkspaceClient

            self._token = WorkspaceClient().config.oauth_token().access_token
            self._expires = time.time() + 1800
        return self._token

    def connect(self):
        import psycopg

        return psycopg.connect(host=self.host, port=self.port, dbname=self.dbname, user=self.user, password=self._password(),
                               sslmode=os.getenv("PGSSLMODE", "require"), application_name=os.getenv("PGAPPNAME", "pm-apps"))


class SQLiteConnector:
    dialect = "sqlite"

    def __init__(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path

    def connect(self):
        return sqlite3.connect(self.path)


class OpsStore:
    def __init__(self, connector, schema: str = "pm_ops", app: str = "app"):
        self.c = connector
        self.schema = "main" if connector.dialect == "sqlite" else schema
        self.app = app

    # ----------------------------------------------------------------------------- plumbing
    @classmethod
    def for_settings(cls, s, app: str) -> "OpsStore":
        # local + PGHOST set (docker compose Postgres) -> the same Postgres code path as Lakebase in Databricks
        if s.is_local and not os.getenv("PGHOST"):
            store = cls(SQLiteConnector(s.local_ops_db), app=app)
            store.migrate()
            return store
        return cls(LakebaseConnector(), s.ops_schema, app=app)

    def _sql(self, sql: str) -> str:
        sql = sql.replace("{s}", self.schema)
        return _NAMED.sub(r":\1", sql) if self.c.dialect == "sqlite" else sql

    def ddl_statements(self) -> list[str]:
        text = re.sub(r"--[^\n]*", "", open(_SCHEMA_FILE).read())
        stmts = [s.strip().replace("{s}", self.schema) for s in text.split(";") if s.strip()]
        if self.c.dialect == "sqlite":  # SQLite: schema goes on the index name, not the table
            stmts = [re.sub(r"CREATE INDEX IF NOT EXISTS (\w+) ON main\.(\w+)", r"CREATE INDEX IF NOT EXISTS main.\1 ON \2", s) for s in stmts]
        else:
            stmts.insert(0, f"CREATE SCHEMA IF NOT EXISTS {self.schema}")
        return stmts

    def migrate(self) -> None:
        with self._tx() as cur:
            for stmt in self.ddl_statements():
                cur.execute(stmt)

    @contextmanager
    def _tx(self):
        conn = self.c.connect()
        try:
            cur = conn.cursor()
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _rows(self, sql: str, params: dict | None = None) -> pd.DataFrame:
        conn = self.c.connect()
        try:
            cur = conn.cursor()
            cur.execute(self._sql(sql), params or {})
            cols = [d[0] for d in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=cols)
        finally:
            conn.close()

    def _exec(self, cur, sql: str, params: dict) -> None:
        cur.execute(self._sql(sql), params)

    def _audit(self, cur, actor: str, action: str, entity: str, entity_id: str | None, detail: dict | None = None) -> None:
        self._exec(cur, "INSERT INTO {s}.audit_log (event_id, actor, app, action, entity, entity_id, detail, created_at) "
                        "VALUES (%(e)s, %(a)s, %(app)s, %(ac)s, %(en)s, %(id)s, %(d)s, %(t)s)",
                   {"e": _id(), "a": actor, "app": self.app, "ac": action, "en": entity, "id": entity_id,
                    "d": json.dumps(detail or {}, default=str), "t": _now()})

    @staticmethod
    def _in(prefix: str, values) -> tuple[str, dict]:
        values = list(values)
        if not values:
            return "(NULL)", {}
        p = {f"{prefix}{i}": v for i, v in enumerate(values)}
        return "(" + ", ".join(f"%({k})s" for k in p) + ")", p

    # ----------------------------------------------------------------------------- notice batches (GP)
    def create_batch(self, meta: dict, allocations: pd.DataFrame, actor: str) -> str:
        t = meta["notice_type"]
        if t not in wf.NOTICE_TYPES:
            raise wf.WorkflowError(f"Unknown notice type {t}")
        if t != "QUARTERLY_REPORT":
            total = round(float(meta["total_amount"]), 2)
            if abs(round(float(allocations["amount"].sum()), 2) - total) > 0.005:
                raise wf.WorkflowError("Allocations do not sum to the batch total")
        bid = _id()
        with self._tx() as cur:
            self._exec(cur, """INSERT INTO {s}.notice_batches (batch_id, fund_id, fund_name, notice_type, effective_date, due_date, as_of_date,
                                 currency, total_amount, allocation_basis, purpose, body, status, created_by, created_at)
                               VALUES (%(b)s, %(f)s, %(fn)s, %(t)s, %(e)s, %(du)s, %(a)s, %(c)s, %(tot)s, %(ba)s, %(p)s, %(body)s, 'DRAFT', %(u)s, %(now)s)""",
                       {"b": bid, "f": meta["fund_id"], "fn": meta["fund_name"], "t": t, "e": _d(meta.get("effective_date")),
                        "du": _d(meta.get("due_date")), "a": _d(meta.get("as_of_date")), "c": meta.get("currency"),
                        "tot": float(meta.get("total_amount") or 0), "ba": meta.get("allocation_basis"), "p": meta.get("purpose"),
                        "body": meta.get("body"), "u": actor, "now": _now()})
            for r in allocations.itertuples(index=False):
                self._exec(cur, """INSERT INTO {s}.notice_allocations (batch_id, investor_id, investor_name, basis_amount, unfunded_before, amount)
                                   VALUES (%(b)s, %(i)s, %(n)s, %(ba)s, %(ub)s, %(a)s)""",
                           {"b": bid, "i": r.investor_id, "n": None if pd.isna(r.investor_name) else str(r.investor_name), "ba": float(getattr(r, "basis_amount", 0) or 0),
                            "ub": float(getattr(r, "unfunded_before", 0) or 0), "a": float(r.amount)})
            self._audit(cur, actor, "CREATE", "notice_batch", bid, {"type": t, "fund": meta["fund_id"], "total": meta.get("total_amount")})
        return bid

    def batches(self, status: str | None = None) -> pd.DataFrame:
        sql = "SELECT * FROM {s}.notice_batches" + (" WHERE status = %(st)s" if status else "") + " ORDER BY created_at DESC"
        return self._rows(sql, {"st": status} if status else None)

    def batch(self, batch_id: str) -> dict:
        df = self._rows("SELECT * FROM {s}.notice_batches WHERE batch_id = %(b)s", {"b": batch_id})
        if df.empty:
            raise wf.WorkflowError("Batch not found")
        return df.iloc[0].to_dict()

    def batch_allocations(self, batch_id: str) -> pd.DataFrame:
        return self._rows("SELECT * FROM {s}.notice_allocations WHERE batch_id = %(b)s ORDER BY amount DESC", {"b": batch_id})

    def approve_batch(self, batch_id: str, actor: str, can_approve: bool) -> None:
        wf.require_approver(can_approve)
        b = self.batch(batch_id)
        wf.require_status(b["status"], ("DRAFT",), "approve")
        wf.require_four_eyes(b["created_by"], actor, "notice batch")
        with self._tx() as cur:
            self._exec(cur, "UPDATE {s}.notice_batches SET status='APPROVED', approved_by=%(u)s, approved_at=%(t)s WHERE batch_id=%(b)s AND status='DRAFT'",
                       {"u": actor, "t": _now(), "b": batch_id})
            self._audit(cur, actor, "APPROVE", "notice_batch", batch_id)

    def cancel_batch(self, batch_id: str, actor: str) -> None:
        b = self.batch(batch_id)
        wf.require_status(b["status"], ("DRAFT", "APPROVED"), "cancel")
        with self._tx() as cur:
            self._exec(cur, "UPDATE {s}.notice_batches SET status='CANCELLED' WHERE batch_id=%(b)s", {"b": batch_id})
            self._audit(cur, actor, "CANCEL", "notice_batch", batch_id)

    def publish_batch(self, batch_id: str, actor: str, can_approve: bool, lp_metrics: dict[str, dict] | None = None) -> int:
        """Create one LP notice per allocation. ``lp_metrics`` (investor_id -> metrics) personalises quarterly reports."""
        wf.require_approver(can_approve)
        b = self.batch(batch_id)
        wf.require_status(b["status"], ("APPROVED",), "publish")
        allocs = self.batch_allocations(batch_id)
        now = _now()
        with self._tx() as cur:
            for a in allocs.to_dict("records"):
                title, body = wf.render_notice(b, a, (lp_metrics or {}).get(a["investor_id"]))
                self._exec(cur, """INSERT INTO {s}.lp_notices (notice_id, batch_id, investor_id, fund_id, fund_name, notice_type, title, body,
                                     amount, currency, effective_date, due_date, published_at)
                                   VALUES (%(n)s, %(b)s, %(i)s, %(f)s, %(fn)s, %(t)s, %(ti)s, %(bo)s, %(a)s, %(c)s, %(e)s, %(d)s, %(p)s)""",
                           {"n": _id(), "b": batch_id, "i": a["investor_id"], "f": b["fund_id"], "fn": b["fund_name"], "t": b["notice_type"],
                            "ti": title, "bo": body, "a": None if b["notice_type"] == "QUARTERLY_REPORT" else float(a["amount"]),
                            "c": b["currency"], "e": _d(b["effective_date"]), "d": _d(b["due_date"]), "p": now})
            self._exec(cur, "UPDATE {s}.notice_batches SET status='PUBLISHED', published_by=%(u)s, published_at=%(t)s WHERE batch_id=%(b)s",
                       {"u": actor, "t": now, "b": batch_id})
            self._audit(cur, actor, "PUBLISH", "notice_batch", batch_id, {"notices": len(allocs)})
        return len(allocs)

    def publish_quarterly_report(self, fund_id: str, fund_name: str, as_of_date, currency: str, investors: pd.DataFrame, actor: str,
                                 can_approve: bool, lp_metrics: dict[str, dict]) -> int:
        """Publish the quarterly report to every LP of the fund. The content control is the four-eyes
        approval of the commentary, so the batch inherits that approval instead of needing a second one."""
        wf.require_approver(can_approve)
        approved = self.commentary_versions(fund_id, as_of_date)
        approved = approved[approved["status"] == "APPROVED"]
        if approved.empty:
            raise wf.WorkflowError("Approve the fund commentary before publishing the quarterly report")
        done = self.batches()
        if not done.empty and ((done["fund_id"] == fund_id) & (done["notice_type"] == "QUARTERLY_REPORT")
                               & (done["as_of_date"].astype(str).str[:10] == _d(as_of_date)) & (done["status"] == "PUBLISHED")).any():
            raise wf.WorkflowError("The quarterly report for this fund and quarter has already been published")
        c = approved.iloc[0]
        meta = {"fund_id": fund_id, "fund_name": fund_name, "notice_type": "QUARTERLY_REPORT", "as_of_date": as_of_date,
                "currency": currency, "total_amount": 0, "body": c["text"]}
        bid = self.create_batch(meta, investors[["investor_id", "investor_name"]].assign(amount=0.0), actor)
        with self._tx() as cur:
            self._exec(cur, "UPDATE {s}.notice_batches SET status='APPROVED', approved_by=%(u)s, approved_at=%(t)s WHERE batch_id=%(b)s",
                       {"u": c["approved_by"], "t": str(c["approved_at"]), "b": bid})
        n = self.publish_batch(bid, actor, can_approve, lp_metrics)
        self.sign(fund_id, as_of_date, "REPORT_PUBLISHED", actor, f"{n} LPs")
        return n

    def batch_acknowledgements(self, batch_id: str) -> pd.DataFrame:
        return self._rows("SELECT investor_id, title, amount, acknowledged_by, acknowledged_at FROM {s}.lp_notices WHERE batch_id = %(b)s ORDER BY investor_id",
                          {"b": batch_id})

    # ----------------------------------------------------------------------------- notices (LP)
    def notices_for(self, investor_ids) -> pd.DataFrame:
        frag, p = self._in("i", investor_ids)
        return self._rows(f"SELECT * FROM {{s}}.lp_notices WHERE investor_id IN {frag} ORDER BY published_at DESC", p)

    def acknowledge(self, notice_id: str, allowed_investors, actor: str) -> None:
        n = self._rows("SELECT investor_id, acknowledged_at FROM {s}.lp_notices WHERE notice_id = %(n)s", {"n": notice_id})
        if n.empty or n["investor_id"].iloc[0] not in set(allowed_investors):
            raise wf.WorkflowError("Notice not found")
        with self._tx() as cur:
            self._exec(cur, "UPDATE {s}.lp_notices SET acknowledged_by=%(u)s, acknowledged_at=%(t)s WHERE notice_id=%(n)s AND acknowledged_at IS NULL",
                       {"u": actor, "t": _now(), "n": notice_id})
            self._audit(cur, actor, "ACKNOWLEDGE", "lp_notice", notice_id)

    # ----------------------------------------------------------------------------- LP service requests
    def create_request(self, investor_id: str, allowed_investors, category: str, subject: str, body: str, actor: str,
                       fund_id: str | None = None, priority: str = "NORMAL") -> str:
        if investor_id not in set(allowed_investors):
            raise wf.WorkflowError("You are not entitled to raise requests for this investor")
        if not subject.strip() or not body.strip():
            raise wf.WorkflowError("Subject and message are required")
        rid, now = _id(), _now()
        with self._tx() as cur:
            self._exec(cur, """INSERT INTO {s}.lp_requests (request_id, investor_id, fund_id, category, subject, priority, status, created_by, created_at, updated_at)
                               VALUES (%(r)s, %(i)s, %(f)s, %(c)s, %(su)s, %(p)s, 'OPEN', %(u)s, %(t)s, %(t)s)""",
                       {"r": rid, "i": investor_id, "f": fund_id, "c": category, "su": subject.strip()[:200], "p": priority, "u": actor, "t": now})
            self._exec(cur, "INSERT INTO {s}.lp_request_messages (message_id, request_id, author, author_side, body, created_at) VALUES (%(m)s, %(r)s, %(u)s, 'LP', %(b)s, %(t)s)",
                       {"m": _id(), "r": rid, "u": actor, "b": body.strip(), "t": now})
            self._audit(cur, actor, "CREATE", "lp_request", rid, {"investor": investor_id, "category": category})
        return rid

    def requests(self, investor_ids=None, status: str | None = None) -> pd.DataFrame:
        where, p = [], {}
        if investor_ids is not None:
            frag, p = self._in("i", investor_ids)
            where.append(f"investor_id IN {frag}")
        if status:
            where.append("status = %(st)s")
            p["st"] = status
        sql = "SELECT * FROM {s}.lp_requests" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY updated_at DESC"
        return self._rows(sql, p)

    def messages(self, request_id: str, allowed_investors=None) -> pd.DataFrame:
        self._check_request(request_id, allowed_investors)
        return self._rows("SELECT * FROM {s}.lp_request_messages WHERE request_id = %(r)s ORDER BY created_at", {"r": request_id})

    def _check_request(self, request_id: str, allowed_investors) -> dict:
        r = self._rows("SELECT * FROM {s}.lp_requests WHERE request_id = %(r)s", {"r": request_id})
        if r.empty or (allowed_investors is not None and r["investor_id"].iloc[0] not in set(allowed_investors)):
            raise wf.WorkflowError("Request not found")
        return r.iloc[0].to_dict()

    def reply(self, request_id: str, body: str, actor: str, side: str, allowed_investors=None, new_status: str | None = None) -> None:
        if side not in ("LP", "GP"):
            raise wf.WorkflowError("Invalid side")
        if not body.strip():
            raise wf.WorkflowError("Message is empty")
        req = self._check_request(request_id, allowed_investors if side == "LP" else None)
        status = new_status or ("OPEN" if side == "LP" and req["status"] in ("AWAITING_LP", "RESOLVED") else req["status"])
        if status not in wf.REQUEST_STATUSES:
            raise wf.WorkflowError("Invalid status")
        now = _now()
        with self._tx() as cur:
            self._exec(cur, "INSERT INTO {s}.lp_request_messages (message_id, request_id, author, author_side, body, created_at) VALUES (%(m)s, %(r)s, %(u)s, %(sd)s, %(b)s, %(t)s)",
                       {"m": _id(), "r": request_id, "u": actor, "sd": side, "b": body.strip(), "t": now})
            self._exec(cur, "UPDATE {s}.lp_requests SET status=%(st)s, updated_at=%(t)s, resolved_at=%(ra)s WHERE request_id=%(r)s",
                       {"st": status, "t": now, "ra": now if status == "RESOLVED" else None, "r": request_id})
            self._audit(cur, actor, "REPLY", "lp_request", request_id, {"side": side, "status": status})

    def update_request(self, request_id: str, actor: str, status: str | None = None, assigned_to: str | None = None) -> None:
        req = self._check_request(request_id, None)
        status = status or req["status"]
        if status not in wf.REQUEST_STATUSES:
            raise wf.WorkflowError("Invalid status")
        now = _now()
        with self._tx() as cur:
            self._exec(cur, "UPDATE {s}.lp_requests SET status=%(st)s, assigned_to=%(a)s, updated_at=%(t)s, resolved_at=%(ra)s WHERE request_id=%(r)s",
                       {"st": status, "a": assigned_to if assigned_to is not None else req["assigned_to"], "t": now,
                        "ra": now if status == "RESOLVED" else None, "r": request_id})
            self._audit(cur, actor, "UPDATE", "lp_request", request_id, {"status": status, "assigned_to": assigned_to})

    # ----------------------------------------------------------------------------- quarter close
    def commentary_versions(self, fund_id: str, as_of_date) -> pd.DataFrame:
        return self._rows("SELECT * FROM {s}.fund_commentary WHERE fund_id=%(f)s AND as_of_date=%(a)s ORDER BY version DESC",
                          {"f": fund_id, "a": _d(as_of_date)})

    def save_commentary(self, fund_id: str, as_of_date, text: str, source: str, actor: str) -> str:
        if not text.strip():
            raise wf.WorkflowError("Commentary is empty")
        versions = self.commentary_versions(fund_id, as_of_date)
        if (versions["status"] == "APPROVED").any():
            raise wf.WorkflowError("Commentary for this quarter is already approved")
        cid = _id()
        with self._tx() as cur:
            self._exec(cur, """INSERT INTO {s}.fund_commentary (commentary_id, fund_id, as_of_date, version, text, source, status, edited_by, edited_at)
                               VALUES (%(c)s, %(f)s, %(a)s, %(v)s, %(tx)s, %(src)s, 'DRAFT', %(u)s, %(t)s)""",
                       {"c": cid, "f": fund_id, "a": _d(as_of_date), "v": int(versions["version"].max()) + 1 if len(versions) else 1,
                        "tx": text.strip(), "src": source, "u": actor, "t": _now()})
            self._audit(cur, actor, "SAVE", "fund_commentary", cid, {"fund": fund_id, "source": source})
        return cid

    def approve_commentary(self, commentary_id: str, actor: str, can_approve: bool) -> None:
        wf.require_approver(can_approve)
        c = self._rows("SELECT * FROM {s}.fund_commentary WHERE commentary_id=%(c)s", {"c": commentary_id})
        if c.empty:
            raise wf.WorkflowError("Commentary not found")
        c = c.iloc[0].to_dict()
        wf.require_status(c["status"], ("DRAFT",), "approve")
        latest = self.commentary_versions(c["fund_id"], c["as_of_date"])["version"].max()
        if int(c["version"]) != int(latest):
            raise wf.WorkflowError("Only the latest version can be approved")
        wf.require_four_eyes(c["edited_by"], actor, "commentary")
        with self._tx() as cur:
            self._exec(cur, "UPDATE {s}.fund_commentary SET status='APPROVED', approved_by=%(u)s, approved_at=%(t)s WHERE commentary_id=%(c)s",
                       {"u": actor, "t": _now(), "c": commentary_id})
            self._sign(cur, c["fund_id"], c["as_of_date"], "COMMENTARY_APPROVED", actor, f"version {c['version']}")
            self._audit(cur, actor, "APPROVE", "fund_commentary", commentary_id)

    def signoffs(self, fund_id: str, as_of_date) -> pd.DataFrame:
        return self._rows("SELECT * FROM {s}.quarter_close_signoffs WHERE fund_id=%(f)s AND as_of_date=%(a)s", {"f": fund_id, "a": _d(as_of_date)})

    def _sign(self, cur, fund_id, as_of_date, step, actor, note) -> None:
        self._exec(cur, "DELETE FROM {s}.quarter_close_signoffs WHERE fund_id=%(f)s AND as_of_date=%(a)s AND step=%(st)s",
                   {"f": fund_id, "a": _d(as_of_date), "st": step})
        self._exec(cur, "INSERT INTO {s}.quarter_close_signoffs (fund_id, as_of_date, step, signed_by, signed_at, note) VALUES (%(f)s, %(a)s, %(st)s, %(u)s, %(t)s, %(n)s)",
                   {"f": fund_id, "a": _d(as_of_date), "st": step, "u": actor, "t": _now(), "n": note})

    def sign(self, fund_id: str, as_of_date, step: str, actor: str, note: str = "") -> None:
        if step not in wf.CLOSE_STEPS:
            raise wf.WorkflowError("Unknown step")
        with self._tx() as cur:
            self._sign(cur, fund_id, as_of_date, step, actor, note)
            self._audit(cur, actor, "SIGN_OFF", "quarter_close", f"{fund_id}:{_d(as_of_date)}", {"step": step})

    # ----------------------------------------------------------------------------- credit actions
    def add_credit_action(self, loan_id: str, fund_id: str, borrower_name: str, action_type: str, body: str, actor: str,
                          proposed_rating: int | None = None) -> str:
        if action_type not in wf.CREDIT_ACTION_TYPES:
            raise wf.WorkflowError("Unknown action type")
        if action_type == "RATING_OVERRIDE_PROPOSAL" and proposed_rating not in (1, 2, 3, 4, 5):
            raise wf.WorkflowError("A proposed rating between 1 and 5 is required")
        aid = _id()
        with self._tx() as cur:
            self._exec(cur, """INSERT INTO {s}.credit_actions (action_id, loan_id, fund_id, borrower_name, action_type, proposed_rating, body, status, created_by, created_at)
                               VALUES (%(a)s, %(l)s, %(f)s, %(b)s, %(t)s, %(r)s, %(bo)s, 'OPEN', %(u)s, %(n)s)""",
                       {"a": aid, "l": loan_id, "f": fund_id, "b": borrower_name, "t": action_type, "r": proposed_rating, "bo": body, "u": actor, "n": _now()})
            self._audit(cur, actor, "CREATE", "credit_action", aid, {"loan": loan_id, "type": action_type})
        return aid

    def credit_actions(self, loan_id: str | None = None) -> pd.DataFrame:
        if loan_id:
            return self._rows("SELECT * FROM {s}.credit_actions WHERE loan_id=%(l)s ORDER BY created_at DESC", {"l": loan_id})
        return self._rows("SELECT * FROM {s}.credit_actions ORDER BY created_at DESC")

    # ----------------------------------------------------------------------------- audit
    def audit(self, limit: int = 200) -> pd.DataFrame:
        return self._rows(f"SELECT * FROM {{s}}.audit_log ORDER BY created_at DESC LIMIT {int(limit)}")
