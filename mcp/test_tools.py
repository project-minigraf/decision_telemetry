import json
import os
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest

from trail_tools import TOOLS, call


class ToolsTest(unittest.TestCase):
    def test_discovery(self):
        self.assertEqual(sorted(t["name"] for t in TOOLS), ["diff", "query", "runs", "show", "why"])

    def test_rejects_unconfined_files_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runs"
            root.mkdir()
            outside = Path(tmp) / "elsewhere.graph"
            outside.touch()
            (root / "escape.graph").symlink_to(outside)
            for file in ("../elsewhere.graph", str(outside), "escape.graph", "absent.graph", r"..\external.graph", r"C:\external.graph"):
                with self.subTest(file=file), self.assertRaises(ValueError):
                    call(root, "show", {"file": file})

    def test_runs_has_no_client_selectable_directory(self):
        schema = next(tool["inputSchema"] for tool in TOOLS if tool["name"] == "runs")
        self.assertEqual(schema["properties"], {})
        with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
            call(Path(root), "runs", {"root": root})

    def test_listed_jsonl_can_be_shown_with_full_metadata(self):
        classes = Path(__file__).resolve().parents[1] / "java/trail-runtime/target/classes"
        header = {"type": "run", "schema": 1, "id": "r", "name": "checkout",
                  "codeVersion": "v1", "startedAtMillis": 1, "status": "ok",
                  "error": None, "dropped": 0, "anomalies": [], "nodeCount": 0}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"CLASSPATH": str(classes)}):
            root = Path(directory)
            (root / "archive.graph").mkdir()
            (root / "stray.graph").symlink_to(root / "archive.graph")
            (root / "build..jsonl").write_text(json.dumps(header) + "\n")
            rows = json.loads(call(root, "runs", {})["content"][0]["text"])
            self.assertEqual(rows, [dict(header, file="build..jsonl")])
            shown = call(root, "show", {"file": rows[0]["file"]})
            self.assertEqual(json.loads(shown["content"][0]["text"]), {"run": header, "nodes": []})

    def test_snapshot_remains_stable_if_name_is_replaced(self):
        from trail_tools import snapshot

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root, dest = base / "runs", base / "copies"
            root.mkdir()
            dest.mkdir()
            source = root / "stored.graph"
            source.write_bytes(b"first")
            fd = os.open(root, os.O_RDONLY)
            try:
                copied = snapshot(fd, source.name, dest)
                source.unlink()
                source.symlink_to(base / "other")
                (base / "other").write_bytes(b"second")
                self.assertEqual(copied.read_bytes(), b"first")
                with self.assertRaises(ValueError):
                    snapshot(fd, source.name, dest)
            finally:
                os.close(fd)
