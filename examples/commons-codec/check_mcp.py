"""Exercise a live MCP session against the two recorded BinaryCodec runs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def verify(server):
    serial = 0

    def send(method, params, notify=False):
        nonlocal serial
        serial += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            message["id"] = serial
        print(json.dumps(message), file=server.stdin, flush=True)
        if not notify:
            reply = json.loads(server.stdout.readline())
            assert reply["id"] == serial and "result" in reply, reply
            return reply["result"]

    def tool(name, **args):
        result = send("tools/call", {"name": name, "arguments": args})
        assert not result.get("isError"), result
        return json.loads(result["content"][0]["text"])

    send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                        "clientInfo": {"name": "codec-check", "version": "1"}})
    send("notifications/initialized", {}, notify=True)
    names = sorted(t["name"] for t in send("tools/list", {})["tools"])
    assert names == ["diff", "query", "runs", "show", "why"], names
    assert sorted(row["file"] for row in tool("runs")) == ["one.graph", "zero.graph"]
    first = tool("diff", baseline="zero.graph", candidate="one.graph")["first"]
    assert first["kind"] == "OUTCOME_CHANGED", first
    target = first["candidate"]
    assert "BinaryCodec" in target["site"] and target["kind"] == "if", target
    nodes = tool("show", file="one.graph")["nodes"]
    assert [n for n in nodes if n["id"] == target["id"]] == [target]
    why = tool("why", file="one.graph", node=target["id"])
    assert why["target"] == target and why["steps"][-1]["frame"]["kind"] == "frame"
    result = tool("query", file="one.graph",
                  datalog=f'(query [:find ?s :where [?e :node/id {target["id"]}] [?e :node/site ?s]])')
    assert result["results"] == [[target["site"]]], result


if __name__ == "__main__":
    program = Path(__file__).resolve().parents[2] / "mcp/server.py"
    runs = Path(sys.argv[1])
    def fingerprints():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in runs.iterdir()}
    original = fingerprints()
    with subprocess.Popen([sys.executable, str(program), sys.argv[1]],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        try:
            verify(process)
        finally:
            process.stdin.close()
        assert process.wait(timeout=5) == 0
    assert fingerprints() == original
