# Aide - local employee assistant (LangChain + MCP + SQLite + Gmail)

## Setup (PyCharm)
1. Open this folder as a project, create a venv (Python 3.10+), then:  `pip install -r requirements.txt`
2. Copy `.env.example` to `.env` and fill in `GROQ_API_KEY`.
3. Create the dummy DB:  `python -m aide.init_db`   (re-run any time to reset data)
4. Chat UI:  `streamlit run app.py`   (PyCharm terminal)  |  CLI with approval prompts:  `python agent.py`
5. Switch user: change `EMPLOYEE_ID` in `.env` (E001 Rahul, E002 Anita, E003 Priya (manager), E004 Sam).

## Gmail
Default is `EMAIL_DRY_RUN=true`: emails are only logged to the `email_log` table.
To really send: enable 2-step verification, create an App Password, set GMAIL_ADDRESS / GMAIL_APP_PASSWORD,
set `EMAIL_DRY_RUN=false`. All mail is redirected to TEST_RECIPIENT so dummy managers never get mail.

## Approval flow (human-in-the-loop)
Every write tool (apply_leave, submit_timesheet, log_hours, move_hours, create_ticket, email_my_manager, email_me)
is wrapped in `aide/agent_core.py::with_approval`, which calls LangGraph `interrupt()` before the tool runs.
The graph pauses, the Streamlit app shows an approval card (emails are editable), and the graph resumes with
`Command(resume={"approved": ..., "edited_args": ..., "reason": ...})`. Rejections are sent back to the LLM as
a tool result. Every decision is stored in the `audit_log` table (see the "My activity" tab).

## Layout
- `app.py`             Streamlit chat UI (sidebar login, chat, approval cards, activity tab)
- `agent.py`           LangGraph ReAct agent + MCP client (loads all 5 servers over stdio)
- `servers/*.py`       MCP servers: hr, timesheet, tickets, policy (RAG), email
- `aide/db.py`         SQLite helpers; identity comes from EMPLOYEE_ID env (not from the LLM)
- `aide/init_db.py`    schema + dummy data
- `aide/rag.py`        TF-IDF search over `data/policies/*.txt` (swap for Chroma + embeddings later)
- `data/policies/`     HR / IT / company policy text files (file prefix hr_ / it_ = category)

## Try these
- How many leaves do I have left?
- Apply earned leave Dec 28 to Dec 30 for a family trip
- Can I carry forward unused leave?
- Show my timesheet for this week / move 2 hours from Project Atlas to Support / submit it
- My VPN keeps disconnecting
- I clicked a suspicious link in an email
- What is Anita's leave balance?   (should refuse)

## Inspect with MCP Inspector (optional)
`EMPLOYEE_ID=E001 npx @modelcontextprotocol/inspector python servers/hr_server.py`
