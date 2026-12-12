"""MCP tools wrapping Java TrailCli via subprocess."""

import json
import re
import os
import stat
import subprocess
import tempfile
import shutil
from pathlib import Path, PureWindowsPath

_TOOLS = {
    "runs": ("List graph/jsonl files in run directory", {}),
    "show": ("Show a recorded run and its decision nodes", {"file": ("string", True)}),
    "diff": ("Diff baseline vs candidate graph", {"baseline": ("string", True), "candidate": ("string", True)}),
    "why": ("Explain node provenance", {"file": ("string", True), "node": ("integer", True)}),
    "query": ("Run Datalog query on graph", {"file": ("string", True), "datalog": ("string", True)}),
}

TOOLS = [
    {"name": n, "description": d, "inputSchema": {
        "type": "object",
        "properties": {k: {"type": t} for k, (t, _) in a.items()},
        "required": [k for k, (_, r) in a.items() if r],
        "additionalProperties": False,
    }} for n, (d, a) in _TOOLS.items()
]


def _validate(name: str, args: dict) -> None:
    if not isinstance(name, str) or name not in _TOOLS:
        raise ValueError(f"Unknown tool: {name}")
    if not isinstance(args, dict):
        raise ValueError("Arguments must be a dict")
    schema = _TOOLS[name][1]
    for k, (t, req) in schema.items():
        if k not in args:
            if req:
                raise ValueError(f"Missing required argument: {k}")
            continue
        v = args[k]
        if t == "string" and not isinstance(v, str):
            raise ValueError(f"Argument {k} must be a string")
        if t == "integer" and (isinstance(v, bool) or not isinstance(v, int)):
            raise ValueError(f"Argument {k} must be an integer")
    extra = set(args) - set(schema)
    if extra:
        raise ValueError(f"Unexpected arguments: {extra}")


def snapshot(dir_fd, name, dest):
    if not isinstance(name, str) or '\x00' in name:
        raise ValueError(f"Invalid name: {name!r}")
    if Path(name).name != name or PureWindowsPath(name).name != name:
        raise ValueError(f"Invalid name: {name!r}")
    if PureWindowsPath(name).anchor or PureWindowsPath(name).drive:
        raise ValueError(f"Invalid name: {name!r}")
    if not (name.endswith('.graph') or name.endswith('.jsonl')):
        raise ValueError(f"Invalid suffix: {name!r}")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except OSError as e:
        raise ValueError(f"Cannot open {name!r}: {e}") from e
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"Not a regular file: {name!r}")
    except:
        os.close(fd)
        raise
    dst = dest / name
    with os.fdopen(fd, 'rb') as src, open(dst, 'wb') as out:
        shutil.copyfileobj(src, out)
    return dst


def _run_cli(argv):
    result = subprocess.run(
        ["java", "io.github.adityamukho.trail.cli.TrailCli", *argv, "--json"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode not in (0, 1) or (result.returncode == 1 and argv[0] != "diff"):
        raise RuntimeError(result.stderr or f"CLI exited with code {result.returncode}")
    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"Invalid JSON from CLI: {result.stdout[:200]}")
    if isinstance(parsed, dict) and "error" in parsed:
        raise RuntimeError(parsed["error"])
    return parsed


def query_snapshot(fd, directory, name, args):
    def file(key):
        return str(snapshot(fd, args[key], directory))

    if name == "show":
        return _run_cli(["show", file("file")])
    if name == "diff":
        return _run_cli(["diff", file("baseline"), file("candidate")])
    if name == "why":
        return _run_cli(["why", file("file"), str(args["node"])])
    if name == "query":
        if not args["file"].endswith(".graph"):
            raise ValueError("File must end with .graph")
        if not re.match(r"^\s*\(query\s", args["datalog"]):
            raise ValueError("Datalog expression must start with (query")
        return _run_cli(["query", file("file"), args["datalog"]])
    if name == "runs":
        for filename in os.listdir(fd):
            if filename.endswith(".graph") or filename.endswith(".jsonl"):
                try:
                    snapshot(fd, filename, directory)
                except ValueError:
                    pass
        rows = _run_cli(["runs", str(directory)])
        for row in rows:
            row["file"] = Path(row["file"]).name
        return rows


def call(root, name, args):
    _validate(name, args)
    try:
        if os.open not in os.supports_dir_fd or os.listdir not in os.supports_fd or not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY'):
            raise RuntimeError("Requires POSIX with O_NOFOLLOW, O_DIRECTORY, supports_dir_fd, and supports_fd")
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                result = query_snapshot(fd, Path(tmp), name, args)
        finally:
            os.close(fd)
        return {"content": [{"type": "text", "text": json.dumps(result)}]}
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
