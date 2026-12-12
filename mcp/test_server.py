import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def exchange(root, messages):
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("server.py")), str(root)],
        input="".join(line + "\n" for line in messages), text=True,
        capture_output=True, timeout=20, check=True)
    return [json.loads(line) for line in proc.stdout.splitlines()]


def request(method, identifier, params=None):
    return json.dumps({"jsonrpc": "2.0", "id": identifier, "method": method,
                       "params": {} if params is None else params})


class ProtocolTest(unittest.TestCase):
    def test_session_recovers_after_bad_input(self):
        with tempfile.TemporaryDirectory() as root:
            responses = exchange(root, [
                "{", "1", request("initialize", "init", {"protocolVersion": "2025-11-25",
                    "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}),
                '{"jsonrpc":"2.0","method":"notifications/initialized"}',
                request("ping", 0), request("missing", 3)])
        self.assertEqual([r["id"] for r in responses], [None, None, "init", 0, 3])
        self.assertEqual([responses[i]["error"]["code"] for i in (0, 1, 4)],
                         [-32700, -32600, -32601])
        result = responses[2]["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")
        self.assertEqual(result["capabilities"], {"tools": {}})
        self.assertEqual(responses[3], {"jsonrpc": "2.0", "id": 0, "result": {}})

    def test_negotiation_and_parse_recovery(self):
        params = {"protocolVersion": "future", "capabilities": {},
                  "clientInfo": {"name": "client", "version": "1"}}
        with tempfile.TemporaryDirectory() as root:
            replies = exchange(root, [
                request("initialize", 1, params),
                request("initialize", 2, dict(params, capabilities=[])),
                "[" * 2000 + "!", request("ping", 3)])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual([r["error"]["code"] for r in replies[1:3]], [-32602, -32700])
        self.assertEqual(replies[3]["id"], 3)

    def test_invalid_json_and_parameters(self):
        with tempfile.TemporaryDirectory() as root:
            replies = exchange(root, [
                '{"jsonrpc":"2.0","id":9,"method":"ping","params":{"x":NaN}}',
                request("ping", 7, []), request("tools/list", 8, []), request("ping", 9)])
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual([(r["id"], r["error"]["code"]) for r in replies[1:3]],
                         [(7, -32602), (8, -32602)])
        self.assertEqual(replies[3]["result"], {})

    def test_invalid_whitespace_is_reported(self):
        with tempfile.TemporaryDirectory() as root:
            replies = exchange(root, ["\v" + request("ping", 1), "  ", request("ping", 2)])
        self.assertEqual([r["error"]["code"] for r in replies[:-1]], [-32700, -32700])
        self.assertEqual(replies[-1]["id"], 2)

    def test_utf8_recovery_and_error_ids(self):
        with tempfile.TemporaryDirectory() as root:
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("server.py")), root],
                input=(b'{"jsonrpc":"2.0","id":"\xff","method":"ping"}\n'
                       b'{"jsonrpc":"2.0","id":7,"method":42}\n'
                       b'{"jsonrpc":"2.0","id":8,"result":{}}\n'
                       b'{"jsonrpc":"2.0","id":9,"method":"ping"}\n'),
                capture_output=True, check=True, timeout=10)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [None, 7, 9])
        self.assertEqual([r["error"]["code"] for r in replies[:2]], [-32700, -32600])

    def test_invalid_envelopes_preserve_known_ids(self):
        with tempfile.TemporaryDirectory() as root:
            replies = exchange(root, ['{"jsonrpc":"1.0","id":7,"method":"ping"}',
                                      '{"jsonrpc":"2.0","id":8,"method":42,"result":{}}'])
        self.assertEqual([(r["id"], r["error"]["code"]) for r in replies], [(7, -32600), (8, -32600)])

    def test_known_tool_errors_reach_the_client(self):
        calls = [
            ("show", {"file": "missing.graph"}, "missing.graph"),
            ("query", {"file": "run.jsonl", "datalog": "(query x)"}, ".graph"),
            ("query", {"file": "run.graph", "datalog": "bad"}, "(query"),
            ("why", {"file": "run.graph", "node": True}, "integer"),
        ]
        with tempfile.TemporaryDirectory() as root:
            requests = [request("tools/call", i, {"name": name, "arguments": args})
                        for i, (name, args, _) in enumerate(calls)]
            replies = exchange(root, requests + [
                request("tools/call", 4, {"name": "unknown"}),
                request("tools/call", 5, {"name": "show", "arguments": []}),
                request("ping", 6)])
        self.assertEqual([r["id"] for r in replies], list(range(7)))
        for reply, (_, _, detail) in zip(replies, calls):
            result = reply["result"]
            self.assertIs(result["isError"], True)
            item, = result["content"]
            self.assertEqual(item["type"], "text")
            self.assertIn(detail, item["text"])
        self.assertEqual([r["error"]["code"] for r in replies[4:6]], [-32602, -32602])
        self.assertEqual(replies[6]["result"], {})
