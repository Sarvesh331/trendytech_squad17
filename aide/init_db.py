"""Creates data/aide.db with dummy tables + data.  Run:  python -m aide.init_db"""
import sqlite3
from datetime import date, timedelta
from aide.db import DB_PATH

SCHEMA = """
DROP TABLE IF EXISTS employees;      DROP TABLE IF EXISTS leave_balances;
DROP TABLE IF EXISTS leave_requests; DROP TABLE IF EXISTS holidays;
DROP TABLE IF EXISTS timesheets;     DROP TABLE IF EXISTS tickets;
DROP TABLE IF EXISTS email_log; DROP TABLE IF EXISTS audit_log;

CREATE TABLE employees (
  id TEXT PRIMARY KEY, name TEXT, email TEXT, manager_id TEXT, department TEXT, role TEXT);
CREATE TABLE leave_balances (
  employee_id TEXT, leave_type TEXT, balance REAL, PRIMARY KEY (employee_id, leave_type));
CREATE TABLE leave_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, leave_type TEXT,
  start_date TEXT, end_date TEXT, days REAL, reason TEXT,
  status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE holidays (date TEXT PRIMARY KEY, name TEXT);
CREATE TABLE timesheets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, work_date TEXT,
  project TEXT, hours REAL, status TEXT DEFAULT 'draft');
CREATE TABLE tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, dept TEXT, category TEXT,
  priority TEXT, description TEXT, status TEXT DEFAULT 'open',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE email_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, sender TEXT, intended_to TEXT, actual_to TEXT,
  subject TEXT, body TEXT, dry_run INTEGER, sent_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, tool TEXT, args TEXT,
  decision TEXT, reason TEXT, decided_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def seed():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)

    db.executemany("INSERT INTO employees VALUES (?,?,?,?,?,?)", [
        ("E001", "Rahul Mehta", "rahul.mehta@acme-demo.com", "E003", "Engineering", "Software Engineer"),
        ("E002", "Anita Rao",   "anita.rao@acme-demo.com",   "E003", "Engineering", "QA Engineer"),
        ("E003", "Priya Shah",  "priya.shah@acme-demo.com",  "E004", "Engineering", "Engineering Manager"),
        ("E004", "Sam Carter",  "sam.carter@acme-demo.com",  None,   "Engineering", "Director"),
    ])
    balances = {"E001": (8, 5, 12), "E002": (3, 6, 10), "E003": (10, 7, 15), "E004": (6, 6, 20)}
    for emp, (c, s, e) in balances.items():
        db.executemany("INSERT INTO leave_balances VALUES (?,?,?)",
                       [(emp, "casual", c), (emp, "sick", s), (emp, "earned", e)])

    db.executemany("INSERT INTO holidays VALUES (?,?)", [
        ("2026-12-25", "Christmas Day"), ("2027-01-01", "New Year's Day"),
        ("2027-01-26", "Republic Day")])

    db.execute("INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, status)"
               " VALUES ('E001','casual','2026-10-09','2026-10-09',1,'Personal work','approved')")

    # Draft timesheet for E001 for the week starting Monday 2026-12-07
    monday = date(2026, 12, 7)
    rows = []
    for i in range(3):  # Mon-Wed already logged
        d = (monday + timedelta(days=i)).isoformat()
        rows += [("E001", d, "Project Atlas", 6, "draft"), ("E001", d, "Internal Meetings", 2, "draft")]
    db.executemany("INSERT INTO timesheets (employee_id, work_date, project, hours, status) VALUES (?,?,?,?,?)", rows)

    db.execute("INSERT INTO tickets (employee_id, dept, category, priority, description, status)"
               " VALUES ('E001','IT','Software','low','Need IntelliJ license','resolved')")
    db.commit()
    db.close()
    print(f"Database created at {DB_PATH}")


if __name__ == "__main__":
    seed()
