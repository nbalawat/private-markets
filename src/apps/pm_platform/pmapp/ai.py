"""Databricks AI inside the apps.

* ``draft_commentary`` - AI Functions (``ai_query``) on the SQL warehouse, run as the user; falls back to a
  deterministic template when AI Functions / the serving endpoint are unavailable (and in local mode).
* ``ask_genie`` - AI/BI Genie Conversation API, on behalf of the user, so Genie answers only from data the
  user is entitled to. Returns text, generated SQL and the result table.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from . import workflows as wf

_ENDPOINT = re.compile(r"^[A-Za-z0-9_\-.]+$")


def draft_commentary(backend, settings, metrics: dict) -> tuple[str, str]:
    """Returns (text, source) where source is AI or TEMPLATE."""
    if not settings.is_local and _ENDPOINT.match(settings.serving_model or ""):
        try:
            df = backend.query(f"SELECT ai_query('{settings.serving_model}', :prompt) AS t", {"prompt": wf.commentary_prompt(metrics)})
            text = str(df["t"].iloc[0] or "").strip()
            if text:
                return text, "AI"
        except Exception:  # noqa: BLE001 - endpoint missing / AI Functions disabled -> template
            pass
    return wf.template_commentary(metrics), "TEMPLATE"


@dataclass
class GenieAnswer:
    conversation_id: str | None
    text: str = ""
    sql: str | None = None
    description: str | None = None
    table: pd.DataFrame | None = None
    suggested: list[str] = field(default_factory=list)


def genie_available(settings, user_token: str | None) -> tuple[bool, str]:
    if settings.is_local:
        return False, "Genie runs on Databricks only - deploy the apps to ask questions in natural language."
    if not settings.genie_space_id:
        return False, "No Genie space configured - run job pm_distribution (task genie_space) and set the bundle variable genie_space_id."
    if not user_token:
        return False, "Enable on-behalf-of-user authorization for this app so Genie answers with your own permissions."
    return True, ""


def ask_genie(settings, user_token: str, question: str, conversation_id: str | None = None) -> GenieAnswer:
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.core import Config

    w = WorkspaceClient(host=Config().host, token=user_token, auth_type="pat")
    space = settings.genie_space_id
    if conversation_id:
        msg = w.genie.create_message_and_wait(space, conversation_id, question)
    else:
        msg = w.genie.start_conversation_and_wait(space, question)
    conv = msg.conversation_id
    mid = getattr(msg, "message_id", None) or getattr(msg, "id", None)
    ans = GenieAnswer(conversation_id=conv)
    for att in msg.attachments or []:
        if getattr(att, "text", None) and att.text.content:
            ans.text += att.text.content + "\n"
        if getattr(att, "query", None):
            ans.sql, ans.description = att.query.query, att.query.description
            try:
                res = w.genie.get_message_attachment_query_result(space, conv, mid, att.attachment_id)
                sr = res.statement_response
                cols = [c.name for c in sr.manifest.schema.columns]
                ans.table = pd.DataFrame(sr.result.data_array or [], columns=cols)
            except Exception:  # noqa: BLE001
                ans.table = None
        if getattr(att, "suggested_questions", None):
            ans.suggested = list(getattr(att.suggested_questions, "questions", []) or [])
    if msg.error and not (ans.text or ans.sql):
        ans.text = f"Genie could not answer: {msg.error}"
    return ans
