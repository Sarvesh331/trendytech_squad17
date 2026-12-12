"""MCP server: policy RAG over the text files in data/policies."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mcp.server.fastmcp import FastMCP
from aide import rag

mcp = FastMCP("policy")


@mcp.tool()
def search_policies(query: str, category: str | None = None) -> list[dict]:
    """Search company policy documents. category optional: HR | IT | COMPANY.
    Returns the most relevant passages with their source file. ALWAYS cite 'source' in your answer.
    If the list is empty, tell the employee no policy was found and suggest contacting HR/IT; never invent policy."""
    hits = rag.search(query, category)
    return [{"source": h["source"], "document": h["doc_title"], "category": h["category"],
             "passage": h["text"], "relevance": h["score"]} for h in hits]


if __name__ == "__main__":
    mcp.run(transport="stdio")
