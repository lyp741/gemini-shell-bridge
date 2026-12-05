#!/usr/bin/env python3
"""End-to-end smoke test for gemini-shell-bridge over Streamable HTTP."""

import json
import sys
from pathlib import Path

from starlette.testclient import TestClient

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import server  # noqa: E402

TOKEN = "smoke-test-secret"
HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Authorization": f"Bearer {TOKEN}",
}


def parse_sse_or_json(resp) -> dict:
    ct = resp.headers.get("content-type", "")
    if "application/json" in ct:
        return resp.json()
    for line in resp.text.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    raise ValueError(f"Unexpected response body: {resp.text[:300]}")


def call_tool(client: TestClient, req_id: int, name: str, arguments: dict) -> dict:
    resp = client.post(
        "/mcp",
        headers=HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert resp.status_code == 200, f"{name} HTTP {resp.status_code}: {resp.text}"
    msg = parse_sse_or_json(resp)
    result = msg["result"]
    if result.get("structuredContent"):
        return result["structuredContent"]
    text = result["content"][0]["text"]
    return json.loads(text)


def main() -> int:
    failures = 0

    def check(label: str, ok: bool, detail: object = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {label} {detail if not ok else ''}")

    app = server.build_http_app(
        host="127.0.0.1", path="/mcp", token=TOKEN, stateless=True
    )
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "smoke-test", "version": "1.0"},
        },
    }

    with TestClient(app, base_url="http://127.0.0.1:18765") as client:
        # 1. Auth checks
        r_unauth = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json=init_body,
        )
        check("auth rejects missing token (401)", r_unauth.status_code == 401, r_unauth.status_code)

        r_query = client.post(
            f"/mcp?token={TOKEN}",
            headers={"Accept": "application/json, text/event-stream"},
            json=init_body,
        )
        check("auth accepts ?token= query param", r_query.status_code == 200, r_query.status_code)

        r_init = client.post("/mcp", headers=HEADERS, json=init_body)
        init_msg = parse_sse_or_json(r_init)
        server_name = init_msg["result"]["serverInfo"]["name"]
        check("initialize serverInfo", server_name == "gemini-shell-bridge", server_name)

        # 2. tools/list
        r_tools = client.post(
            "/mcp",
            headers=HEADERS,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        tool_names = sorted(t["name"] for t in parse_sse_or_json(r_tools)["result"]["tools"])
        check(
            "tools/list",
            tool_names == ["get_system_info", "list_directory", "read_file", "run_command", "write_file"],
            tool_names,
        )

        # 3. Tool calls
        p = call_tool(client, 3, "run_command", {"command": "echo hello && pwd && echo oops >&2", "cwd": str(HERE)})
        check("run_command exit 0", p.get("exit_code") == 0, p)
        check("run_command stdout", "hello" in p.get("stdout", ""), p.get("stdout"))
        check("run_command stderr", "oops" in p.get("stderr", ""), p.get("stderr"))
        check("run_command cwd", p.get("cwd") == str(HERE), p.get("cwd"))

        p = call_tool(client, 4, "run_command", {"command": "exit 7"})
        check("run_command exit 7", p.get("exit_code") == 7, p.get("exit_code"))

        p = call_tool(client, 5, "run_command", {"command": "cat", "stdin": "piped-input"})
        check("run_command stdin", "piped-input" in p.get("stdout", ""), p)

        p = call_tool(client, 6, "run_command", {"command": "sleep 30", "timeout_sec": 1})
        check("run_command timeout", p.get("timed_out") is True, p)

        p = call_tool(client, 7, "run_command", {"command": "rm -rf /"})
        check("destructive guard", p.get("refused") is True, p)

        info = call_tool(client, 8, "get_system_info", {})
        check("get_system_info", bool(info.get("os_version")), info)

        lst = call_tool(client, 9, "list_directory", {"path": str(HERE)})
        check("list_directory", any(e["name"] == "server.py" for e in lst["entries"]), lst.get("count"))

        target = HERE / "scratch" / "hello.txt"
        w = call_tool(client, 10, "write_file", {"path": str(target), "content": "line1\nline2\nline3\n"})
        check("write_file", w.get("bytes_written") == 18, w)

        rd = call_tool(client, 11, "read_file", {"path": str(target), "offset": 1, "limit": 1})
        check("read_file", rd.get("content") == "line2", rd)

    print(f"\n{'ALL PASSED' if failures == 0 else f'{failures} FAILURE(S)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
