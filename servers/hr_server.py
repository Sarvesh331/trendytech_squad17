"""MCP server: leave management. Identity comes from EMPLOYEE_ID env, not from the LLM."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mcp.server.fastmcp import FastMCP
from aide.db import conn, current_employee

mcp = FastMCP("hr")
LEAVE_TYPES = ("casual", "sick", "earned")


def _working_days(start: date, end: date, db) -> list[date]:
    holidays = {r["date"] for r in db.execute("SELECT date FROM holidays")}
    days, d = [], start
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in holidays:
            days.append(d)
        d += timedelta(days=1)
    return days


@mcp.tool()
def get_my_profile() -> dict:
    """Get the logged-in employee's profile and their manager's name/email."""
    with conn() as db:
        e = db.execute("""SELECT e.id, e.name, e.email, e.department, e.role,
                                 m.name AS manager_name, m.email AS manager_email
                          FROM employees e LEFT JOIN employees m ON e.manager_id = m.id
                          WHERE e.id = ?""", (current_employee(),)).fetchone()
    return dict(e)


@mcp.tool()
def get_leave_balance(leave_type: str | None = None) -> dict:
    """Get the leave balance (in days) for the logged-in employee.
    leave_type: optional, one of casual | sick | earned. Omit for all types."""
    with conn() as db:
        rows = db.execute("SELECT leave_type, balance FROM leave_balances WHERE employee_id = ?",
                          (current_employee(),)).fetchall()
    bal = {r["leave_type"]: r["balance"] for r in rows}
    if leave_type:
        lt = leave_type.lower()
        if lt not in bal:
            return {"error": f"Unknown leave type '{leave_type}'. Valid: {', '.join(LEAVE_TYPES)}"}
        return {lt: bal[lt]}
    return bal


@mcp.tool()
def check_leave_request(leave_type: str, start_date: str, end_date: str) -> dict:
    """DRY RUN: validate a leave request WITHOUT submitting it. Returns working days counted,
    balance after leave, overlaps and any problems. Always call this before apply_leave and
    show the result to the employee for confirmation. Dates are YYYY-MM-DD."""
    lt = leave_type.lower()
    if lt not in LEAVE_TYPES:
        return {"valid": False, "problems": [f"Unknown leave type. Valid: {', '.join(LEAVE_TYPES)}"]}
    try:
        s, e = date.fromisoformat(start_date), date.fromisoformat(end_date)
    except ValueError:
        return {"valid": False, "problems": ["Dates must be in YYYY-MM-DD format"]}
    problems = []
    if e < s:
        problems.append("End date is before start date")
    if s < date.today() and lt != "sick":
        problems.append("Start date is in the past (only sick leave can be back-dated)")
    with conn() as db:
        days = _working_days(s, e, db) if e >= s else []
        bal = db.execute("SELECT balance FROM leave_balances WHERE employee_id=? AND leave_type=?",
                         (current_employee(), lt)).fetchone()["balance"]
        overlap = db.execute("""SELECT id FROM leave_requests WHERE employee_id=? AND status!='rejected'
                                AND NOT (end_date < ? OR start_date > ?)""",
                             (current_employee(), start_date, end_date)).fetchall()
    n = len(days)
    if n == 0 and not problems:
        problems.append("No working days in this range (weekend/holiday only)")
    if n > bal:
        problems.append(f"Insufficient {lt} balance: need {n}, have {bal}")
    if overlap:
        problems.append(f"Overlaps with existing leave request(s): {[o['id'] for o in overlap]}")
    if lt == "earned" and n >= 3 and (s - date.today()).days < 7:
        problems.append("Earned leave of 3+ days needs 7 days' notice per HR Leave Policy")
    return {"valid": not problems, "problems": problems, "working_days": n,
            "balance_before": bal, "balance_after": bal - n,
            "dates_counted": [d.isoformat() for d in days]}


@mcp.tool()
def apply_leave(leave_type: str, start_date: str, end_date: str, reason: str = "") -> dict:
    """SUBMIT a leave request. WRITE ACTION: only call after check_leave_request is valid AND
    the employee explicitly confirmed. Dates are YYYY-MM-DD."""
    check = check_leave_request(leave_type, start_date, end_date)
    if not check["valid"]:
        return {"submitted": False, "problems": check["problems"]}
    lt, n = leave_type.lower(), check["working_days"]
    with conn() as db:
        cur = db.execute("""INSERT INTO leave_requests
                (employee_id, leave_type, start_date, end_date, days, reason) VALUES (?,?,?,?,?,?)""",
                         (current_employee(), lt, start_date, end_date, n, reason))
        db.execute("UPDATE leave_balances SET balance = balance - ? WHERE employee_id=? AND leave_type=?",
                   (n, current_employee(), lt))
        db.commit()
    return {"submitted": True, "request_id": cur.lastrowid, "status": "pending",
            "days": n, "balance_after": check["balance_after"]}


@mcp.tool()
def list_my_leaves() -> list[dict]:
    """List the logged-in employee's leave requests (most recent first)."""
    with conn() as db:
        rows = db.execute("""SELECT id, leave_type, start_date, end_date, days, status, reason
                             FROM leave_requests WHERE employee_id=? ORDER BY id DESC""",
                          (current_employee(),)).fetchall()
    return [dict(r) for r in rows]


@mcp.tool()
def list_holidays() -> list[dict]:
    """List company holidays."""
    with conn() as db:
        return [dict(r) for r in db.execute("SELECT date, name FROM holidays ORDER BY date")]


if __name__ == "__main__":
    mcp.run(transport="stdio")
