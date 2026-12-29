"""MCP server that lets Claude search the index. It is read-only and cannot run anything."""
from datetime import datetime

from mcp.server.fastmcp import FastMCP

from .db import Database

mcp = FastMCP("project-index", instructions=(
    "Index of the user's coding projects on this computer. To find a project from a description, "
    "call list_projects and judge the summaries yourself; use search_projects to narrow a large "
    "index. For 'which projects use X', call find_by_tags, checking list_tags for exact names."))


def _day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else None


def _brief(p):
    return {"id": p["id"], "name": p["name"], "path": p["path"], "summary": p["summary"],
            "tags": sorted({t for g in p["tags"].values() for t in g}),
            "last_modified": _day(p["last_modified"]), "folder_missing": p["missing"]}


def _query(fn):
    db = Database()
    try:
        return fn(db)
    finally:
        db.close()


@mcp.tool()
def list_projects(offset: int = 0, limit: int = 200) -> dict:
    """List projects with summaries and tags. Best for matching a description by meaning."""
    items = _query(lambda db: db.projects())
    return {"total": len(items),
            "projects": [_brief(p) for p in items[max(offset, 0):max(offset, 0) + limit]]}


@mcp.tool()
def search_projects(query: str, limit: int = 20) -> list[dict]:
    """Ranked keyword search over names, summaries, keywords, notes, READMEs and tags."""
    return [_brief(p) for p in _query(lambda db: db.search(query, limit))]


@mcp.tool()
def find_by_tags(tags: list[str]) -> list[dict]:
    """Every project that has all the given languages, frameworks or tools (exact names)."""
    return [_brief(p) for p in _query(lambda db: db.find_by_tags(tags))]


@mcp.tool()
def list_tags() -> list[dict]:
    """All languages, frameworks and tools in the index, with project counts."""
    return _query(lambda db: db.tag_counts())


@mcp.tool()
def get_project(project_id: int) -> dict:
    """Full details for one project: notes, git info, run instructions and README."""
    p = _query(lambda db: db.project(project_id))
    if not p:
        raise ValueError(f"No project with id {project_id}")
    return _brief(p) | {
        "notes": p["notes"], "keywords": p["keywords"], "git": p["git"], "readme": p["readme"],
        "last_opened": _day(p["last_opened"]),
        "run": {"status": p["run"]["status"] or "none", "batch_file": p["run"]["path"],
                "instructions": p["run"]["text"], "note": p["run"]["note"]}}


if __name__ == "__main__":
    mcp.run()
