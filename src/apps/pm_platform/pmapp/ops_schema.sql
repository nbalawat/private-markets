-- Operational (OLTP) schema for the LP portal and GP workbench.
-- Lives in Lakebase (managed Postgres); registered in Unity Catalog as a database catalog so the
-- same rows are queryable from SQL warehouses, dashboards and Genie. Portable to SQLite for local mode.
-- {s} = schema name. One statement per ';'.

CREATE TABLE IF NOT EXISTS {s}.notice_batches (
  batch_id TEXT PRIMARY KEY,
  fund_id TEXT NOT NULL,
  fund_name TEXT,
  notice_type TEXT NOT NULL,            -- CAPITAL_CALL | DISTRIBUTION | QUARTERLY_REPORT
  effective_date DATE,
  due_date DATE,
  as_of_date DATE,
  currency TEXT,
  total_amount NUMERIC(20,2),
  allocation_basis TEXT,                -- COMMITMENT | UNFUNDED | PAID_IN
  purpose TEXT,
  body TEXT,
  status TEXT NOT NULL,                 -- DRAFT | APPROVED | PUBLISHED | CANCELLED
  created_by TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL,
  approved_by TEXT,
  approved_at TIMESTAMP,
  published_by TEXT,
  published_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS {s}.notice_allocations (
  batch_id TEXT NOT NULL,
  investor_id TEXT NOT NULL,
  investor_name TEXT,
  basis_amount NUMERIC(20,2),
  unfunded_before NUMERIC(20,2),
  amount NUMERIC(20,2) NOT NULL,
  PRIMARY KEY (batch_id, investor_id)
);

CREATE TABLE IF NOT EXISTS {s}.lp_notices (
  notice_id TEXT PRIMARY KEY,
  batch_id TEXT,
  investor_id TEXT NOT NULL,
  fund_id TEXT,
  fund_name TEXT,
  notice_type TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT,
  amount NUMERIC(20,2),
  currency TEXT,
  effective_date DATE,
  due_date DATE,
  published_at TIMESTAMP NOT NULL,
  acknowledged_by TEXT,
  acknowledged_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_lp_notices_investor ON {s}.lp_notices (investor_id);

CREATE TABLE IF NOT EXISTS {s}.lp_requests (
  request_id TEXT PRIMARY KEY,
  investor_id TEXT NOT NULL,
  fund_id TEXT,
  category TEXT NOT NULL,
  subject TEXT NOT NULL,
  priority TEXT NOT NULL,               -- NORMAL | HIGH
  status TEXT NOT NULL,                 -- OPEN | IN_PROGRESS | AWAITING_LP | RESOLVED
  created_by TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL,
  assigned_to TEXT,
  updated_at TIMESTAMP NOT NULL,
  resolved_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_lp_requests_investor ON {s}.lp_requests (investor_id);

CREATE TABLE IF NOT EXISTS {s}.lp_request_messages (
  message_id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL,
  author TEXT NOT NULL,
  author_side TEXT NOT NULL,            -- LP | GP
  body TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_lp_request_messages_request ON {s}.lp_request_messages (request_id);

CREATE TABLE IF NOT EXISTS {s}.fund_commentary (
  commentary_id TEXT PRIMARY KEY,
  fund_id TEXT NOT NULL,
  as_of_date DATE NOT NULL,
  version INTEGER NOT NULL,
  text TEXT NOT NULL,
  source TEXT NOT NULL,                 -- AI | TEMPLATE | EDITED
  status TEXT NOT NULL,                 -- DRAFT | APPROVED
  edited_by TEXT NOT NULL,
  edited_at TIMESTAMP NOT NULL,
  approved_by TEXT,
  approved_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_fund_commentary_fund ON {s}.fund_commentary (fund_id, as_of_date);

CREATE TABLE IF NOT EXISTS {s}.quarter_close_signoffs (
  fund_id TEXT NOT NULL,
  as_of_date DATE NOT NULL,
  step TEXT NOT NULL,                   -- NAV_REVIEWED | DQ_REVIEWED | COMMENTARY_APPROVED | REPORT_PUBLISHED
  signed_by TEXT NOT NULL,
  signed_at TIMESTAMP NOT NULL,
  note TEXT,
  PRIMARY KEY (fund_id, as_of_date, step)
);

CREATE TABLE IF NOT EXISTS {s}.credit_actions (
  action_id TEXT PRIMARY KEY,
  loan_id TEXT NOT NULL,
  fund_id TEXT,
  borrower_name TEXT,
  action_type TEXT NOT NULL,            -- NOTE | ADD_TO_WATCHLIST | RATING_OVERRIDE_PROPOSAL | WAIVER_DECISION
  proposed_rating INTEGER,
  body TEXT,
  status TEXT NOT NULL,                 -- OPEN | CLOSED
  created_by TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_credit_actions_loan ON {s}.credit_actions (loan_id);

CREATE TABLE IF NOT EXISTS {s}.audit_log (
  event_id TEXT PRIMARY KEY,
  actor TEXT NOT NULL,
  app TEXT NOT NULL,
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id TEXT,
  detail TEXT,
  created_at TIMESTAMP NOT NULL
);
