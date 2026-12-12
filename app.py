"""Aide - Streamlit chat UI with human-in-the-loop approvals.   Run:  streamlit run app.py"""
import asyncio
import json
import os
import sys
import threading
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from aide.agent_core import build_agent, msg_text, pending_interrupts
from aide.db import DB_PATH, conn

st.set_page_config(page_title="Aide - Employee Assistant", page_icon="🤖", layout="wide")

TOOL_LABELS = {
    "get_my_profile": "Looked up your profile", "get_leave_balance": "Checked leave balance",
    "check_leave_request": "Validated leave request", "apply_leave": "Submit leave request",
    "list_my_leaves": "Listed your leaves", "list_holidays": "Checked holidays",
    "get_timesheet": "Read timesheet", "log_hours": "Log hours", "move_hours": "Move hours",
    "submit_timesheet": "Submit timesheet", "list_projects": "Listed project codes",
    "create_ticket": "Create helpdesk ticket", "list_my_tickets": "Listed your tickets",
    "search_policies": "Searched policy documents", "email_my_manager": "Email your manager",
    "email_me": "Email you a summary",
}
FIELD_LABELS = {"leave_type": "Leave type", "start_date": "From", "end_date": "To", "reason": "Reason",
                "work_date": "Date", "project": "Project", "hours": "Hours", "week_start": "Week of",
                "from_project": "From project", "to_project": "To project", "dept": "Department",
                "category": "Category", "priority": "Priority", "description": "Description"}
EXAMPLES = ["How many leaves do I have left?",
            "Apply earned leave from Dec 28 to Dec 30 for a family trip",
            "Can I carry forward unused leave?",
            "Show my timesheet for this week",
            "My VPN keeps disconnecting every few minutes",
            "I clicked a suspicious link in an email"]


# ---------- async bridge: one background event loop that owns the MCP sessions ----------
@st.cache_resource
def get_loop():
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    return loop


def run(coro):
    return asyncio.run_coroutine_threadsafe(coro, get_loop()).result()


@st.cache_resource(show_spinner="Starting Aide and its tools...")
def get_agent(employee_id: str):
    return run(build_agent(employee_id))


# ---------- DB helpers (read-only, for the sidebar / activity tab) ----------
def q(sql, args=()):
    with conn() as db:
        return pd.read_sql_query(sql, db, params=args)


if not DB_PATH.exists():
    st.error("Database not found. Run `python -m aide.init_db` first.")
    st.stop()

employees = q("SELECT id, name, role FROM employees ORDER BY id")

# ---------- sidebar: simulated login ----------
with st.sidebar:
    st.title("🤖 Aide")
    st.caption("Your HR, IT & admin assistant")
    emp_id = st.selectbox("Signed in as (simulated SSO)", employees["id"],
                          format_func=lambda i: f"{employees.set_index('id').loc[i, 'name']} ({i})")
    me = q("""SELECT e.name, e.role, e.department, m.name AS manager FROM employees e
              LEFT JOIN employees m ON e.manager_id = m.id WHERE e.id = ?""", (emp_id,)).iloc[0]
    st.markdown(f"**{me['name']}**  \n{me['role']} · {me['department']}  \nManager: {me['manager'] or '-'}")

    st.divider()
    st.subheader("Leave balance")
    bal = q("SELECT leave_type, balance FROM leave_balances WHERE employee_id=?", (emp_id,))
    cols = st.columns(3)
    for c, (_, r) in zip(cols, bal.iterrows()):
        c.metric(r["leave_type"].title(), f"{r['balance']:g}")

    st.divider()
    if st.button("➕ New chat", use_container_width=True):
        st.session_state.setdefault("threads", {})[emp_id] = str(uuid.uuid4())
        st.session_state.pop("decisions", None)
        st.rerun()
    st.markdown("**Try asking**")
    for ex in EXAMPLES:
        if st.button(ex, key=f"ex-{ex}", use_container_width=True):
            st.session_state["queued"] = ex
    mode = "🟡 dry run (emails only logged)" if os.getenv("EMAIL_DRY_RUN", "true").lower() != "false" \
        else "🟢 live Gmail (redirected to test inbox)"
    st.caption(f"Email mode: {mode}")

threads = st.session_state.setdefault("threads", {})
thread_id = threads.setdefault(emp_id, str(uuid.uuid4()))
cfg = {"configurable": {"thread_id": thread_id}}

try:
    agent = get_agent(emp_id)
except Exception as e:  # missing API key, bad install, etc.
    st.error(f"Could not start the agent: {e}")
    st.stop()


# ---------- rendering helpers ----------
def pretty_args(args: dict):
    rows = [{"Field": FIELD_LABELS.get(k, k), "Value": str(v)} for k, v in args.items() if v not in ("", None)]
    st.table(pd.DataFrame(rows).set_index("Field")) if rows else st.caption("No details.")


def render_transcript(messages):
    results = {m.tool_call_id: msg_text(m) for m in messages if isinstance(m, ToolMessage)}
    for m in messages:
        if isinstance(m, HumanMessage):
            with st.chat_message("user"):
                st.markdown(msg_text(m))
        elif isinstance(m, AIMessage):
            text = msg_text(m)
            if not text and not m.tool_calls:
                continue
            with st.chat_message("assistant", avatar="🤖"):
                for tc in m.tool_calls:
                    res = results.get(tc["id"])
                    if res is None:
                        icon = "⏳"
                    elif res.startswith("REJECTED"):
                        icon = "⛔"
                    else:
                        icon = "✅"
                    with st.expander(f"{icon} {TOOL_LABELS.get(tc['name'], tc['name'])}", expanded=False):
                        st.caption("Input")
                        st.code(json.dumps(tc["args"], indent=2), language="json")
                        if res is not None:
                            st.caption("Result")
                            st.code(res[:1500])
                if text:
                    st.markdown(text)


def approval_card(intr, key: str):
    p = intr.value
    tool, args = p["tool"], dict(p["args"])
    decided = st.session_state.setdefault("decisions", {}).get(key)
    with st.container(border=True):
        st.markdown(f"#### 🛡️ Approval needed: {TOOL_LABELS.get(tool, tool)}")
        st.caption("Aide will not do this until you approve.")
        edited = dict(args)
        if tool in ("email_my_manager", "email_me"):
            edited["subject"] = st.text_input("Subject", args.get("subject", ""), key=f"s-{key}", disabled=bool(decided))
            edited["body"] = st.text_area("Message (you can edit it)", args.get("body", ""), height=180,
                                          key=f"b-{key}", disabled=bool(decided))
        else:
            pretty_args(args)
        if decided:
            st.info("Decision recorded: " + ("✅ approved" if decided["approved"] else "⛔ rejected"))
            return
        reason = st.text_input("Reason (only used if you reject)", key=f"r-{key}", placeholder="optional")
        c1, c2, _ = st.columns([1, 1, 3])
        if c1.button("✅ Approve", key=f"a-{key}", type="primary", use_container_width=True):
            st.session_state["decisions"][key] = {"approved": True, "edited_args": edited if edited != args else None}
            st.rerun()
        if c2.button("⛔ Reject", key=f"x-{key}", use_container_width=True):
            st.session_state["decisions"][key] = {"approved": False, "reason": reason}
            st.rerun()


# ---------- conversation state (single source of truth = LangGraph checkpoint) ----------
state = run(agent.aget_state(cfg))
messages = state.values.get("messages", []) if state.values else []
pending = pending_interrupts(state)

chat_tab, activity_tab = st.tabs(["💬 Chat", "📋 My activity"])

with chat_tab:
    if not messages:
        st.info(f"Hi {me['name'].split()[0]}! I can check leave balances, apply for leave, file timesheets, "
                "answer policy questions, raise IT tickets and email your manager. Anything that changes data "
                "will ask for your approval first.")
    render_transcript(messages)

    if pending:
        keys = [f"{thread_id}-{getattr(i, 'id', None) or n}" for n, i in enumerate(pending)]
        for intr, key in zip(pending, keys):
            approval_card(intr, key)
        decisions = st.session_state.get("decisions", {})
        if all(k in decisions for k in keys):
            resume = decisions[keys[0]] if len(pending) == 1 else \
                {getattr(i, "id", None): decisions[k] for i, k in zip(pending, keys)}
            st.session_state["decisions"] = {}
            with st.spinner("Aide is working..."):
                try:
                    run(agent.ainvoke(Command(resume=resume), cfg))
                except Exception as e:
                    st.error(f"Something went wrong: {e}")
                    st.stop()
            st.rerun()

# chat_input at top level => pinned to the bottom of the page
prompt = st.chat_input("Ask Aide... (e.g. 'apply leave next Friday')", disabled=bool(pending)) \
    or st.session_state.pop("queued", None)
if prompt and not pending:
    with chat_tab:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.spinner("Aide is thinking..."):
            try:
                run(agent.ainvoke({"messages": [HumanMessage(prompt)]}, cfg))
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                st.stop()
    st.rerun()

with activity_tab:
    st.caption("Everything below is read directly from the database, so you can verify what Aide did.")
    st.subheader("Leave requests")
    st.dataframe(q("SELECT id, leave_type, start_date, end_date, days, status, reason, created_at "
                   "FROM leave_requests WHERE employee_id=? ORDER BY id DESC", (emp_id,)), hide_index=True, use_container_width=True)
    st.subheader("Tickets")
    st.dataframe(q("SELECT dept || '-' || id AS ticket, category, priority, status, description, created_at "
                   "FROM tickets WHERE employee_id=? ORDER BY id DESC", (emp_id,)), hide_index=True, use_container_width=True)
    st.subheader("Timesheet entries")
    st.dataframe(q("SELECT work_date, project, hours, status FROM timesheets WHERE employee_id=? "
                   "ORDER BY work_date DESC", (emp_id,)), hide_index=True, use_container_width=True)
    st.subheader("Email outbox")
    st.dataframe(q("SELECT sent_at, intended_to, actual_to, subject, dry_run FROM email_log WHERE employee_id=? "
                   "ORDER BY id DESC", (emp_id,)), hide_index=True, use_container_width=True)
    st.subheader("Approval audit trail")
    st.dataframe(q("SELECT decided_at, tool, decision, reason, args FROM audit_log WHERE employee_id=? "
                   "ORDER BY id DESC", (emp_id,)), hide_index=True, use_container_width=True)
