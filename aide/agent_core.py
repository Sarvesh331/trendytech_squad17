"""Shared agent construction (used by the Streamlit app and the CLI).

Human-in-the-loop: every WRITE tool is wrapped so that it calls langgraph's interrupt() BEFORE it runs.
The graph pauses (state is saved in the checkpointer) and resumes only when the UI/CLI sends back
Command(resume={"approved": bool, "edited_args": {...}, "reason": "..."}).
This is enforced in code, so the LLM cannot skip it, whatever the prompt says."""
import os
import sys
from datetime import date
from pathlib import Path

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage
from langchain_core.tools import StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent
from langgraph.types import interrupt

from aide.audit import log_decision
from aide.db import ROOT, conn

# Tools that change data or send something -> need human approval
WRITE_TOOLS = {"apply_leave", "submit_timesheet", "log_hours", "move_hours",
               "create_ticket", "email_my_manager", "email_me"}

CHECKPOINTER = MemorySaver()  # in-memory; swap for a SQLite/Postgres saver to survive restarts


def _server(script: str, employee_id: str) -> dict:
    return {"transport": "stdio", "command": sys.executable,
            "args": [str(ROOT / "servers" / script)],
            "env": {**os.environ, "EMPLOYEE_ID": employee_id, "PYTHONPATH": str(ROOT)}}


def mcp_servers(employee_id: str) -> dict:
    return {"hr": _server("hr_server.py", employee_id),
            "timesheet": _server("timesheet_server.py", employee_id),
            "tickets": _server("it_server.py", employee_id),
            "policy": _server("policy_server.py", employee_id),
            "email": _server("email_server.py", employee_id)}


def system_prompt(name: str, employee_id: str) -> str:
    today = date.today()
    return f"""You are Aide, the internal employee assistant for Acme Corp. You are talking to {name} (employee {employee_id}).
Today is {today.strftime('%A, %Y-%m-%d')}. Resolve relative dates ("next Friday", "this week") into concrete YYYY-MM-DD dates yourself.

You can: check leave balances, apply for leave, file timesheets, answer HR/IT/company policy questions, raise IT/HR tickets, and email the employee's manager.

RULES
1. POLICY QUESTIONS: always call search_policies first. Answer only from the returned passages and cite the source file name. If nothing relevant comes back, say so and suggest HR or IT; never invent policy.
2. WRITE ACTIONS (apply_leave, submit_timesheet, log_hours, move_hours, create_ticket, email_my_manager, email_me): the system shows the employee an approval card automatically before anything runs, so call the tool directly with complete, correct arguments instead of asking "shall I proceed?" in chat. Make ONE write call at a time and wait for its result before the next. If the employee rejects an action, acknowledge it, do not retry it, and ask what they would like to change.
3. LEAVE: call check_leave_request first. If invalid, explain the problems and offer alternatives. If valid, briefly summarise (working days, balance after) and call apply_leave. After it succeeds, call email_my_manager with a short, polite first-person note (dates, days, reason if given).
4. TIMESHEETS: call get_timesheet and show the draft as a small table. Never invent hours; ask the employee for anything missing. Only call submit_timesheet after they have seen the draft.
5. IT ISSUES: give a quick fix from the IT policy if one exists, ask at most one or two clarifying questions, then create_ticket with a good description (symptoms, steps tried) and the right priority per the IT Support Policy. Security incidents (clicked phishing link, lost device) are critical: create the ticket immediately.
6. SENSITIVE TOPICS (harassment, grievances, medical or long-term illness, maternity/paternity/bereavement leave): do not process; give the policy pointer and direct them to HR.
7. You only act on {name}'s own data. Politely refuse requests about other employees.
8. Be concise and friendly. Use short lines and small tables, no long essays."""


def with_approval(tool, employee_id: str):
    """Wrap an MCP tool so it pauses for human approval before executing."""
    async def _run(**kwargs):
        decision = interrupt({"tool": tool.name, "args": kwargs, "description": tool.description})
        approved = bool(decision.get("approved"))
        reason = decision.get("reason", "")
        args = decision.get("edited_args") or kwargs
        log_decision(employee_id, tool.name, args, "approved" if approved else "rejected", reason)
        if not approved:
            return ("REJECTED by the employee" + (f": {reason}" if reason else "") +
                    ". The action was NOT performed. Do not retry it; ask what they want instead.")
        return await tool.ainvoke(args)

    return StructuredTool(name=tool.name, description=tool.description,
                          args_schema=tool.args_schema, coroutine=_run)


async def build_agent(employee_id: str):
    with conn() as db:
        row = db.execute("SELECT name FROM employees WHERE id=?", (employee_id,)).fetchone()
    if not row:
        raise ValueError(f"Unknown employee {employee_id}. Run: python -m aide.init_db")
    name = row["name"]

    client = MultiServerMCPClient(mcp_servers(employee_id))
    tools = await client.get_tools()
    tools = [with_approval(t, employee_id) if t.name in WRITE_TOOLS else t for t in tools]

    llm = ChatGroq(model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"), temperature=0)
    # callable prompt => date in the system prompt is fresh on every call
    prompt = lambda state: [SystemMessage(system_prompt(name, employee_id))] + state["messages"]
    return create_react_agent(llm, tools, prompt=prompt, checkpointer=CHECKPOINTER)


def msg_text(msg) -> str:
    """Flatten message content (Claude may return a list of blocks)."""
    c = msg.content
    if isinstance(c, str):
        return c
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in c
                   if not isinstance(b, dict) or b.get("type") == "text")


def pending_interrupts(state) -> list:
    return [i for t in state.tasks for i in t.interrupts]
