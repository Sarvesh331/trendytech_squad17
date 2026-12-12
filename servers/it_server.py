"""MCP server: IT / HR helpdesk tickets."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mcp.server.fastmcp import FastMCP
from aide.db import conn, current_employee

mcp = FastMCP("tickets")


@mcp.tool()
def create_ticket(dept: str, category: str, priority: str, description: str) -> dict:
    """Create a helpdesk ticket. WRITE ACTION.
    dept: 'IT' or 'HR'.
    category: e.g. Network/VPN, Hardware, Software, Access, Security, Email (IT); Payroll, Benefits, Timesheet Correction (HR).
    priority: low | medium | high | critical  (see IT Support Policy: critical = security incident or outage).
    description: include symptoms, what the employee already tried, and device/app details."""
    dept = dept.upper()
    priority = priority.lower()
    if dept not in ("IT", "HR"):
        return {"error": "dept must be IT or HR"}
    if priority not in ("low", "medium", "high", "critical"):
        return {"error": "priority must be low, medium, high or critical"}
    with conn() as db:
        cur = db.execute("INSERT INTO tickets (employee_id, dept, category, priority, description) VALUES (?,?,?,?,?)",
                         (current_employee(), dept, category, priority, description))
        db.commit()
    sla = {"critical": "30 minutes", "high": "2 hours", "medium": "4 hours", "low": "2 business days"}[priority]
    return {"created": True, "ticket_id": f"{dept}-{cur.lastrowid}", "priority": priority,
            "expected_first_response": sla}


@mcp.tool()
def list_my_tickets(status: str | None = None) -> list[dict]:
    """List the employee's tickets. status optional: open | resolved."""
    q, args = "SELECT id, dept, category, priority, description, status, created_at FROM tickets WHERE employee_id=?", [current_employee()]
    if status:
        q += " AND status=?"
        args.append(status)
    with conn() as db:
        rows = db.execute(q + " ORDER BY id DESC", args).fetchall()
    return [{**dict(r), "ticket_id": f"{r['dept']}-{r['id']}"} for r in rows]


if __name__ == "__main__":
    mcp.run(transport="stdio")
