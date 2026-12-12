import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("AIDE_DB", ROOT / "data" / "aide.db"))
POLICY_DIR = ROOT / "data" / "policies"


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def current_employee() -> str:
    """Identity comes from the environment (simulated SSO), NEVER from the LLM.
    This is what enforces 'an employee can only act on their own data'."""
    emp = os.environ.get("EMPLOYEE_ID")
    if not emp:
        raise RuntimeError("EMPLOYEE_ID env var not set")
    return emp
