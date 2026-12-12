"""MCP server: timesheets."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mcp.server.fastmcp import FastMCP
from aide.db import conn, current_employee

mcp = FastMCP("timesheet")
PROJECTS = ("Project Atlas", "Project Orion", "Internal Meetings", "Support", "Training", "Leave")


def _week(week_start: str):
    s = date.fromisoformat(week_start)
    s = s - timedelta(days=s.weekday())  # normalise to Monday
    return s.isoformat(), (s + timedelta(days=6)).isoformat()


@mcp.tool()
def get_timesheet(week_start: str) -> dict:
    """Get the employee's timesheet entries for the week containing week_start (YYYY-MM-DD),
    with per-project totals, total hours and status (draft/submitted)."""
    a, b = _week(week_start)
    with conn() as db:
        rows = db.execute("""SELECT id, work_date, project, hours, status FROM timesheets
                             WHERE employee_id=? AND work_date BETWEEN ? AND ? ORDER BY work_date""",
                          (current_employee(), a, b)).fetchall()
    entries = [dict(r) for r in rows]
    by_project: dict = {}
    for e in entries:
        by_project[e["project"]] = by_project.get(e["project"], 0) + e["hours"]
    return {"week": f"{a} to {b}", "entries": entries, "totals_by_project": by_project,
            "total_hours": sum(by_project.values()),
            "status": "submitted" if entries and all(e["status"] == "submitted" for e in entries) else "draft"}


@mcp.tool()
def log_hours(work_date: str, project: str, hours: float) -> dict:
    """Add hours to a DRAFT timesheet. project must be one of: Project Atlas, Project Orion,
    Internal Meetings, Support, Training, Leave. work_date is YYYY-MM-DD.
    WRITE ACTION: confirm with the employee first."""
    if project not in PROJECTS:
        return {"error": f"Invalid project. Valid: {', '.join(PROJECTS)}"}
    if not 0 < hours <= 24:
        return {"error": "Hours must be between 0 and 24"}
    d = date.fromisoformat(work_date)
    with conn() as db:
        locked = db.execute("""SELECT 1 FROM timesheets WHERE employee_id=? AND work_date=? AND status='submitted'""",
                            (current_employee(), work_date)).fetchone()
        if locked:
            return {"error": "That day is already submitted and cannot be edited. Raise an HR ticket."}
        day_total = db.execute("SELECT COALESCE(SUM(hours),0) t FROM timesheets WHERE employee_id=? AND work_date=?",
                               (current_employee(), work_date)).fetchone()["t"]
        if day_total + hours > 24:
            return {"error": f"Would exceed 24h on {work_date} (already {day_total}h)"}
        db.execute("INSERT INTO timesheets (employee_id, work_date, project, hours) VALUES (?,?,?,?)",
                   (current_employee(), work_date, project, hours))
        db.commit()
    return {"logged": True, "date": work_date, "weekday": d.strftime("%A"), "project": project,
            "hours": hours, "day_total": day_total + hours}


@mcp.tool()
def move_hours(week_start: str, from_project: str, to_project: str, hours: float) -> dict:
    """Move hours between projects within a DRAFT week (e.g. fix mis-booked time).
    WRITE ACTION: confirm first."""
    if to_project not in PROJECTS or from_project not in PROJECTS:
        return {"error": f"Invalid project. Valid: {', '.join(PROJECTS)}"}
    a, b = _week(week_start)
    with conn() as db:
        rows = db.execute("""SELECT id, hours FROM timesheets WHERE employee_id=? AND project=? AND status='draft'
                             AND work_date BETWEEN ? AND ? ORDER BY work_date DESC""",
                          (current_employee(), from_project, a, b)).fetchall()
        if sum(r["hours"] for r in rows) < hours:
            return {"error": f"Only {sum(r['hours'] for r in rows)}h of draft time on {from_project}"}
        remaining = hours
        for r in rows:
            take = min(r["hours"], remaining)
            ref = db.execute("SELECT work_date FROM timesheets WHERE id=?", (r["id"],)).fetchone()["work_date"]
            if take == r["hours"]:
                db.execute("DELETE FROM timesheets WHERE id=?", (r["id"],))
            else:
                db.execute("UPDATE timesheets SET hours=hours-? WHERE id=?", (take, r["id"]))
            db.execute("INSERT INTO timesheets (employee_id, work_date, project, hours) VALUES (?,?,?,?)",
                       (current_employee(), ref, to_project, take))
            remaining -= take
            if remaining <= 0:
                break
        db.commit()
    return {"moved": True, "hours": hours, "from": from_project, "to": to_project}


@mcp.tool()
def submit_timesheet(week_start: str) -> dict:
    """SUBMIT the week for approval (locks it). WRITE ACTION: only after the employee
    reviewed the draft and explicitly confirmed. Rejects weeks under 40h unless leave covers the gap."""
    a, b = _week(week_start)
    with conn() as db:
        total = db.execute("""SELECT COALESCE(SUM(hours),0) t FROM timesheets
                              WHERE employee_id=? AND work_date BETWEEN ? AND ?""",
                           (current_employee(), a, b)).fetchone()["t"]
        if total == 0:
            return {"submitted": False, "error": "Timesheet is empty"}
        if total < 40:
            return {"submitted": False, "total_hours": total,
                    "error": f"Only {total}h logged; standard week is 40h. Ask the employee to add the missing hours (or leave)."}
        db.execute("""UPDATE timesheets SET status='submitted'
                      WHERE employee_id=? AND work_date BETWEEN ? AND ?""", (current_employee(), a, b))
        db.commit()
    return {"submitted": True, "week": f"{a} to {b}", "total_hours": total}


@mcp.tool()
def list_projects() -> list[str]:
    """Valid project codes for timesheets."""
    return list(PROJECTS)


if __name__ == "__main__":
    mcp.run(transport="stdio")
