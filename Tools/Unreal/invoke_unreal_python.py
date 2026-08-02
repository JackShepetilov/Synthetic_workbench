from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests


MCP_URI = "http://127.0.0.1:8000/mcp"
PROTOCOL_VERSION = "2025-11-25"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Execute a checked Python file through Unreal's streaming MCP endpoint"
    )
    parser.add_argument("code_file", type=Path)
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args()
    code = args.code_file.resolve().read_text(encoding="utf-8")
    if not code.startswith("import unreal"):
        raise ValueError("Unreal Python code must start with 'import unreal'")

    session = requests.Session()
    headers = {"Accept": "application/json, text/event-stream"}
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "synthetic-workbench-python", "version": "1.0"},
        },
    }
    response = session.post(MCP_URI, headers=headers, json=initialize, timeout=10)
    response.raise_for_status()
    session_id = response.headers.get("Mcp-Session-Id")
    if not session_id:
        raise RuntimeError("Unreal MCP initialize response omitted Mcp-Session-Id")
    headers.update(
        {
            "Mcp-Session-Id": session_id,
            "Mcp-Protocol-Version": PROTOCOL_VERSION,
        }
    )
    initialized = {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
        "params": {},
    }
    response = session.post(MCP_URI, headers=headers, json=initialized, timeout=10)
    response.raise_for_status()

    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "execute_python_code", "arguments": {"code": code}},
    }
    with session.post(
        MCP_URI,
        headers=headers,
        json=call,
        stream=True,
        timeout=(10, args.timeout),
    ) as response:
        response.raise_for_status()
        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line or not raw_line.startswith("data:"):
                continue
            document = json.loads(raw_line[5:].strip())
            if document.get("id") != 2:
                continue
            print(json.dumps(document, indent=2, ensure_ascii=False))
            if "error" in document:
                return 1
            return 0
    raise RuntimeError("Unreal MCP stream closed before the tools/call response")


if __name__ == "__main__":
    raise SystemExit(main())
