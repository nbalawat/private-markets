"""Business rules and the operational store behind the LP portal and GP workbench (SQLite backend)."""

import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "apps", "pm_platform"))
from pmapp import workflows as wf  # noqa: E402
from pmapp.ops_store import OpsStore, SQLiteConnector  # noqa: E402

LPS = pd.DataFrame(
    {
        "investor_id": ["LP001", "LP002", "LP003"],
        "investor_name": ["Alpha Pension", "Beta Endowment", "Gamma Family Office"],
        "commitment": [50e6, 30e6, 20e6],
        "paid_in": [40e6, 24e6, 16e6],
        "unfunded": [10e6, 6e6, 4e6],
    }
)


def test_allocation_is_pro_rata_and_exact_to_the_cent():
    alloc, warnings = wf.allocate(1_000_000.01, LPS, "COMMITMENT", "CAPITAL_CALL")
    assert warnings == []
    assert round(alloc["amount"].sum(), 2) == 1_000_000.01
    a = alloc.set_index("investor_id")["amount"]
    assert a["LP001"] == pytest.approx(500_000.0, abs=0.011)
    assert a["LP002"] == pytest.approx(300_000.0, abs=0.011)
    assert all((alloc["amount"] * 100).round(6) % 1 == 0)


def test_largest_remainder_with_awkward_split():
    lps = LPS.assign(commitment=[1.0, 1.0, 1.0])
    alloc, _ = wf.allocate(100.00, lps, "COMMITMENT", "DISTRIBUTION")
    assert sorted(alloc["amount"].tolist()) == [33.33, 33.33, 33.34]
    assert alloc.loc[alloc["amount"] == 33.34, "investor_id"].iloc[0] == "LP001"  # deterministic tie-break


def test_call_exceeding_unfunded_is_flagged():
    _, warnings = wf.allocate(25e6, LPS, "COMMITMENT", "CAPITAL_CALL")
    assert any("exceeds total unfunded" in w for w in warnings)


@pytest.mark.parametrize("total", [0, -5, float("nan")])
def test_invalid_amount_rejected(total):
    with pytest.raises(wf.WorkflowError):
        wf.allocate(total, LPS, "COMMITMENT", "CAPITAL_CALL")


def test_four_eyes():
    with pytest.raises(wf.WorkflowError):
        wf.require_four_eyes("a@x.com", "A@x.com ")
    wf.require_four_eyes("a@x.com", "b@x.com")


@pytest.fixture()
def store(tmp_path):
    s = OpsStore(SQLiteConnector(str(tmp_path / "ops.sqlite")), app="test")
    s.migrate()
    return s


def _batch(store, creator="analyst@gp"):
    alloc, _ = wf.allocate(3_000_000, LPS, "COMMITMENT", "CAPITAL_CALL")
    meta = {"fund_id": "F001", "fund_name": "Fund I", "notice_type": "CAPITAL_CALL", "effective_date": "2026-10-15",
            "due_date": "2026-10-25", "currency": "USD", "total_amount": 3_000_000, "allocation_basis": "COMMITMENT", "purpose": "New investment"}
    return store.create_batch(meta, alloc, creator)


def test_unnamed_allocation_is_stored_without_a_name(store):
    """The GP's own commitment (e.g. GP001) has no investor-master name: store NULL, never the text 'NaN'."""
    alloc, _ = wf.allocate(3_000_000, LPS, "COMMITMENT", "CAPITAL_CALL")
    alloc.loc[alloc.index[0], "investor_name"] = float("nan")
    meta = {"fund_id": "F001", "fund_name": "Fund I", "notice_type": "CAPITAL_CALL", "effective_date": "2026-10-15",
            "due_date": "2026-10-25", "currency": "USD", "total_amount": 3_000_000, "allocation_basis": "COMMITMENT", "purpose": "New investment"}
    bid = store.create_batch(meta, alloc, "analyst@gp")
    names = store.batch_allocations(bid)["investor_name"].tolist()
    assert "NaN" not in names and "nan" not in names
    assert sum(n is None or n != n for n in names) == 1


def test_notice_lifecycle_with_four_eyes_and_lp_scoping(store):
    bid = _batch(store)
    with pytest.raises(wf.WorkflowError):  # analyst cannot approve
        store.approve_batch(bid, "analyst@gp", can_approve=False)
    with pytest.raises(wf.WorkflowError):  # creator cannot approve own batch
        store.approve_batch(bid, "analyst@gp", can_approve=True)
    with pytest.raises(wf.WorkflowError):  # cannot publish a draft
        store.publish_batch(bid, "ir@gp", can_approve=True)
    store.approve_batch(bid, "ir@gp", can_approve=True)
    assert store.publish_batch(bid, "ir@gp", can_approve=True) == 3
    assert store.batch(bid)["status"] == "PUBLISHED"

    mine = store.notices_for(["LP002"])
    assert len(mine) == 1 and mine["amount"].iloc[0] == pytest.approx(900_000)
    assert "due 2026-10-25" in mine["title"].iloc[0]
    with pytest.raises(wf.WorkflowError):  # LP002 cannot acknowledge LP001's notice
        store.acknowledge(store.notices_for(["LP001"])["notice_id"].iloc[0], ["LP002"], "lp2@x")
    store.acknowledge(mine["notice_id"].iloc[0], ["LP002"], "lp2@x")
    acks = store.batch_acknowledgements(bid)
    assert acks["acknowledged_at"].notna().sum() == 1
    assert set(store.audit()["action"]) >= {"CREATE", "APPROVE", "PUBLISH", "ACKNOWLEDGE"}


def test_requests_are_scoped_to_entitled_investors(store):
    with pytest.raises(wf.WorkflowError):
        store.create_request("LP001", ["LP002"], "Other", "Hi", "msg", "lp2@x")
    rid = store.create_request("LP002", ["LP002"], "Capital account", "Q3 statement", "Please resend", "lp2@x", fund_id="F001")
    store.reply(rid, "Sent again", "ir@gp", "GP", new_status="AWAITING_LP")
    assert store.requests(["LP002"])["status"].iloc[0] == "AWAITING_LP"
    store.reply(rid, "Thanks, received", "lp2@x", "LP", allowed_investors=["LP002"])
    assert store.requests(["LP002"])["status"].iloc[0] == "OPEN"  # LP reply re-opens
    with pytest.raises(wf.WorkflowError):
        store.messages(rid, allowed_investors=["LP001"])
    assert len(store.messages(rid, allowed_investors=["LP002"])) == 3
    assert store.requests(["LP001"]).empty


def test_commentary_versions_and_approval(store):
    c1 = store.save_commentary("F001", "2026-09-30", "Draft one", "TEMPLATE", "analyst@gp")
    c2 = store.save_commentary("F001", "2026-09-30", "Draft two", "EDITED", "analyst@gp")
    with pytest.raises(wf.WorkflowError):  # only latest version
        store.approve_commentary(c1, "ir@gp", True)
    with pytest.raises(wf.WorkflowError):  # four-eyes
        store.approve_commentary(c2, "analyst@gp", True)
    store.approve_commentary(c2, "ir@gp", True)
    assert "COMMENTARY_APPROVED" in set(store.signoffs("F001", "2026-09-30")["step"])
    with pytest.raises(wf.WorkflowError):  # frozen after approval
        store.save_commentary("F001", "2026-09-30", "late edit", "EDITED", "analyst@gp")


def test_quarterly_report_is_personalised(store):
    alloc = LPS[["investor_id", "investor_name"]].assign(amount=0.0)
    meta = {"fund_id": "F001", "fund_name": "Fund I", "notice_type": "QUARTERLY_REPORT", "as_of_date": "2026-09-30",
            "currency": "USD", "body": "Commentary text."}
    bid = store.create_batch(meta, alloc, "analyst@gp")
    store.approve_batch(bid, "ir@gp", True)
    store.publish_batch(bid, "ir@gp", True, lp_metrics={"LP001": {"commitment": 50e6, "paid_in": 40e6, "distributed": 10e6, "nav": 45e6, "irr": 0.12, "tvpi": 1.38, "dpi": 0.25}})
    n = store.notices_for(["LP001"]).iloc[0]
    assert n["title"] == "Q3 2026 quarterly report - Fund I"
    assert "Net IRR 12.0%" in n["body"] and n["amount"] is None


def test_credit_action_validation(store):
    with pytest.raises(wf.WorkflowError):
        store.add_credit_action("L1", "F010", "Borrower", "RATING_OVERRIDE_PROPOSAL", "worse", "a@gp", proposed_rating=7)
    store.add_credit_action("L1", "F010", "Borrower", "RATING_OVERRIDE_PROPOSAL", "ICR below 1.2x", "a@gp", proposed_rating=4)
    assert store.credit_actions("L1")["proposed_rating"].iloc[0] == 4


def test_postgres_ddl_renders_schema_qualified():
    class PG:
        dialect = "postgres"

    stmts = OpsStore(PG(), "pm_ops").ddl_statements()
    assert stmts[0] == "CREATE SCHEMA IF NOT EXISTS pm_ops"
    assert any(s.startswith("CREATE INDEX IF NOT EXISTS ix_lp_notices_investor ON pm_ops.lp_notices") for s in stmts)
    assert all("{s}" not in s for s in stmts)
