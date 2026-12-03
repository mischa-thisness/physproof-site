"""Unit tests for mcp/physproof_site_mcp.py (stdlib unittest; run with `npm run test:py`).

    python -m unittest discover -s mcp/tests -v

The embedded `--self-test` (11 end-to-end checks) runs here too, as one test, so CI has a
single entry point. Every test runs against a temporary copy of src/content and an isolated
config directory: the real repository, the user's MCP config and PHYSPROOF_SITE_* settings
are never read or written.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from typing import Any, Dict, List, Optional, Tuple

MCP_DIR = pathlib.Path(__file__).resolve().parent.parent
REPO = MCP_DIR.parent
sys.path.insert(0, str(MCP_DIR))

import physproof_site_mcp as mcp  # noqa: E402

COLLECTIONS = ("papers", "journal")

_saved_env: Dict[str, str] = {}
_saved_paths: Tuple[pathlib.Path, pathlib.Path] = (mcp.CONFIG_PATH, mcp.HTTP_TOKEN_PATH)
_cfg_dir: Optional[tempfile.TemporaryDirectory[str]] = None


def setUpModule() -> None:  # noqa: N802
    global _cfg_dir
    _cfg_dir = tempfile.TemporaryDirectory(prefix="physproof-site-mcp-unittest-")
    for k in [k for k in os.environ if k.upper().startswith(mcp.SELF_TEST_ISOLATED_ENV_PREFIXES)]:
        _saved_env[k] = os.environ.pop(k)
    mcp.CONFIG_PATH = pathlib.Path(_cfg_dir.name) / "config.json"
    mcp.HTTP_TOKEN_PATH = pathlib.Path(_cfg_dir.name) / "http-token"


def tearDownModule() -> None:  # noqa: N802
    mcp.CONFIG_PATH, mcp.HTTP_TOKEN_PATH = _saved_paths
    os.environ.update(_saved_env)
    if _cfg_dir is not None:
        _cfg_dir.cleanup()


def mdx_files(collection: str) -> List[pathlib.Path]:
    return sorted((REPO / "src" / "content" / collection).glob("*.mdx"))


class SandboxEngineTest(unittest.TestCase):
    """An engine over a temporary copy of src/content, sharing the read-only public/data."""

    engine: mcp.PhysProofSiteEngine
    _tmp: tempfile.TemporaryDirectory[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="physproof-site-mcp-unittest-")
        root = pathlib.Path(cls._tmp.name)
        shutil.copytree(REPO / "src" / "content", root / "src" / "content")
        shutil.copy2(REPO / "package.json", root / "package.json")
        cls.engine = mcp.PhysProofSiteEngine(repo_root=root, data_root=REPO / "public" / "data")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def rpc(self, method: str, params: Any, rid: int = 9) -> Dict[str, Any]:
        status, reply = mcp.dispatch_rpc(self.engine, {"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        self.assertEqual(status, 200)
        assert reply is not None
        self.assertEqual(reply.get("id"), rid)
        return reply

    def call(self, tool: str, arguments: Any) -> Dict[str, Any]:
        return self.rpc("tools/call", {"name": tool, "arguments": arguments})

    def assertInvalidArguments(self, tool: str, arguments: Dict[str, Any]) -> None:  # noqa: N802
        result = self.call(tool, arguments)["result"]
        self.assertIs(result["isError"], True, f"{tool} accepted {arguments!r}")
        self.assertEqual(result["structuredContent"]["error"], "invalid_arguments")


class FrontmatterRoundTripTest(unittest.TestCase):
    """parse -> serialize -> parse is the identity on every committed MDX file."""

    def test_every_mdx_file_round_trips(self) -> None:
        seen = 0
        for collection in COLLECTIONS:
            for path in mdx_files(collection):
                seen += 1
                with self.subTest(file=f"{collection}/{path.name}"):
                    fm, body, errors = mcp.parse_frontmatter(path.read_text(encoding="utf-8"))
                    self.assertEqual(errors, [])
                    self.assertTrue(fm, "empty frontmatter")
                    out = mcp.serialize_content_mdx(collection, fm, body, REPO)
                    fm2, body2, errors2 = mcp.parse_frontmatter(out)
                    self.assertEqual(errors2, [])
                    self.assertEqual(fm2, fm)
                    self.assertEqual(body2, body)
                    # Serializing is stable: a second pass changes nothing.
                    self.assertEqual(mcp.serialize_content_mdx(collection, fm2, body2, REPO), out)
        self.assertGreater(seen, 0, "no MDX files found under src/content")


class MalformedArgumentsTest(SandboxEngineTest):
    """Bad input is a JSON-RPC error or an invalid_arguments result, never an exception."""

    def test_non_object_params_and_arguments(self) -> None:
        for bad in ([], ["site_status"], "site_status", 7):
            self.assertEqual(self.rpc("tools/call", bad)["error"]["code"], -32602, bad)
        for bad in (["x"], "limit=3", 3):
            self.assertEqual(self.call("site_search_corpus", bad)["error"]["code"], -32602, bad)

    def test_non_numeric_integers(self) -> None:
        self.assertInvalidArguments("site_search_corpus", {"query": "x", "limit": "abc"})
        self.assertInvalidArguments("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "start_line": "x"})
        self.assertInvalidArguments("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "max_lines": [5]})

    def test_null_and_numeric_strings_use_defaults_or_coerce(self) -> None:
        result = self.call("site_search_corpus", None)
        self.assertIn("result", result)
        result = self.call("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "start_line": "2", "end_line": None})
        self.assertIs(result["result"]["isError"], False)
        self.assertEqual(result["result"]["structuredContent"]["start_line"], 2)

    def test_stdio_loop_answers_null_and_string_arguments(self) -> None:
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "site_status", "arguments": None}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "site_status", "arguments": "verbose"}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": None},
            {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        ]
        stdin = io.StringIO("".join(json.dumps(x) + "\n" for x in lines))
        stdout = io.StringIO()
        prev_in = sys.stdin
        try:
            sys.stdin = stdin
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(mcp.serve_stdio(self.engine), 0)
        finally:
            sys.stdin = prev_in
        replies = {r["id"]: r for r in (json.loads(x) for x in stdout.getvalue().splitlines() if x.strip())}
        self.assertEqual(sorted(replies), [1, 2, 3, 4])
        self.assertIs(replies[1]["result"]["isError"], False)
        self.assertEqual(replies[2]["error"]["code"], -32602)
        # null params mean "omitted" (JSON-RPC 2.0): a tool result naming the missing tool, not a crash.
        self.assertEqual(replies[3]["result"]["structuredContent"]["error"], "unknown_tool")
        self.assertEqual(replies[4]["result"], {})


class LedgerTest(SandboxEngineTest):
    def test_phases_counts_are_ints_after_redaction(self) -> None:
        sc = self.call("site_ledger", {"section": "phases"})["result"]["structuredContent"]
        rows = list(sc["phases"].values()) if isinstance(sc["phases"], dict) else list(sc["phases"])
        counts = [row[k] for row in rows for k in ("open", "done", "open_tokens", "done_tokens") if k in row]
        self.assertTrue(counts)
        for n in counts:
            self.assertIsInstance(n, int)
            self.assertNotIsInstance(n, bool)

    def test_epistemic_section_matches_ledger_json(self) -> None:
        ok, payload = self.engine.site_ledger("epistemic")
        self.assertTrue(ok)
        on_disk = json.loads((REPO / "public" / "data" / "ledger.json").read_text(encoding="utf-8"))["epistemic"]
        self.assertEqual(payload["epistemic"], on_disk)


class EmbeddedSelfTest(unittest.TestCase):
    """`physproof_site_mcp.py --self-test`, which reports every failing check before exiting 1."""

    def test_self_test_passes(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = mcp.run_self_test(REPO)
        self.assertEqual(code, 0, out.getvalue()[-4000:])
        self.assertIn("SELF-TESTS PASSED", out.getvalue())


if __name__ == "__main__":
    unittest.main()
