"""CLI version of Aide (with approval prompts).  Run:  python agent.py
For the chat UI use:  streamlit run app.py"""
import asyncio
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from aide.agent_core import build_agent, msg_text, pending_interrupts

EMPLOYEE_ID = os.getenv("EMPLOYEE_ID", "E001")


async def main():
    agent = await build_agent(EMPLOYEE_ID)
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    print(f"Aide CLI - logged in as {EMPLOYEE_ID}. Type 'exit' to quit.\n")
    while True:
        user = input("You> ").strip()
        if user.lower() in ("exit", "quit"):
            break
        if not user:
            continue
        await agent.ainvoke({"messages": [HumanMessage(user)]}, cfg)
        while True:
            state = await agent.aget_state(cfg)
            pend = pending_interrupts(state)
            if not pend:
                break
            decisions = {}
            for i in pend:
                p = i.value
                print(f"\n  APPROVAL NEEDED: {p['tool']}\n  args: {p['args']}")
                ok = input("  Approve? [y/N] ").strip().lower() == "y"
                reason = "" if ok else input("  Reason (optional): ")
                decisions[getattr(i, "id", None)] = {"approved": ok, "reason": reason}
            resume = next(iter(decisions.values())) if len(decisions) == 1 else decisions
            await agent.ainvoke(Command(resume=resume), cfg)
        last = (await agent.aget_state(cfg)).values["messages"][-1]
        print(f"\nAide> {msg_text(last)}\n")


if __name__ == "__main__":
    asyncio.run(main())
