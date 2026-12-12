import json
import sys
from pathlib import Path

from trail_tools import TOOLS, call


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def error(code, msg, id=None):
    send({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": msg}})


def valid_id(id):
    return isinstance(id, (str, int)) and not isinstance(id, bool)


SUPPORTED_VERSION = "2025-11-25"


def handle_initialize(params):
    if not isinstance(params, dict):
        return None
    pv = params.get("protocolVersion")
    if not isinstance(pv, str):
        return None
    caps = params.get("capabilities")
    if not isinstance(caps, dict):
        return None
    ci = params.get("clientInfo")
    if not isinstance(ci, dict):
        return None
    if not isinstance(ci.get("name"), str) or not isinstance(ci.get("version"), str):
        return None
    return {
        "protocolVersion": SUPPORTED_VERSION,
        "capabilities": {"tools": {}},
        "serverInfo": {"name": "mcp-server", "version": "0.1.0"},
    }





def handle(msg, root):
    if not isinstance(msg, dict):
        error(-32600, "Invalid Request")
        return
    has_id = "id" in msg
    id = msg.get("id")
    if has_id and not valid_id(id):
        error(-32600, "Invalid Request")
        return
    if msg.get("jsonrpc") != "2.0":
        error(-32600, "Invalid Request", id if has_id else None)
        return
    method = msg.get("method")
    if not isinstance(method, str):
        if "method" not in msg and has_id and ("result" in msg or "error" in msg):
            return
        if has_id:
            error(-32600, "Invalid Request", id)
        else:
            error(-32600, "Invalid Request")
        return
    params = msg.get("params", {})
    if not isinstance(params, dict):
        if has_id:
            error(-32602, "Invalid params", id)
        return
    if not has_id:
        return
    if method == "initialize":
        result = handle_initialize(params)
        if result is None:
            error(-32602, "Invalid params", id)
        else:
            send({"jsonrpc": "2.0", "id": id, "result": result})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": id, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": id, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        if not isinstance(params, dict):
            error(-32602, "Invalid params", id)
        else:
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or not isinstance(arguments, dict):
                error(-32602, "Invalid params", id)
            elif name not in {t["name"] for t in TOOLS}:
                error(-32602, "Invalid params", id)
            else:
                try:
                    result = call(root, name, arguments)
                    send({"jsonrpc": "2.0", "id": id, "result": result})
                except ValueError as exc:
                    send({"jsonrpc": "2.0", "id": id, "result": {"isError": True, "content": [{"type": "text", "text": str(exc)}]}})
    else:
        error(-32601, "Method not found", id)


def main():
    if len(sys.argv) < 2:
        sys.exit(1)
    d = Path(sys.argv[1]).resolve()
    if not d.is_dir():
        sys.exit(1)
    for line in sys.stdin.buffer:
        try:
            msg = json.loads(line.decode("utf-8"), parse_constant=reject_constant)
        except (ValueError, RecursionError):
            error(-32700, "Parse error")
            continue
        handle(msg, d)


if __name__ == "__main__":
    main()
