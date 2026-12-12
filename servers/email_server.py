"""MCP server: email via Gmail SMTP. Defaults to DRY RUN and redirects to TEST_RECIPIENT."""
import os
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mcp.server.fastmcp import FastMCP
from aide.db import conn, current_employee

mcp = FastMCP("email")


def _send(intended_to: str, subject: str, body: str) -> dict:
    sender = os.getenv("GMAIL_ADDRESS", "")
    dry = os.getenv("EMAIL_DRY_RUN", "true").lower() != "false"
    actual_to = os.getenv("TEST_RECIPIENT") or sender or intended_to
    subject = f"[Aide] {subject}"
    body = f"{body}\n\n--\nSent by Aide on behalf of an employee.\n(Test mode: originally intended for {intended_to})"
    if not dry:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = sender, actual_to, subject
        msg.set_content(body)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(sender, os.environ["GMAIL_APP_PASSWORD"].replace(" ", ""))
            s.send_message(msg)
    with conn() as db:
        db.execute("INSERT INTO email_log (employee_id, sender, intended_to, actual_to, subject, body, dry_run) VALUES (?,?,?,?,?,?,?)",
                   (current_employee(), sender, intended_to, actual_to, subject, body, int(dry)))
        db.commit()
    return {"sent": not dry, "dry_run": dry, "intended_to": intended_to, "actually_delivered_to": actual_to}


@mcp.tool()
def email_my_manager(subject: str, body: str) -> dict:
    """Email the logged-in employee's reporting manager (e.g. about a leave plan). WRITE ACTION:
    show the employee the subject and body and get confirmation first (can be combined with the leave confirmation).
    Write the body in first person from the employee, polite and concise."""
    with conn() as db:
        m = db.execute("""SELECT m.email FROM employees e JOIN employees m ON e.manager_id=m.id
                          WHERE e.id=?""", (current_employee(),)).fetchone()
    if not m:
        return {"error": "This employee has no manager on record"}
    return _send(m["email"], subject, body)


@mcp.tool()
def email_me(subject: str, body: str) -> dict:
    """Email the logged-in employee a copy/summary (e.g. a confirmation of what was done)."""
    with conn() as db:
        e = db.execute("SELECT email FROM employees WHERE id=?", (current_employee(),)).fetchone()
    return _send(e["email"], subject, body)


if __name__ == "__main__":
    mcp.run(transport="stdio")
