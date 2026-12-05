#!/usr/bin/env python3
"""End-to-end smoke test: spawn server.py over stdio and exercise every tool."""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent.parent


async def main() -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(HERE / "server.py")],
        env={"SHELL_MCP_CWD": str(HERE)},
    )
    failures = 0

    def payload_of(result) -> dict:
        if result.structured_content:
            return result.structured_content
        text = result.content[0].text if result.content else "{}"
        try:
            data = json.loads(text)
            return data if isinstance(data, dict) else {"value": data}
        except (ValueError, TypeError):
            return {"content": text}

    def check(label: str, ok: bool, detail: object = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {label} {detail if not ok else ''}")

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            check("initialize", init.server_info.name == "gemini-shell-bridge", init.server_info)

            tools = await session.list_tools()
            names = sorted(t.name for t in tools.tools)
            check("tools/list", names == [
                "get_system_info", "list_directory", "read_file", "run_command", "write_file",
            ], names)

            r = await session.call_tool("run_command", {"command": "echo hello && pwd && echo oops >&2"})
            payload = payload_of(r)
            check("run_command exit 0", payload.get("exit_code") == 0, payload)
            check("run_command stdout", "hello" in payload.get("stdout", ""), payload.get("stdout"))
            check("run_command stderr", "oops" in payload.get("stderr", ""), payload.get("stderr"))
            check("run_command cwd", payload.get("cwd") == str(HERE), payload.get("cwd"))

            r = await session.call_tool("run_command", {"command": "exit 7"})
            payload = payload_of(r)
            check("run_command exit 7", payload.get("exit_code") == 7, payload.get("exit_code"))

            r = await session.call_tool("run_command", {"command": "cat", "stdin": "piped-input"})
            payload = payload_of(r)
            check("run_command stdin", "piped-input" in payload.get("stdout", ""), payload)

            r = await session.call_tool("run_command", {"command": "sleep 30", "timeout_sec": 1})
            payload = payload_of(r)
            check("run_command timeout", payload.get("timed_out") is True, payload)

            r = await session.call_tool("run_command", {"command": "rm -rf /"})
            payload = payload_of(r)
            check("destructive guard", payload.get("refused") is True, payload)

            r = await session.call_tool("run_command", {"command": "ls /nonexistent-dir"})
            payload = payload_of(r)
            check("run_command nonzero", payload.get("exit_code") != 0, payload.get("exit_code"))

            info = payload_of(await session.call_tool("get_system_info", {}))
            check("get_system_info", bool(info.get("os_version")), info)

            lst = payload_of(await session.call_tool("list_directory", {"path": str(HERE)}))
            check("list_directory", any(e["name"] == "server.py" for e in lst["entries"]), lst.get("count"))

            target = HERE / "scratch" / "hello.txt"
            w = payload_of(await session.call_tool("write_file", {"path": str(target), "content": "line1\nline2\nline3\n"}))
            check("write_file", w.get("bytes_written") == 18, w)

            rd = payload_of(await session.call_tool("read_file", {"path": str(target), "offset": 1, "limit": 1}))
            check("read_file", rd.get("content") == "line2", rd)

    print(f"\n{'ALL PASSED' if failures == 0 else f'{failures} FAILURE(S)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
