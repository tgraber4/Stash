import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from projindex.db import Database


def test_real_server_over_stdio(tmp_path):
    path = tmp_path / "t.db"
    db = Database(path)
    pid = db.set_project(tmp_path / "weather")
    db.set_user_tags(pid, [("framework", "Flask")])
    db.close()

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "projindex.mcp_server"],
                                       env=os.environ | {"PROJECT_INDEX_DB": str(path)})
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            listed = await s.call_tool("list_projects", {})
            found = await s.call_tool("find_by_tags", {"tags": ["flask"]})
            one = await s.call_tool("get_project", {"project_id": pid})
            missing = await s.call_tool("get_project", {"project_id": 999})
            return listed, found, one, missing

    listed, found, one, missing = asyncio.run(go())
    assert json.loads(listed.content[0].text)["total"] == 1
    assert json.loads(found.content[0].text)["name"] == "weather"
    assert json.loads(one.content[0].text)["id"] == pid
    assert missing.isError
