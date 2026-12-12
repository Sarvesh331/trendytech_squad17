import json
from aide.db import conn


def log_decision(employee_id: str, tool: str, args: dict, decision: str, reason: str = "") -> None:
    """Record every approve/reject decision (who, what, when) for compliance."""
    with conn() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, tool TEXT, args TEXT,
            decision TEXT, reason TEXT, decided_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("INSERT INTO audit_log (employee_id, tool, args, decision, reason) VALUES (?,?,?,?,?)",
                   (employee_id, tool, json.dumps(args, default=str), decision, reason))
        db.commit()
