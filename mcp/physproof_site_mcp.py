#!/usr/bin/env python3
"""
physproof_site_mcp.py — AI-Native Read & Write MCP / REST / OpenAPI / SSE Server for PhysProof Monograph (v2.0.0).

Pure Python 3.9+ stdlib (zero pip dependencies). Works on macOS, Windows, and Linux:
  1. Stdio MCP Mode (default): JSON-RPC 2.0 over stdin/stdout (proxies to PHYSPROOF_SITE_MCP_URL
     when explicitly configured, otherwise runs directly in-process against the local repository).
  2. Streamable HTTP MCP + REST API v1 + OpenAPI 3.1 + Agent Manifest + Live SSE (--http):
       POST /mcp                       Streamable HTTP MCP JSON-RPC 2.0 (2024-11-05..2026-01-26)
       GET  /.well-known/agent.json    Machine-readable Agent Discovery Manifest
       GET  /openapi.json              OpenAPI 3.1.0 specification
       GET  /api/v1/status             Site metadata, content counts & build status
       GET  /api/v1/ledger             Honest Ledger metrics & epistemic breakdown
       GET  /api/v1/search             Corpus search (modules, sessions, papers, journal, Lean source)
       GET  /api/v1/lean               Read Lean 4 module source from 32 sharded CDN chunks
       GET  /api/v1/content            List Flagship Papers, Era Journal chapters, Archive & routes
       GET  /api/v1/content/<c>/<slug> Read frontmatter + MDX body of a paper or journal chapter
       GET  /api/v1/validate           Audit MDX frontmatter, links, KaTeX balance & JSON shards
       GET  /api/v1/events             Live Server-Sent Events (SSE) stream
       POST /api/v1/papers             Create or update a Flagship MDX paper (with dry_run)
       POST /api/v1/journal            Create or update an Era Journal MDX chapter (with dry_run)
       POST /api/v1/build              Run npm run build / extract / visualizers pipelines
       POST /api/v1/tool/<name>        Direct REST dispatch to any of the 10 MCP tools
  3. Config Generator (--print-config [http|stdio|claude|cursor|antigravity|codex|vscode]).
  4. Isolated Self-Test (--self-test): exercises all protocols, read/write tools, validators,
     security guardrails, and live HTTP/SSE endpoints in a temporary sandbox without mutating
     real repository content or user config.

Usage:
  python3 mcp/physproof_site_mcp.py                           # Start MCP stdio server
  python3 mcp/physproof_site_mcp.py --http --port 18436       # Start Streamable HTTP MCP + REST + SSE
  python3 mcp/physproof_site_mcp.py --print-config http       # Print MCP client JSON snippet
  python3 mcp/physproof_site_mcp.py --self-test               # Run isolated self-test suite
"""
from __future__ import annotations

import argparse
import collections
import datetime
import difflib
import hashlib
import hmac
import html
import http.server
import io
import json
import os
import pathlib
import queue
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

SERVER_NAME = "physproof-site"
SERVER_VERSION = "2.0.0"
LIVE_URL = "https://physproof.thisness.us"
PUBLIC_LEAN_REPO = "https://github.com/mischa-thisness/PhysProof"
SITE_REPO_URL = "https://github.com/mischa-thisness/physproof-site"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18436
SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-01-26"}
CONFIG_PATH = pathlib.Path.home() / ".config" / "physproof-site" / "config.json"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
VALID_VERDICTS = ("pure", "axiom_backed", "open_sorry", "permanent")
# Worst debt wins, in the precedence scripts/extract-early.py uses for modules.
VERDICT_RANK = {"pure": 0, "axiom_backed": 1, "permanent": 2, "open_sorry": 3}
LABEL_AXIOMS_RE = re.compile(r"(\d+)\s+axioms?\b", re.I)
LABEL_SORRYS_RE = re.compile(r"(\d+)\s+(?:(?:permanent/open|open/permanent|permanent|open)\s+)?sorrys?\b", re.I)
STATIC_ROUTES = [
    "/",
    "/papers",
    "/papers/archive",
    "/journal",
    "/live",
    "/explore",
    "/atlas",
    "/argon",
    "/llms.txt",
    "/sitemap.xml",
    "/robots.txt",
]


# ---------------------------------------------------------------------------
# Runtime Configuration & Security Helpers
# ---------------------------------------------------------------------------

def load_runtime_config(config_path: Optional[pathlib.Path] = None) -> Dict[str, Any]:
    path = config_path or CONFIG_PATH
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def is_mcp_enabled(cfg: Optional[Dict[str, Any]] = None) -> bool:
    env_val = os.environ.get("PHYSPROOF_SITE_MCP_ENABLED", "").strip().lower()
    if env_val in ("0", "false", "no", "off", "disabled"):
        return False
    if env_val in ("1", "true", "yes", "on", "enabled"):
        return True
    c = cfg if cfg is not None else load_runtime_config()
    if "agent_mcp_enabled" in c:
        return bool(c["agent_mcp_enabled"])
    return True


def get_remote_token(cli_token: str = "", cfg: Optional[Dict[str, Any]] = None) -> str:
    if cli_token:
        return cli_token.strip()
    env_tok = os.environ.get("PHYSPROOF_SITE_MCP_TOKEN", "").strip()
    if env_tok:
        return env_tok
    c = cfg if cfg is not None else load_runtime_config()
    return str(c.get("agent_remote_token", "")).strip()


def redact_secrets(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = k.lower()
            if any(s in kl for s in ("token", "secret", "password", "api_key", "apikey")) and v:
                out[k] = "***REDACTED***"
            else:
                out[k] = redact_secrets(v)
        return out
    if isinstance(obj, list):
        return [redact_secrets(x) for x in obj]
    return obj


def constant_time_bearer_ok(auth_header: str, expected_token: str) -> bool:
    if not expected_token:
        return True
    if not auth_header:
        return False
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return hmac.compare_digest(parts[1].strip().encode("utf-8"), expected_token.encode("utf-8"))


def is_loopback_host(host: str) -> bool:
    h = host.strip().lower()
    return h in ("127.0.0.1", "localhost", "::1")


def detect_repo_root(override: Optional[str] = None) -> pathlib.Path:
    if override:
        return pathlib.Path(override).expanduser().resolve()
    env_dir = os.environ.get("PHYSPROOF_SITE_DIR", "").strip()
    if env_dir:
        return pathlib.Path(env_dir).expanduser().resolve()
    return pathlib.Path(__file__).resolve().parent.parent


def parse_bool_arg(args: Dict[str, Any], key: str, default: bool) -> Tuple[Optional[bool], Optional[str]]:
    """Strict boolean argument: true/false or the strings "true"/"false"; anything else is an error.

    bool("false") is True, so flags must never be coerced with bool().
    """
    val = args.get(key)
    if val is None:
        return default, None
    if isinstance(val, bool):
        return val, None
    if isinstance(val, str) and val.strip().lower() in ("true", "false"):
        return val.strip().lower() == "true", None
    return None, f"'{key}' must be a boolean (true or false), got {val!r}."


def parse_int_arg(args: Dict[str, Any], key: str, default: Optional[int]) -> Tuple[Optional[int], Optional[str]]:
    """Strict integer argument: null/"" mean the default; ints, integral floats and digit strings are accepted.

    LLM clients often send null for optional integers, so a bare int() would crash the dispatcher.
    """
    val = args.get(key)
    if val is None or (isinstance(val, str) and not val.strip()):
        return default, None
    if isinstance(val, bool):
        return None, f"'{key}' must be an integer, got {val!r}."
    if isinstance(val, int):
        return val, None
    if isinstance(val, float) and val.is_integer():
        return int(val), None
    if isinstance(val, str) and re.fullmatch(r"[+-]?\d{1,9}", val.strip()):
        return int(val.strip()), None
    return None, f"'{key}' must be an integer, got {val!r}."


def write_text_atomic(target: pathlib.Path, text: str) -> None:
    """Write UTF-8 text with LF line endings to a temp file beside target, then os.replace() it in."""
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        # mkstemp creates 0600 files; keep the existing file's mode, else a normal 0644 content file.
        if target.exists():
            shutil.copymode(str(target), tmp_name)
        else:
            os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, str(target))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# Only these variables reach site_build subprocesses: enough for node/npm/python to start on
# macOS, Linux and Windows, plus the pipeline path overrides. Tokens, cloud credentials and
# NODE_OPTIONS-style injection hooks in the server's environment are not passed on.
BUILD_ENV_ALLOWLIST = frozenset(
    {
        "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "TEMP", "TMP",
        "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
        "COMSPEC", "PATHEXT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "NUMBER_OF_PROCESSORS",
        "PHYSPROOF_EARLY_DIR", "PHYSPROOF_KV_BACKUP_DIR",
    }
)


PIPELINE_TARGETS = ("extract", "visualizers", "all")


def pipelines_allowed() -> bool:
    """site_build extract/visualizers/all need an opt-in in the server's own environment (no tool argument can set it)."""
    return os.environ.get("PHYSPROOF_SITE_ALLOW_PIPELINES", "").strip() == "1"


def build_subprocess_env(repo_root: pathlib.Path) -> Dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in BUILD_ENV_ALLOWLIST}
    env["PHYSPROOF_SITE_DIR"] = str(repo_root)
    return env


# ---------------------------------------------------------------------------
# Pure-Stdlib YAML Frontmatter Parser & Serializer (Zero PyYAML Dependency)
# ---------------------------------------------------------------------------

def _parse_yaml_scalar(raw: str) -> Any:
    s = raw.strip()
    if s == "":
        return ""
    if s.startswith('"') and s.endswith('"') and len(s) >= 2:
        try:
            return json.loads(s)
        except Exception:
            return s[1:-1].replace('\\"', '"').replace("\\n", "\n")
    if s.startswith("'") and s.endswith("'") and len(s) >= 2:
        return s[1:-1].replace("''", "'")
    if s.startswith("[") and s.endswith("]"):
        try:
            val = json.loads(s)
            if isinstance(val, list):
                return val
        except Exception:
            inner = s[1:-1].strip()
            if not inner:
                return []
            return [_parse_yaml_scalar(part) for part in inner.split(",")]
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if s.lower() in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str, List[str]]:
    """Parse Astro MDX YAML frontmatter (top-level scalars, nested maps, lists of maps/scalars)."""
    errors: List[str] = []
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized, ["Missing opening '---' YAML frontmatter delimiter."]
    end_match = re.search(r"\n---\s*(?:\n|$)", normalized[4:])
    if not end_match:
        return {}, normalized, ["Missing closing '---' YAML frontmatter delimiter."]
    fm_block = normalized[4 : 4 + end_match.start()]
    body = normalized[4 + end_match.end() :]

    data: Dict[str, Any] = {}
    lines = fm_block.split("\n")
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", line)
        if not m:
            errors.append(f"Unrecognized frontmatter line {i + 2}: {line!r}")
            i += 1
            continue
        key, rest = m.group(1), m.group(2).strip()
        if rest != "":
            data[key] = _parse_yaml_scalar(rest)
            i += 1
            continue

        # Indented block value (either list or nested mapping)
        i += 1
        block_lines: List[str] = []
        while i < n:
            nxt = lines[i]
            if nxt.strip() == "":
                block_lines.append(nxt)
                i += 1
                continue
            if nxt.startswith(" ") or nxt.startswith("\t"):
                block_lines.append(nxt)
                i += 1
                continue
            break

        non_empty = [bl for bl in block_lines if bl.strip() and not bl.strip().startswith("#")]
        if not non_empty:
            data[key] = []
            continue

        if non_empty[0].lstrip().startswith("- "):
            items: List[Any] = []
            cur_obj: Optional[Dict[str, Any]] = None
            for bl in non_empty:
                s_bl = bl.lstrip()
                if s_bl.startswith("- "):
                    if cur_obj is not None:
                        items.append(cur_obj)
                        cur_obj = None
                    after_dash = s_bl[2:].strip()
                    kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", after_dash)
                    if kv:
                        cur_obj = {kv.group(1): _parse_yaml_scalar(kv.group(2))}
                    else:
                        items.append(_parse_yaml_scalar(after_dash))
                else:
                    kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", s_bl)
                    if kv and cur_obj is not None:
                        cur_obj[kv.group(1)] = _parse_yaml_scalar(kv.group(2))
                    else:
                        errors.append(f"Invalid list entry inside '{key}': {bl!r}")
            if cur_obj is not None:
                items.append(cur_obj)
            data[key] = items
        else:
            nested: Dict[str, Any] = {}
            for bl in non_empty:
                kv = re.match(r"^\s+([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", bl)
                if kv:
                    nested[kv.group(1)] = _parse_yaml_scalar(kv.group(2))
                else:
                    errors.append(f"Invalid mapping entry inside '{key}': {bl!r}")
            data[key] = nested

    return data, body, errors


def _yaml_quote(val: str) -> str:
    return json.dumps(str(val), ensure_ascii=False)


def serialize_paper_mdx(fm: Dict[str, Any], body: str) -> str:
    lines = [
        "---",
        f"order: {int(fm['order'])}",
        f"number: {_yaml_quote(fm['number'])}",
        f"title: {_yaml_quote(fm['title'])}",
        f"subtitle: {_yaml_quote(fm['subtitle'])}",
        f"abstract: {_yaml_quote(fm['abstract'])}",
        f"sessions: {_yaml_quote(fm['sessions'])}",
        f"legacySlug: {_yaml_quote(fm['legacySlug'])}",
        f"epistemicVerdict: {_yaml_quote(fm['epistemicVerdict'])}",
        f"verdictLabel: {_yaml_quote(fm['verdictLabel'])}",
        "anchorModules:",
    ]
    for am in fm["anchorModules"]:
        lines.append(f"  - module: {_yaml_quote(am['module'])}")
        lines.append(f"    file: {_yaml_quote(am['file'])}")
        if am.get("line") is not None:
            lines.append(f"    line: {int(am['line'])}")
        lines.append(f"    note: {_yaml_quote(am['note'])}")
    ds = fm["debtSummary"]
    lines.extend(
        [
            "debtSummary:",
            f"  anchors: {int(ds['anchors'])}",
            f"  closure: {int(ds['closure'])}",
            f"  axioms: {int(ds['axioms'])}",
            f"  sorrys: {int(ds['sorrys'])}",
            f"tags: {json.dumps([str(t) for t in fm['tags']], ensure_ascii=False)}",
            "---",
            "",
        ]
    )
    clean_body = body.replace("\r\n", "\n").lstrip("\n").rstrip() + "\n"
    return "\n".join(lines) + clean_body


def serialize_journal_mdx(fm: Dict[str, Any], body: str) -> str:
    lines = [
        "---",
        f"order: {int(fm['order'])}",
        f"numeral: {_yaml_quote(fm['numeral'])}",
        f"title: {_yaml_quote(fm['title'])}",
        f"sessions: {_yaml_quote(fm['sessions'])}",
        f"sessionStart: {int(fm['sessionStart'])}",
        f"sessionEnd: {int(fm['sessionEnd'])}",
        f"epigraph: {_yaml_quote(fm['epigraph'])}",
        f"summary: {_yaml_quote(fm['summary'])}",
        f"keyMilestone: {_yaml_quote(fm['keyMilestone'])}",
    ]
    if fm.get("anchorFile"):
        lines.append(f"anchorFile: {_yaml_quote(fm['anchorFile'])}")
    lines.extend(["---", ""])
    clean_body = body.replace("\r\n", "\n").lstrip("\n").rstrip() + "\n"
    return "\n".join(lines) + clean_body


# ---------------------------------------------------------------------------
# Validation Helpers (Matching src/content.config.ts Zod Schemas Exactly)
# ---------------------------------------------------------------------------

def validate_slug(slug: str) -> Tuple[Optional[str], Optional[str]]:
    raw = str(slug or "").strip()
    if raw.endswith(".mdx"):
        raw = raw[:-4]
    if not raw:
        return None, "Slug must be non-empty."
    if "/" in raw or "\\" in raw or ".." in raw:
        return None, f"Path traversal or directory separators are forbidden in slug: {slug!r}"
    if not SLUG_RE.fullmatch(raw):
        return None, f"Slug must match ^[a-z0-9][a-z0-9-]{{0,80}}$ (got {raw!r})."
    return raw, None


def validate_paper_frontmatter(fm: Dict[str, Any]) -> List[str]:
    errs: List[str] = []
    if not isinstance(fm.get("order"), int) or isinstance(fm.get("order"), bool):
        errs.append("paper.order must be an integer.")
    for field in ("number", "title", "subtitle", "abstract", "sessions", "legacySlug", "verdictLabel"):
        val = fm.get(field)
        if not isinstance(val, str) or not val.strip():
            errs.append(f"paper.{field} must be a non-empty string.")
    verdict = fm.get("epistemicVerdict")
    if verdict not in VALID_VERDICTS:
        errs.append(f"paper.epistemicVerdict must be one of {list(VALID_VERDICTS)} (got {verdict!r}).")

    anchors = fm.get("anchorModules")
    if not isinstance(anchors, list) or len(anchors) == 0:
        errs.append("paper.anchorModules must be a non-empty list of anchor objects.")
    else:
        for idx, am in enumerate(anchors):
            if not isinstance(am, dict):
                errs.append(f"paper.anchorModules[{idx}] must be an object.")
                continue
            for af in ("module", "file", "note"):
                if not isinstance(am.get(af), str) or not am[af].strip():
                    errs.append(f"paper.anchorModules[{idx}].{af} must be a non-empty string.")
            if "line" in am and am["line"] is not None:
                if not isinstance(am["line"], int) or isinstance(am["line"], bool) or am["line"] < 1:
                    errs.append(f"paper.anchorModules[{idx}].line must be a positive integer.")

    ds = fm.get("debtSummary")
    if not isinstance(ds, dict):
        errs.append("paper.debtSummary must be an object with anchors, closure, axioms, sorrys.")
    else:
        for df in ("anchors", "closure", "axioms", "sorrys"):
            v = ds.get(df)
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                errs.append(f"paper.debtSummary.{df} must be a non-negative integer.")

    tags = fm.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
        errs.append("paper.tags must be a list of non-empty strings.")
    if not errs:
        errs.extend(paper_debt_count_errors(fm))
    return errs


def paper_debt_count_errors(fm: Dict[str, Any]) -> List[str]:
    """Honest-debt rules that need only the frontmatter (mirror of debtCountIssues in src/lib/debt-rules.ts).

    Expects type-valid frontmatter (call after the field checks in validate_paper_frontmatter).
    """
    errs: List[str] = []
    verdict = fm["epistemicVerdict"]
    axioms = fm["debtSummary"]["axioms"]
    sorrys = fm["debtSummary"]["sorrys"]
    if verdict == "pure" and (axioms != 0 or sorrys != 0):
        errs.append(
            f"paper.epistemicVerdict 'pure' requires debtSummary.axioms == 0 and debtSummary.sorrys == 0 (got axioms={axioms}, sorrys={sorrys})."
        )
    if verdict == "axiom_backed" and axioms == 0:
        errs.append("paper.epistemicVerdict 'axiom_backed' requires debtSummary.axioms > 0.")
    if verdict == "axiom_backed" and sorrys > 0:
        errs.append(
            f"paper.debtSummary.sorrys > 0 requires epistemicVerdict 'open_sorry' or 'permanent' (worst debt wins; got 'axiom_backed' with sorrys={sorrys})."
        )
    if verdict in ("open_sorry", "permanent") and sorrys == 0:
        errs.append(f"paper.epistemicVerdict '{verdict}' requires debtSummary.sorrys > 0.")
    label = fm["verdictLabel"]
    la = LABEL_AXIOMS_RE.search(label)
    if la and int(la.group(1)) != axioms:
        errs.append(f"paper.verdictLabel says {la.group(1)} axioms but debtSummary.axioms is {axioms}.")
    ls = LABEL_SORRYS_RE.search(label)
    if ls and int(ls.group(1)) != sorrys:
        errs.append(f"paper.verdictLabel says {ls.group(1)} sorrys but debtSummary.sorrys is {sorrys}.")
    return errs


def paper_debt_data_errors(
    fm: Dict[str, Any],
    module_verdicts: Dict[str, str],
    manifests: Dict[str, Dict[str, int]],
) -> List[str]:
    """Honest-debt rules that compare frontmatter with public/data (mirror of debtDataIssues in src/lib/debt-rules.ts).

    module_verdicts maps a Lean file path to its modules-index.json verdict; manifests maps a legacy
    Papers/<slug> to its papers-archive.json figures, only where the archive has a manifest.
    Expects type-valid frontmatter.
    """
    errs: List[str] = []
    verdict = fm["epistemicVerdict"]
    paper_rank = VERDICT_RANK[verdict]
    anchors = fm["anchorModules"]
    for idx, am in enumerate(anchors):
        mv = module_verdicts.get(am["file"])
        if mv in VERDICT_RANK and VERDICT_RANK[mv] > paper_rank:
            errs.append(
                f"paper.anchorModules[{idx}]: anchor {am['file']} is '{mv}' in modules-index.json, "
                f"which is worse than the paper's epistemicVerdict '{verdict}'."
            )
    ds = fm["debtSummary"]
    legacy = fm["legacySlug"]
    manifest = manifests.get(legacy)
    if manifest is not None:
        for key in ("anchors", "closure", "axioms", "sorrys"):
            if ds[key] != manifest[key]:
                errs.append(
                    f"paper.debtSummary.{key} is {ds[key]} but the Papers/{legacy} manifest in papers-archive.json says {manifest[key]}."
                )
    elif ds["anchors"] != len(anchors):
        errs.append(
            f"papers-archive.json has no manifest for Papers/{legacy}, so paper.debtSummary.anchors ({ds['anchors']}) "
            f"must equal the number of listed anchorModules ({len(anchors)})."
        )
    return errs


def validate_journal_frontmatter(fm: Dict[str, Any]) -> List[str]:
    errs: List[str] = []
    for int_f in ("order", "sessionStart", "sessionEnd"):
        v = fm.get(int_f)
        if not isinstance(v, int) or isinstance(v, bool):
            errs.append(f"journal.{int_f} must be an integer.")
    if isinstance(fm.get("sessionStart"), int) and isinstance(fm.get("sessionEnd"), int):
        if fm["sessionEnd"] < fm["sessionStart"]:
            errs.append("journal.sessionEnd must be >= journal.sessionStart.")
    for field in ("numeral", "title", "sessions", "epigraph", "summary", "keyMilestone"):
        val = fm.get(field)
        if not isinstance(val, str) or not val.strip():
            errs.append(f"journal.{field} must be a non-empty string.")
    if "anchorFile" in fm and fm["anchorFile"] is not None:
        if not isinstance(fm["anchorFile"], str) or not fm["anchorFile"].strip():
            errs.append("journal.anchorFile, when present, must be a non-empty string.")
    return errs


def check_katex_balance(body: str) -> List[str]:
    """Check balanced $$ display math and $ inline math outside fenced & inline code blocks."""
    issues: List[str] = []
    stripped = re.sub(r"```[\s\S]*?```", "", body)
    stripped = re.sub(r"`[^`\n]*`", "", stripped)
    stripped = stripped.replace(r"\$", "")
    display_count = stripped.count("$$")
    if display_count % 2 != 0:
        issues.append(f"Unbalanced KaTeX display math delimiters '$$' (count={display_count}).")
    no_display = stripped.replace("$$", "")
    inline_count = no_display.count("$")
    if inline_count % 2 != 0:
        issues.append(f"Unbalanced KaTeX inline math delimiters '$' (count={inline_count}).")
    return issues


# ---------------------------------------------------------------------------
# MDX Body Safety (MDX is code: ESM and {expressions} run in Node during `astro build`,
# and raw tags are emitted verbatim into the static HTML)
# ---------------------------------------------------------------------------

MDX_ALLOWED_TAGS = frozenset(
    {"b", "blockquote", "br", "code", "div", "em", "i", "li", "ol", "p", "small", "span", "strong", "sub", "sup", "ul"}
)
MDX_ALLOWED_URL_SCHEMES = frozenset({"http", "https", "mailto"})
_MDX_ESM_RE = re.compile(r"^[ \t]*(?:import|export)\b", re.M)
_MDX_TAG_RE = re.compile(r'<(/?)([a-z][a-z0-9]*)((?:[ \t]+class="[A-Za-z0-9 _-]*")?)[ \t]*(/?)>')
_MDX_SCRIPT_URL_RE = re.compile(r"(?:java|vb)script\s*:", re.I)
_MDX_LINK_DEST_RE = re.compile(r"\]\([ \t]*(<[^>\n]*>|[^)\s]*)")
_MDX_LINK_DEF_RE = re.compile(r"^ {0,3}\[[^\]\n]+\]:[ \t]*(<[^>\n]*>|\S+)", re.M)
_MDX_DISPLAY_OPEN_RE = re.compile(r"\$\$[ \t]*")
_MDX_DISPLAY_CLOSE_RE = re.compile(r" {0,3}\${2,}[ \t]*")
_MDX_MATH_UNSAFE_RE = re.compile(r"[`$]|~~~|<[A-Za-z$_/!]")
_MDX_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")
_MDX_TABLE_DELIM_RE = re.compile(r"[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*")
_MDX_MATH_PREFIX_CHARS = frozenset("([*_~")


def _mdx_math_spans(body: str) -> List[Tuple[int, int]]:
    """Return [start, end) spans of `body` that remark-math will certainly parse as KaTeX math.

    Deliberately conservative: a span is reported only when no reading of the surrounding
    Markdown could make its text something other than math (code, link destination or title,
    autolink, JSX tag, table cell boundary, paragraph break). Everything outside the reported
    spans is checked as ordinary MDX by check_mdx_body_safety.
    """
    spans: List[Tuple[int, int]] = []
    lines = body.split("\n")
    offsets: List[int] = []
    pos = 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln) + 1
    in_display = [False] * len(lines)

    # Lines of any block that could be a GFM table: an unescaped `|` there splits cells
    # before math is parsed, so inline math on those lines must not contain one.
    in_table = [False] * len(lines)
    b = 0
    while b < len(lines):
        if not lines[b].strip():
            b += 1
            continue
        e = b
        while e < len(lines) and lines[e].strip():
            e += 1
        if any(_MDX_TABLE_DELIM_RE.fullmatch(lines[x]) for x in range(b, e)):
            for x in range(b, e):
                in_table[x] = True
        b = e

    # Display math blocks: a bare `$$` line after a blank line (so it always opens a math flow),
    # closed by a `$$` line, with no blank line, fence, backtick or tag-like text in between.
    i = 0
    while i < len(lines):
        if _MDX_DISPLAY_OPEN_RE.fullmatch(lines[i]) and (i == 0 or not lines[i - 1].strip()):
            j = i + 1
            while j < len(lines) and not _MDX_DISPLAY_CLOSE_RE.fullmatch(lines[j]):
                j += 1
            content = lines[i + 1 : j]
            if j < len(lines) and content and all(l.strip() and not _MDX_MATH_UNSAFE_RE.search(l) for l in content):
                spans.append((offsets[i], offsets[j] + len(lines[j])))
                for k in range(i, j + 1):
                    in_display[k] = True
                i = j + 1
                continue
        i += 1

    # Inline math on one line: pair `$` runs the way micromark does (an opener closes at the
    # next run of the same length) and keep a pair only when its context is unambiguous.
    for li, line in enumerate(lines):
        if in_display[li] or "$" not in line:
            continue
        runs: List[Tuple[int, int]] = []
        k = 0
        while k < len(line):
            if line[k] != "$":
                k += 1
                continue
            bs = 0
            m = k - 1
            while m >= 0 and line[m] == "\\":
                bs += 1
                m -= 1
            start = k
            while k < len(line) and line[k] == "$":
                k += 1
            if bs % 2 == 1:
                start += 1  # the first `$` is backslash-escaped
            if start < k:
                runs.append((start, k))
        r = 0
        while r < len(runs):
            o_start, o_end = runs[r]
            width = o_end - o_start
            close = next((c for c in range(r + 1, len(runs)) if runs[c][1] - runs[c][0] == width), None)
            if close is None:
                r += 1
                continue
            c_start, c_end = runs[close]
            content = line[o_end:c_start]
            prefix_start = o_start
            while prefix_start > 0 and not line[prefix_start - 1].isspace():
                prefix_start -= 1
            prefix = line[prefix_start:o_start]
            safe = (
                close == r + 1
                and content.strip() != ""
                and not _MDX_MATH_UNSAFE_RE.search(content)
                and not (in_table[li] and _MDX_UNESCAPED_PIPE_RE.search(content))
                and all(ch in _MDX_MATH_PREFIX_CHARS for ch in prefix)
                and not ("(" in prefix and ")" in content)
            )
            if safe:
                spans.append((offsets[li] + o_start, offsets[li] + c_end))
            r = close + 1
    spans.sort()
    return spans


def _mdx_url_scheme_ok(raw: str) -> bool:
    dest = raw[1:-1] if raw.startswith("<") and raw.endswith(">") else raw
    dest = html.unescape(re.sub(r"\\(.)", r"\1", dest))
    dest = re.sub(r"[\x00-\x20\x7f]", "", dest).lower()
    m = re.match(r"([a-z][a-z0-9+.-]*):", dest)
    return m is None or m.group(1) in MDX_ALLOWED_URL_SCHEMES


def check_mdx_body_safety(body: str) -> List[str]:
    """Reject MDX bodies that could run code during `astro build` or inject script into pages.

    Allowed: Markdown, KaTeX math, and the tags in MDX_ALLOWED_TAGS with at most a plain
    class="..." attribute. Rejected: ESM import/export, {expressions} outside math, any other
    tag, attribute or JSX component, raw '<' outside math, and non-http(s)/mailto link schemes.
    """
    issues: List[str] = []
    text = body.replace("\r\n", "\n")
    for m in _MDX_ESM_RE.finditer(text):
        line_no = text.count("\n", 0, m.start()) + 1
        issues.append(f"MDX import/export statements are not allowed (line {line_no}).")
    if _MDX_SCRIPT_URL_RE.search(text):
        issues.append("Script URLs (javascript:/vbscript:) are not allowed.")
    for m in list(_MDX_LINK_DEST_RE.finditer(text)) + list(_MDX_LINK_DEF_RE.finditer(text)):
        if not _mdx_url_scheme_ok(m.group(1)):
            issues.append(
                f"Link destination {m.group(1)[:80]!r} uses a disallowed URL scheme (allowed: relative, http, https, mailto)."
            )

    masked = list(text)
    for s, e in _mdx_math_spans(text):
        for p in range(s, e):
            if masked[p] != "\n":
                masked[p] = " "
    masked_text = "".join(masked)

    brace_lines = sorted({masked_text.count("\n", 0, m.start()) + 1 for m in re.finditer(r"[{}]", masked_text)})
    if brace_lines:
        issues.append(
            "Curly braces outside $...$ / $$...$$ math are MDX expressions and are not allowed "
            f"(line {', '.join(map(str, brace_lines[:10]))}); write a literal brace as &#123; or &#125;."
        )
    for m in re.finditer(r"<", masked_text):
        line_no = masked_text.count("\n", 0, m.start()) + 1
        tm = _MDX_TAG_RE.match(text, m.start())
        if not tm:
            issues.append(
                f"Raw '<' outside math must start an allowed HTML tag (line {line_no}); write a literal '<' as &lt;."
            )
        elif tm.group(2) not in MDX_ALLOWED_TAGS:
            issues.append(
                f"HTML/JSX tag <{tm.group(2)}> is not allowed (line {line_no}); allowed tags: {', '.join(sorted(MDX_ALLOWED_TAGS))}."
            )
        elif tm.group(1) and (tm.group(3) or tm.group(4)):
            issues.append(f"Malformed closing tag </{tm.group(2)}> (line {line_no}).")
    return issues


# ---------------------------------------------------------------------------
# SSE Broadcaster for Real-Time HTTP Event Stream (/api/v1/events)
# ---------------------------------------------------------------------------

SSE_MAX_SUBSCRIBERS = 8


class EventBroker:
    def __init__(self, max_subscribers: int = SSE_MAX_SUBSCRIBERS) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []
        # Each SSE subscriber pins one handler thread, so the count is capped.
        self.max_subscribers = max_subscribers

    def subscribe(self) -> Optional[queue.Queue]:
        """Register a subscriber queue, or return None when max_subscribers are already connected."""
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._lock:
            if len(self._subscribers) >= self.max_subscribers:
                return None
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event_type: str, data: Dict[str, Any]) -> None:
        payload = {
            "event": event_type,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "data": data,
        }
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass


# ---------------------------------------------------------------------------
# Core Engine: PhysProofSiteEngine (Read & Write Operations)
# ---------------------------------------------------------------------------

class PhysProofSiteEngine:
    def __init__(
        self,
        repo_root: pathlib.Path,
        data_root: Optional[pathlib.Path] = None,
        broker: Optional[EventBroker] = None,
    ) -> None:
        self.repo_root = repo_root.resolve()
        # data_root defaults to repo_root/public/data (can point to shared read-only shards in self-test)
        self.data_root = (data_root or (self.repo_root / "public" / "data")).resolve()
        self.public_root = self.data_root.parent
        self.broker = broker or EventBroker()
        self._lock = threading.RLock()
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._write_lock = threading.Lock()

    @staticmethod
    def _parse_write_flags(args: Dict[str, Any]) -> Tuple[Dict[str, bool], Optional[Dict[str, Any]]]:
        flags: Dict[str, bool] = {}
        errors: List[str] = []
        for key in ("overwrite", "dry_run", "strict_anchors"):
            val, err = parse_bool_arg(args, key, False)
            if err:
                errors.append(err)
            else:
                flags[key] = bool(val)
        if errors:
            return flags, {"ok": False, "error": "invalid_arguments", "errors": errors}
        return flags, None

    def _commit_mdx(self, target: pathlib.Path, mdx: str, overwrite: bool) -> Tuple[Optional[bool], Optional[Dict[str, Any]]]:
        """Atomically write mdx to target; returns (existed, error). Serialised so the exists check holds."""
        with self._write_lock:
            existed = target.exists()
            if existed and not overwrite:
                return None, {"ok": False, "error": "already_exists", "file": target.relative_to(self.repo_root).as_posix()}
            target.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(target, mdx)
            return existed, None

    def _safe_content_path(self, collection: str, slug: str) -> Tuple[Optional[pathlib.Path], Optional[str]]:
        if collection not in ("papers", "journal"):
            return None, f"Invalid collection {collection!r}; expected 'papers' or 'journal'."
        clean_slug, err = validate_slug(slug)
        if err or not clean_slug:
            return None, err or "Invalid slug."
        base = (self.repo_root / "src" / "content" / collection).resolve()
        target = (base / f"{clean_slug}.mdx").resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return None, "Resolved path escapes content directory sandbox."
        return target, None

    def _read_json_cached(self, path: pathlib.Path) -> Any:
        key = str(path)
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] == mtime:
                return cached[1]
        obj = json.loads(path.read_text(encoding="utf-8"))
        with self._lock:
            self._cache[key] = (mtime, obj)
        return obj

    def _load_ledger(self) -> Dict[str, Any]:
        return self._read_json_cached(self.data_root / "ledger.json") or {}

    def _load_modules_index(self) -> Dict[str, Any]:
        return self._read_json_cached(self.data_root / "modules-index.json") or {"total": 0, "areas": {}, "modules": []}

    def _load_path_shards(self) -> Dict[str, str]:
        return self._read_json_cached(self.data_root / "lean-path-shards.json") or {}

    def _load_chunk(self, shard_id: str) -> Dict[str, str]:
        return self._read_json_cached(self.data_root / "lean-chunks" / f"chunk-{shard_id}.json") or {}

    def _load_timeline(self) -> Dict[str, Any]:
        return self._read_json_cached(self.data_root / "timeline-1062.json") or {}

    def _load_papers_archive(self) -> Dict[str, Any]:
        return self._read_json_cached(self.data_root / "papers-archive.json") or {"total": 0, "papers": []}

    def _debt_reference(self) -> Tuple[Dict[str, str], Dict[str, Dict[str, int]]]:
        """(module verdict by Lean file, archive manifest by legacy slug) for paper_debt_data_errors."""
        module_verdicts: Dict[str, str] = {}
        for m in self._load_modules_index().get("modules") or []:
            if isinstance(m, dict) and isinstance(m.get("f"), str) and m.get("v") in VERDICT_RANK:
                module_verdicts[m["f"]] = m["v"]
        manifests: Dict[str, Dict[str, int]] = {}
        for a in self._load_papers_archive().get("papers") or []:
            if not isinstance(a, dict) or not isinstance(a.get("slug"), str):
                continue
            figures = {k: a.get(k) for k in ("anchors", "closure", "axioms", "sorrys")}
            if all(isinstance(v, int) and not isinstance(v, bool) for v in figures.values()):
                manifests[a["slug"]] = figures  # type: ignore[assignment]
        return module_verdicts, manifests

    def _list_mdx_entries(self, collection: str) -> List[Dict[str, Any]]:
        col_dir = self.repo_root / "src" / "content" / collection
        if not col_dir.exists():
            return []
        entries: List[Dict[str, Any]] = []
        for p in sorted(col_dir.glob("*.mdx")):
            txt = p.read_text(encoding="utf-8", errors="replace")
            fm, body, fm_errs = parse_frontmatter(txt)
            entries.append(
                {
                    "slug": p.stem,
                    "file": p.relative_to(self.repo_root).as_posix(),
                    "route": f"/{collection}/{p.stem}",
                    "frontmatter": fm,
                    "parse_errors": fm_errs,
                    "words": len(body.split()),
                    "lines": len(txt.splitlines()),
                    "bytes": p.stat().st_size,
                }
            )
        # Type-safe key: a quoted, commented or null 'order' must not crash listing; the
        # validators report it as a schema error instead.
        def _order_key(e: Dict[str, Any]) -> Tuple[float, str]:
            o = e["frontmatter"].get("order")
            ok_num = isinstance(o, (int, float)) and not isinstance(o, bool) and o == o
            return (o if ok_num else 9999, e["slug"])

        entries.sort(key=_order_key)
        return entries

    # ----- Tool 1: site_status -----
    def site_status(self) -> Tuple[bool, Dict[str, Any]]:
        ledger = self._load_ledger()
        papers = self._list_mdx_entries("papers")
        journal = self._list_mdx_entries("journal")
        archive = self._load_papers_archive()
        timeline = self._load_timeline()
        path_shards = self._load_path_shards()
        chunks_dir = self.data_root / "lean-chunks"
        chunk_files = sorted(chunks_dir.glob("chunk-*.json")) if chunks_dir.exists() else []

        dist_dir = self.repo_root / "dist"
        dist_exists = dist_dir.exists()
        dist_html = len(list(dist_dir.rglob("*.html"))) if dist_exists else 0
        dist_mtime = (
            datetime.datetime.fromtimestamp(dist_dir.stat().st_mtime, tz=datetime.timezone.utc).isoformat()
            if dist_exists
            else None
        )

        pkg = self._read_json_cached(self.repo_root / "package.json") or {}
        return True, {
            "ok": True,
            "site": {
                "name": pkg.get("name", SERVER_NAME),
                "version": pkg.get("version", SERVER_VERSION),
                "live_url": LIVE_URL,
                "repository_url": SITE_REPO_URL,
                "public_lean_repo": (ledger.get("corpus") or {}).get("public_lean_repo", PUBLIC_LEAN_REPO),
                "framework": "Astro 5 + Tailwind CSS v4 + MDX + KaTeX + React 19",
                "hosting": "Cloudflare Pages (100% static CDN, zero runtime DB)",
                "lean_toolchain": (ledger.get("corpus") or {}).get("lean_toolchain", "Lean 4.36.0-rc2 + Mathlib"),
                "snapshot_date": (ledger.get("corpus") or {}).get("snapshot_date", "2026-11-19"),
            },
            "counts": {
                "flagship_papers": len(papers),
                "legacy_archive_papers": int(archive.get("total", len(archive.get("papers", [])))),
                "era_journal_chapters": len(journal),
                "sessions_total": int((ledger.get("headline") or {}).get("sessions", 1062)),
                "sessions_indexed": len(timeline.get("sessions", [])),
                "lean_modules": len(path_shards),
                "lean_chunk_shards": len(chunk_files),
                "declarations_scanned": int((ledger.get("headline") or {}).get("declarations_scanned", 0)),
                "atlas_nodes": int((ledger.get("headline") or {}).get("atlas_nodes", 0)),
                "atlas_edges": int((ledger.get("headline") or {}).get("atlas_edges", 0)),
            },
            "build": {
                "dist_exists": dist_exists,
                "dist_html_pages": dist_html,
                "dist_last_modified": dist_mtime,
                "llms_txt_published": (self.public_root / "llms.txt").exists(),
            },
            "mcp": {
                "server": SERVER_NAME,
                "version": SERVER_VERSION,
                "enabled": is_mcp_enabled(),
                "auth_required": bool(get_remote_token()),
                "tools_count": len(TOOLS_SPEC),
                "resources_count": len(RESOURCES_SPEC),
                "prompts_count": len(PROMPTS_SPEC),
            },
        }

    # ----- Tool 2: site_ledger -----
    def site_ledger(self, section: str = "all") -> Tuple[bool, Dict[str, Any]]:
        ledger = self._load_ledger()
        if not ledger:
            return False, {"ok": False, "error": "ledger_not_found", "path": "public/data/ledger.json"}
        sec = str(section or "all").strip().lower()
        if sec == "all":
            return True, {"ok": True, "section": "all", "ledger": ledger}
        if sec in ledger:
            return True, {"ok": True, "section": sec, sec: ledger[sec]}
        return False, {
            "ok": False,
            "error": "unknown_section",
            "section": sec,
            "valid_sections": ["all"] + list(ledger.keys()),
        }

    # ----- Tool 3: site_search_corpus -----
    def site_search_corpus(
        self,
        query: str,
        scope: str = "all",
        verdict: Optional[str] = None,
        limit: int = 20,
    ) -> Tuple[bool, Dict[str, Any]]:
        q = str(query or "").strip()
        if not q:
            return False, {"ok": False, "error": "empty_query", "message": "Provide a non-empty search query."}
        ql = q.lower()
        tokens = [t for t in re.split(r"\s+", ql) if t]
        lim = max(1, min(100, int(limit or 20)))
        sc = str(scope or "all").strip().lower()
        valid_scopes = {"all", "modules", "sessions", "papers", "journal", "lean_source"}
        if sc not in valid_scopes:
            return False, {"ok": False, "error": "invalid_scope", "valid_scopes": sorted(valid_scopes)}

        results: Dict[str, List[Dict[str, Any]]] = {}

        def _score(haystack: str) -> int:
            hl = haystack.lower()
            if ql in hl:
                return 10 + hl.count(ql)
            if all(t in hl for t in tokens):
                return 5 + sum(1 for t in tokens if t in hl)
            return 0

        if sc in ("all", "modules"):
            mi = self._load_modules_index()
            mod_hits: List[Tuple[int, Dict[str, Any]]] = []
            for m in mi.get("modules", []):
                if verdict and m.get("v") != verdict:
                    continue
                syms_txt = " ".join(m.get("syms") or [])
                hay = f"{m.get('m', '')} {m.get('f', '')} {m.get('l', '')} {m.get('desc', '')} {m.get('a', '')} {syms_txt}"
                score = _score(hay)
                if score > 0:
                    if ql in str(m.get("m", "")).lower() or ql in syms_txt.lower():
                        score += 10
                    mod_hits.append(
                        (
                            score,
                            {
                                "module": m.get("m"),
                                "file": m.get("f"),
                                "label": m.get("l"),
                                "area": m.get("a"),
                                "verdict": m.get("v"),
                                "loc": m.get("loc"),
                                "decls": m.get("decls"),
                                "impure": m.get("impure"),
                                "open_sorrys": m.get("openS"),
                                "permanent_sorrys": m.get("permS"),
                                "description": m.get("desc"),
                                "matched_symbols": [s for s in (m.get("syms") or []) if any(t in s.lower() for t in tokens)][:8],
                            },
                        )
                    )
            mod_hits.sort(key=lambda x: (-x[0], str(x[1].get("module", ""))))
            results["modules"] = [item for _, item in mod_hits[:lim]]

        if sc in ("all", "sessions"):
            tl = self._load_timeline()
            sess_hits: List[Tuple[int, Dict[str, Any]]] = []
            for s in tl.get("sessions", []):
                hay = f"session {s.get('n', '')} {s.get('d', '')} {s.get('t', '')} {s.get('s', '')} {s.get('era', '')}"
                score = _score(hay)
                if score > 0:
                    sess_hits.append(
                        (
                            score,
                            {
                                "session": s.get("n"),
                                "date": s.get("d"),
                                "era": s.get("era"),
                                "title": s.get("t"),
                                "summary": s.get("s"),
                            },
                        )
                    )
            sess_hits.sort(key=lambda x: (-x[0], -(x[1].get("session") or 0)))
            results["sessions"] = [item for _, item in sess_hits[:lim]]

        if sc in ("all", "papers"):
            paper_hits: List[Tuple[int, Dict[str, Any]]] = []
            for entry in self._list_mdx_entries("papers"):
                p_path = self.repo_root / entry["file"]
                raw = p_path.read_text(encoding="utf-8", errors="replace")
                score = _score(raw)
                if score > 0:
                    fm = entry["frontmatter"]
                    paper_hits.append(
                        (
                            score + 5,
                            {
                                "kind": "flagship",
                                "slug": entry["slug"],
                                "number": fm.get("number"),
                                "title": fm.get("title"),
                                "verdict": fm.get("epistemicVerdict"),
                                "route": entry["route"],
                                "abstract": fm.get("abstract"),
                            },
                        )
                    )
            for ap in self._load_papers_archive().get("papers", []):
                hay = f"{ap.get('slug', '')} {ap.get('title', '')} {ap.get('excerpt', '')}"
                score = _score(hay)
                if score > 0:
                    paper_hits.append(
                        (
                            score,
                            {
                                "kind": "archive",
                                "slug": ap.get("slug"),
                                "title": ap.get("title"),
                                "flagship_slug": ap.get("flagshipSlug"),
                                "anchors": ap.get("anchors"),
                                "closure": ap.get("closure"),
                                "axioms": ap.get("axioms"),
                                "sorrys": ap.get("sorrys"),
                                "excerpt": ap.get("excerpt"),
                            },
                        )
                    )
            paper_hits.sort(key=lambda x: (-x[0], str(x[1].get("slug", ""))))
            results["papers"] = [item for _, item in paper_hits[:lim]]

        if sc in ("all", "journal"):
            j_hits: List[Tuple[int, Dict[str, Any]]] = []
            for entry in self._list_mdx_entries("journal"):
                j_path = self.repo_root / entry["file"]
                raw = j_path.read_text(encoding="utf-8", errors="replace")
                score = _score(raw)
                if score > 0:
                    fm = entry["frontmatter"]
                    j_hits.append(
                        (
                            score,
                            {
                                "slug": entry["slug"],
                                "numeral": fm.get("numeral"),
                                "sessions": fm.get("sessions"),
                                "title": fm.get("title"),
                                "route": entry["route"],
                                "summary": fm.get("summary"),
                            },
                        )
                    )
            j_hits.sort(key=lambda x: (-x[0], str(x[1].get("slug", ""))))
            results["journal"] = [item for _, item in j_hits[:lim]]

        if sc == "lean_source":
            chunks_dir = self.data_root / "lean-chunks"
            src_hits: List[Dict[str, Any]] = []
            if chunks_dir.exists():
                for cp in sorted(chunks_dir.glob("chunk-*.json")):
                    chunk = self._read_json_cached(cp) or {}
                    for rel_path, content in chunk.items():
                        idx = content.lower().find(ql)
                        if idx != -1:
                            line_no = content[:idx].count("\n") + 1
                            lines = content.splitlines()
                            snippet = lines[line_no - 1].strip() if 0 <= line_no - 1 < len(lines) else ""
                            src_hits.append(
                                {
                                    "file": rel_path,
                                    "line": line_no,
                                    "snippet": snippet[:200],
                                    "explore_url": f"{LIVE_URL}/explore?module={urllib.parse.quote(rel_path)}&line={line_no}",
                                }
                            )
                            if len(src_hits) >= lim:
                                break
                    if len(src_hits) >= lim:
                        break
            results["lean_source"] = src_hits

        total = sum(len(v) for v in results.values())
        return True, {
            "ok": True,
            "query": q,
            "scope": sc,
            "verdict_filter": verdict,
            "total_matches": total,
            "results": results,
        }

    # ----- Tool 4: site_read_lean_module -----
    def site_read_lean_module(
        self,
        module: str,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
        max_lines: int = 250,
        full: bool = False,
    ) -> Tuple[bool, Dict[str, Any]]:
        req = str(module or "").strip().replace("\\", "/").lstrip("/")
        if not req:
            return False, {"ok": False, "error": "missing_module", "message": "Provide a Lean module name or file path."}
        if ".." in req:
            return False, {"ok": False, "error": "invalid_module_path"}

        path_shards = self._load_path_shards()
        # Normalize dotted Lean module name (e.g. PhysProof.Targets.YangMillsMassGap) -> path
        candidates = [req]
        if not req.endswith(".lean"):
            dotted_path = req.replace(".", "/") + ".lean"
            candidates.append(dotted_path)
            if not dotted_path.startswith("PhysProof/"):
                candidates.append("PhysProof/" + dotted_path)
        elif not req.startswith("PhysProof/"):
            candidates.append("PhysProof/" + req)

        rel_path: Optional[str] = None
        shard_id: Optional[str] = None
        for cand in candidates:
            if cand in path_shards:
                rel_path = cand
                shard_id = path_shards[cand]
                break

        if not rel_path or not shard_id:
            # Fuzzy suggestions
            ql = req.lower()
            suggestions = [p for p in path_shards.keys() if ql in p.lower()][:8]
            return False, {
                "ok": False,
                "error": "module_not_found",
                "requested": module,
                "suggestions": suggestions,
            }

        chunk = self._load_chunk(shard_id)
        source = chunk.get(rel_path)
        if not isinstance(source, str):
            return False, {"ok": False, "error": "chunk_entry_missing", "file": rel_path, "shard": shard_id}

        all_lines = source.splitlines()
        total_lines = len(all_lines)
        lim = min(5000, total_lines) if full else max(1, min(2000, int(max_lines or 250)))
        s_line = max(1, int(start_line)) if start_line is not None else 1
        e_line = min(total_lines, int(end_line)) if end_line is not None else min(total_lines, s_line + lim - 1)
        if e_line < s_line:
            e_line = s_line
        if (e_line - s_line + 1) > lim:
            e_line = s_line + lim - 1

        sliced = all_lines[s_line - 1 : e_line]

        # Attach rich index metadata if available
        meta: Dict[str, Any] = {}
        mi = self._load_modules_index()
        for m in mi.get("modules", []):
            if m.get("f") == rel_path:
                meta = {
                    "module": m.get("m"),
                    "label": m.get("l"),
                    "area": m.get("a"),
                    "subarea": m.get("sa"),
                    "domain": m.get("d"),
                    "verdict": m.get("v"),
                    "phase": m.get("p"),
                    "decls": m.get("decls"),
                    "impure": m.get("impure"),
                    "open_sorrys": m.get("openS"),
                    "permanent_sorrys": m.get("permS"),
                    "integrity": m.get("int"),
                    "imports_out": m.get("out", []),
                    "imports_in": m.get("in", []),
                    "imports_out_count": m.get("outC", 0),
                    "imports_in_count": m.get("inC", 0),
                    "symbols": m.get("syms", []),
                    "description": m.get("desc", ""),
                }
                break

        return True, {
            "ok": True,
            "file": rel_path,
            "shard": f"public/data/lean-chunks/chunk-{shard_id}.json",
            "explore_url": f"{LIVE_URL}/explore?module={urllib.parse.quote(rel_path)}&line={s_line}",
            "total_lines": total_lines,
            "start_line": s_line,
            "end_line": e_line,
            "truncated": e_line < total_lines,
            "metadata": meta,
            "source": "\n".join(sliced),
        }

    # ----- Tool 5: site_list_content -----
    def site_list_content(self, kind: str = "all") -> Tuple[bool, Dict[str, Any]]:
        k = str(kind or "all").strip().lower()
        if k not in ("all", "papers", "journal", "archive", "routes"):
            return False, {"ok": False, "error": "invalid_kind", "valid": ["all", "papers", "journal", "archive", "routes"]}

        out: Dict[str, Any] = {"ok": True, "kind": k}
        papers = self._list_mdx_entries("papers")
        journal = self._list_mdx_entries("journal")

        if k in ("all", "papers"):
            out["papers"] = [
                {
                    "slug": e["slug"],
                    "order": e["frontmatter"].get("order"),
                    "number": e["frontmatter"].get("number"),
                    "title": e["frontmatter"].get("title"),
                    "subtitle": e["frontmatter"].get("subtitle"),
                    "sessions": e["frontmatter"].get("sessions"),
                    "epistemicVerdict": e["frontmatter"].get("epistemicVerdict"),
                    "verdictLabel": e["frontmatter"].get("verdictLabel"),
                    "debtSummary": e["frontmatter"].get("debtSummary"),
                    "tags": e["frontmatter"].get("tags", []),
                    "route": e["route"],
                    "file": e["file"],
                    "words": e["words"],
                }
                for e in papers
            ]

        if k in ("all", "journal"):
            out["journal"] = [
                {
                    "slug": e["slug"],
                    "order": e["frontmatter"].get("order"),
                    "numeral": e["frontmatter"].get("numeral"),
                    "title": e["frontmatter"].get("title"),
                    "sessions": e["frontmatter"].get("sessions"),
                    "sessionStart": e["frontmatter"].get("sessionStart"),
                    "sessionEnd": e["frontmatter"].get("sessionEnd"),
                    "keyMilestone": e["frontmatter"].get("keyMilestone"),
                    "anchorFile": e["frontmatter"].get("anchorFile"),
                    "route": e["route"],
                    "file": e["file"],
                    "words": e["words"],
                }
                for e in journal
            ]

        if k in ("all", "archive"):
            arch = self._load_papers_archive()
            out["archive"] = {"total": arch.get("total", 0), "papers": arch.get("papers", [])}

        if k in ("all", "routes"):
            out["routes"] = {
                "static": list(STATIC_ROUTES),
                "papers": [e["route"] for e in papers],
                "journal": [e["route"] for e in journal],
                "total": len(STATIC_ROUTES) + len(papers) + len(journal),
            }

        return True, out

    # ----- Tool 6: site_read_content -----
    def site_read_content(self, collection: str, slug: str) -> Tuple[bool, Dict[str, Any]]:
        target, err = self._safe_content_path(collection, slug)
        if err or not target:
            return False, {"ok": False, "error": "invalid_target", "message": err}
        if not target.exists():
            available = [p.stem for p in sorted((self.repo_root / "src" / "content" / collection).glob("*.mdx"))]
            return False, {"ok": False, "error": "not_found", "collection": collection, "slug": slug, "available": available}

        raw = target.read_text(encoding="utf-8")
        fm, body, fm_errs = parse_frontmatter(raw)
        headings = re.findall(r"^(#{1,4})\s+(.+)$", body, re.M)
        lean_links = re.findall(r"/explore\?module=([^&\s)\"]+)(?:&line=(\d+))?", body)
        return True, {
            "ok": True,
            "collection": collection,
            "slug": target.stem,
            "file": target.relative_to(self.repo_root).as_posix(),
            "route": f"/{collection}/{target.stem}",
            "live_url": f"{LIVE_URL}/{collection}/{target.stem}",
            "frontmatter": fm,
            "parse_errors": fm_errs,
            "stats": {
                "words": len(body.split()),
                "lines": len(raw.splitlines()),
                "bytes": target.stat().st_size,
                "headings": [{"level": len(h[0]), "text": h[1].strip()} for h in headings],
                "lean_links": [{"file": urllib.parse.unquote(l[0]), "line": int(l[1]) if l[1] else None} for l in lean_links],
            },
            "body": body,
        }

    # ----- Tool 7: site_write_paper -----
    def site_write_paper(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        slug_raw = str(args.get("slug", "")).strip()
        target, err = self._safe_content_path("papers", slug_raw)
        if err or not target:
            return False, {"ok": False, "error": "invalid_slug", "message": err}

        flags, flag_err = self._parse_write_flags(args)
        if flag_err:
            return False, flag_err
        overwrite = flags["overwrite"]
        dry_run = flags["dry_run"]
        strict_anchors = flags["strict_anchors"]

        if target.exists() and not overwrite:
            return False, {"ok": False, "error": "already_exists", "file": target.relative_to(self.repo_root).as_posix()}

        fm = {
            "order": args.get("order"),
            "number": args.get("number"),
            "title": args.get("title"),
            "subtitle": args.get("subtitle"),
            "abstract": args.get("abstract"),
            "sessions": args.get("sessions"),
            "legacySlug": args.get("legacySlug"),
            "epistemicVerdict": args.get("epistemicVerdict"),
            "verdictLabel": args.get("verdictLabel"),
            "anchorModules": args.get("anchorModules"),
            "debtSummary": args.get("debtSummary"),
            "tags": args.get("tags"),
        }
        body = str(args.get("body", ""))
        errors = validate_paper_frontmatter(fm)
        if not errors:
            errors.extend(paper_debt_data_errors(fm, *self._debt_reference()))
        if not body.strip():
            errors.append("paper.body must be non-empty MDX prose.")
        errors.extend(check_katex_balance(body))
        errors.extend(check_mdx_body_safety(body))

        warnings: List[str] = []
        path_shards = self._load_path_shards()
        if path_shards and isinstance(fm.get("anchorModules"), list):
            for idx, am in enumerate(fm["anchorModules"]):
                if isinstance(am, dict) and isinstance(am.get("file"), str):
                    if am["file"] not in path_shards:
                        msg = f"anchorModules[{idx}].file not found in static Lean snapshot: {am['file']}"
                        if strict_anchors:
                            errors.append(msg)
                        else:
                            warnings.append(msg)

        if errors:
            return False, {"ok": False, "error": "validation_failed", "errors": errors, "warnings": warnings}

        mdx = serialize_paper_mdx(fm, body)
        existed = target.exists()
        diff_preview = ""
        if existed:
            old_txt = target.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            new_txt = mdx.splitlines(keepends=True)
            diff_preview = "".join(
                difflib.unified_diff(old_txt, new_txt, fromfile=f"a/{target.name}", tofile=f"b/{target.name}", n=2)
            )[:4000]

        if dry_run:
            return True, {
                "ok": True,
                "dry_run": True,
                "action": "update" if existed else "create",
                "slug": target.stem,
                "file": target.relative_to(self.repo_root).as_posix(),
                "route": f"/papers/{target.stem}",
                "bytes": len(mdx.encode("utf-8")),
                "warnings": warnings,
                "diff": diff_preview,
                "preview": mdx[:6000],
            }

        existed, write_err = self._commit_mdx(target, mdx, overwrite)
        if write_err:
            return False, write_err
        result = {
            "ok": True,
            "dry_run": False,
            "action": "updated" if existed else "created",
            "slug": target.stem,
            "file": target.relative_to(self.repo_root).as_posix(),
            "route": f"/papers/{target.stem}",
            "bytes": len(mdx.encode("utf-8")),
            "warnings": warnings,
        }
        self.broker.publish("content_written", {"collection": "papers", **result})
        return True, result

    # ----- Tool 8: site_write_journal_chapter -----
    def site_write_journal_chapter(self, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        slug_raw = str(args.get("slug", "")).strip()
        target, err = self._safe_content_path("journal", slug_raw)
        if err or not target:
            return False, {"ok": False, "error": "invalid_slug", "message": err}

        flags, flag_err = self._parse_write_flags(args)
        if flag_err:
            return False, flag_err
        overwrite = flags["overwrite"]
        dry_run = flags["dry_run"]
        strict_anchors = flags["strict_anchors"]

        if target.exists() and not overwrite:
            return False, {"ok": False, "error": "already_exists", "file": target.relative_to(self.repo_root).as_posix()}

        fm: Dict[str, Any] = {
            "order": args.get("order"),
            "numeral": args.get("numeral"),
            "title": args.get("title"),
            "sessions": args.get("sessions"),
            "sessionStart": args.get("sessionStart"),
            "sessionEnd": args.get("sessionEnd"),
            "epigraph": args.get("epigraph"),
            "summary": args.get("summary"),
            "keyMilestone": args.get("keyMilestone"),
        }
        if args.get("anchorFile") is not None and str(args.get("anchorFile")).strip():
            fm["anchorFile"] = str(args["anchorFile"]).strip()

        body = str(args.get("body", ""))
        errors = validate_journal_frontmatter(fm)
        if not body.strip():
            errors.append("journal.body must be non-empty MDX prose.")
        errors.extend(check_katex_balance(body))
        errors.extend(check_mdx_body_safety(body))

        warnings: List[str] = []
        path_shards = self._load_path_shards()
        if path_shards and fm.get("anchorFile"):
            if fm["anchorFile"] not in path_shards:
                msg = f"anchorFile not found in static Lean snapshot: {fm['anchorFile']}"
                if strict_anchors:
                    errors.append(msg)
                else:
                    warnings.append(msg)

        if errors:
            return False, {"ok": False, "error": "validation_failed", "errors": errors, "warnings": warnings}

        mdx = serialize_journal_mdx(fm, body)
        existed = target.exists()
        diff_preview = ""
        if existed:
            old_txt = target.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            new_txt = mdx.splitlines(keepends=True)
            diff_preview = "".join(
                difflib.unified_diff(old_txt, new_txt, fromfile=f"a/{target.name}", tofile=f"b/{target.name}", n=2)
            )[:4000]

        if dry_run:
            return True, {
                "ok": True,
                "dry_run": True,
                "action": "update" if existed else "create",
                "slug": target.stem,
                "file": target.relative_to(self.repo_root).as_posix(),
                "route": f"/journal/{target.stem}",
                "bytes": len(mdx.encode("utf-8")),
                "warnings": warnings,
                "diff": diff_preview,
                "preview": mdx[:6000],
            }

        existed, write_err = self._commit_mdx(target, mdx, overwrite)
        if write_err:
            return False, write_err
        result = {
            "ok": True,
            "dry_run": False,
            "action": "updated" if existed else "created",
            "slug": target.stem,
            "file": target.relative_to(self.repo_root).as_posix(),
            "route": f"/journal/{target.stem}",
            "bytes": len(mdx.encode("utf-8")),
            "warnings": warnings,
        }
        self.broker.publish("content_written", {"collection": "journal", **result})
        return True, result

    # ----- Tool 9: site_validate_content -----
    def site_validate_content(self, check_shards: bool = True) -> Tuple[bool, Dict[str, Any]]:
        errors: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        path_shards = self._load_path_shards()
        line_count_cache: Dict[str, int] = {}

        def _lean_line_count(rel_file: str) -> Optional[int]:
            if rel_file in line_count_cache:
                return line_count_cache[rel_file]
            sid = path_shards.get(rel_file)
            if not sid:
                return None
            chunk = self._load_chunk(sid)
            src = chunk.get(rel_file)
            if not isinstance(src, str):
                return None
            cnt = len(src.splitlines())
            line_count_cache[rel_file] = cnt
            return cnt

        papers = self._list_mdx_entries("papers")
        journal = self._list_mdx_entries("journal")
        paper_slugs = {e["slug"] for e in papers}
        journal_slugs = {e["slug"] for e in journal}

        # Validate papers
        seen_paper_orders: Dict[int, str] = {}
        module_verdicts, manifests = self._debt_reference()
        for entry in papers:
            f_rel = entry["file"]
            fm = entry["frontmatter"]
            for pe in entry["parse_errors"]:
                errors.append({"file": f_rel, "kind": "frontmatter_parse", "message": pe})
            schema_errs = validate_paper_frontmatter(fm)
            for ve in schema_errs:
                errors.append({"file": f_rel, "kind": "schema", "message": ve})
            if not schema_errs:
                for de in paper_debt_data_errors(fm, module_verdicts, manifests):
                    errors.append({"file": f_rel, "kind": "debt_consistency", "message": de})
            ord_v = fm.get("order")
            if isinstance(ord_v, int):
                if ord_v in seen_paper_orders:
                    warnings.append({"file": f_rel, "kind": "duplicate_order", "message": f"Duplicate order {ord_v} also used by {seen_paper_orders[ord_v]}"})
                seen_paper_orders[ord_v] = f_rel

            if isinstance(fm.get("anchorModules"), list):
                for am in fm["anchorModules"]:
                    if not isinstance(am, dict):
                        continue
                    af = am.get("file")
                    if isinstance(af, str):
                        if af not in path_shards:
                            errors.append({"file": f_rel, "kind": "broken_anchor", "message": f"Anchor module missing from static Lean snapshot: {af}"})
                        elif isinstance(am.get("line"), int):
                            lc = _lean_line_count(af)
                            if lc is not None and am["line"] > lc:
                                errors.append({"file": f_rel, "kind": "anchor_line_oob", "message": f"{af}:{am['line']} exceeds file length ({lc} lines)."})

            raw_body = parse_frontmatter((self.repo_root / f_rel).read_text(encoding="utf-8", errors="replace"))[1]
            for ke in check_katex_balance(raw_body):
                errors.append({"file": f_rel, "kind": "katex_balance", "message": ke})
            for se in check_mdx_body_safety(raw_body):
                errors.append({"file": f_rel, "kind": "unsafe_mdx", "message": se})
            self._check_internal_links(f_rel, raw_body, paper_slugs, journal_slugs, path_shards, _lean_line_count, errors, warnings)

        # Validate journal chapters
        seen_journal_orders: Dict[int, str] = {}
        for entry in journal:
            f_rel = entry["file"]
            fm = entry["frontmatter"]
            for pe in entry["parse_errors"]:
                errors.append({"file": f_rel, "kind": "frontmatter_parse", "message": pe})
            for ve in validate_journal_frontmatter(fm):
                errors.append({"file": f_rel, "kind": "schema", "message": ve})
            ord_v = fm.get("order")
            if isinstance(ord_v, int):
                if ord_v in seen_journal_orders:
                    warnings.append({"file": f_rel, "kind": "duplicate_order", "message": f"Duplicate order {ord_v} also used by {seen_journal_orders[ord_v]}"})
                seen_journal_orders[ord_v] = f_rel
            af = fm.get("anchorFile")
            if isinstance(af, str) and af not in path_shards:
                errors.append({"file": f_rel, "kind": "broken_anchor", "message": f"anchorFile missing from static Lean snapshot: {af}"})

            raw_body = parse_frontmatter((self.repo_root / f_rel).read_text(encoding="utf-8", errors="replace"))[1]
            for ke in check_katex_balance(raw_body):
                errors.append({"file": f_rel, "kind": "katex_balance", "message": ke})
            for se in check_mdx_body_safety(raw_body):
                errors.append({"file": f_rel, "kind": "unsafe_mdx", "message": se})
            self._check_internal_links(f_rel, raw_body, paper_slugs, journal_slugs, path_shards, _lean_line_count, errors, warnings)

        # Validate JSON data shards & static API artifacts
        shards_checked = 0
        if check_shards:
            required_json = [
                self.data_root / "ledger.json",
                self.data_root / "modules-index.json",
                self.data_root / "timeline-1062.json",
                self.data_root / "papers-archive.json",
                self.data_root / "lean-path-shards.json",
                self.public_root / "api" / "atlas" / "manifest" / "v2",
                self.public_root / "api" / "intelligence",
                self.public_root / "api" / "events",
                self.public_root / "api" / "state",
                self.public_root / "api" / "unified-validation",
            ]
            for jp in required_json:
                if not jp.exists():
                    errors.append({"file": jp.name, "kind": "missing_data", "message": f"Required data file missing: {jp}"})
                else:
                    try:
                        json.loads(jp.read_text(encoding="utf-8"))
                        shards_checked += 1
                    except Exception as exc:
                        errors.append({"file": jp.name, "kind": "invalid_json", "message": str(exc)})

            chunks_dir = self.data_root / "lean-chunks"
            chunk_files = sorted(chunks_dir.glob("chunk-*.json")) if chunks_dir.exists() else []
            if len(chunk_files) != 32:
                warnings.append({"file": "public/data/lean-chunks", "kind": "shard_count", "message": f"Expected 32 Lean chunks, found {len(chunk_files)}."})
            for cf in chunk_files:
                try:
                    data = json.loads(cf.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        errors.append({"file": cf.name, "kind": "invalid_chunk", "message": "Chunk root must be a JSON object."})
                    shards_checked += 1
                except Exception as exc:
                    errors.append({"file": cf.name, "kind": "invalid_json", "message": str(exc)})

            self._check_vendor_provenance(errors, warnings)

        ok = len(errors) == 0
        return True, {
            "ok": ok,
            "valid": ok,
            "checked": {
                "papers": len(papers),
                "journal": len(journal),
                "json_shards": shards_checked,
                "lean_modules_mapped": len(path_shards),
            },
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors[:100],
            "warnings": warnings[:100],
        }

    def _check_vendor_provenance(self, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
        """Verify public/vendor bundles against the sha256 hashes in public/vendor/PROVENANCE.json."""
        prov_path = self.public_root / "vendor" / "PROVENANCE.json"
        if not prov_path.exists():
            warnings.append({"file": "public/vendor/PROVENANCE.json", "kind": "vendor_provenance", "message": "No provenance record for public/vendor bundles."})
            return
        try:
            outputs = json.loads(prov_path.read_text(encoding="utf-8")).get("outputs")
            if not isinstance(outputs, dict) or not outputs:
                raise ValueError("'outputs' must be a non-empty object of path -> sha256")
        except Exception as exc:
            errors.append({"file": "public/vendor/PROVENANCE.json", "kind": "vendor_provenance", "message": f"Unreadable provenance record: {exc}"})
            return
        for rel, digest in outputs.items():
            if not isinstance(rel, str) or not re.fullmatch(r"vendor/[A-Za-z0-9._-]+", rel) or not isinstance(digest, str):
                errors.append({"file": "public/vendor/PROVENANCE.json", "kind": "vendor_provenance", "message": f"Invalid output entry {rel!r}."})
                continue
            fp = self.public_root / rel
            if not fp.is_file():
                errors.append({"file": f"public/{rel}", "kind": "vendor_provenance", "message": "Bundle listed in PROVENANCE.json is missing."})
                continue
            # LF-normalised, matching scripts/build-visualizers.mjs, so autocrlf checkouts verify too.
            actual = hashlib.sha256(fp.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            if actual != digest.lower():
                errors.append({
                    "file": f"public/{rel}",
                    "kind": "vendor_provenance",
                    "message": f"sha256 {actual} does not match PROVENANCE.json ({digest}); rebuild with scripts/build-visualizers.mjs instead of editing bundles by hand.",
                })

    def _check_internal_links(
        self,
        f_rel: str,
        body: str,
        paper_slugs: set,
        journal_slugs: set,
        path_shards: Dict[str, str],
        lean_line_count_fn: Any,
        errors: List[Dict[str, Any]],
        warnings: List[Dict[str, Any]],
    ) -> None:
        links = re.findall(r"\]\((/[^)\s]+)\)", body) + re.findall(r'href="(/[^"]+)"', body)
        for url in links:
            parsed = urllib.parse.urlsplit(url)
            path = parsed.path.rstrip("/") or "/"
            if path == "/explore":
                qs = urllib.parse.parse_qs(parsed.query)
                mod = (qs.get("module") or [""])[0].strip()
                if mod:
                    if mod not in path_shards:
                        errors.append({"file": f_rel, "kind": "broken_lean_link", "message": f"Explore link points to missing Lean file: {mod}"})
                    else:
                        ln = (qs.get("line") or [""])[0].strip()
                        if ln.isdigit():
                            lc = lean_line_count_fn(mod)
                            if lc is not None and int(ln) > lc:
                                errors.append({"file": f_rel, "kind": "link_line_oob", "message": f"Explore link {mod}:{ln} exceeds file length ({lc} lines)."})
            elif path.startswith("/papers/"):
                sub = path[len("/papers/") :]
                if sub != "archive" and sub not in paper_slugs:
                    errors.append({"file": f_rel, "kind": "broken_internal_link", "message": f"Unknown paper route: {url}"})
            elif path.startswith("/journal/"):
                sub = path[len("/journal/") :]
                if sub not in journal_slugs:
                    errors.append({"file": f_rel, "kind": "broken_internal_link", "message": f"Unknown journal route: {url}"})
            elif path not in STATIC_ROUTES:
                warnings.append({"file": f_rel, "kind": "unrecognized_route", "message": f"Unrecognized internal route: {url}"})

    # ----- Tool 10: site_build -----
    def site_build(self, target: str = "build", timeout_seconds: int = 180, confirm: bool = False) -> Tuple[bool, Dict[str, Any]]:
        tgt = str(target or "build").strip().lower()
        if tgt not in ("build", "extract", "visualizers", "all"):
            return False, {"ok": False, "error": "invalid_target", "valid": ["build", "extract", "visualizers", "all"]}
        if tgt in PIPELINE_TARGETS and not pipelines_allowed():
            # extract/visualizers execute code from PHYSPROOF_EARLY_DIR and rewrite committed public/ data.
            return False, {
                "ok": False,
                "error": "pipelines_disabled",
                "target": tgt,
                "message": f"target={tgt!r} runs code from the PhysProof-early checkout and rewrites public/data, public/api "
                "and public/vendor. Start the server with PHYSPROOF_SITE_ALLOW_PIPELINES=1 to allow it, or use target='build'.",
            }
        if confirm is not True:
            # Building compiles every MDX file and runs project scripts as the current user.
            return False, {
                "ok": False,
                "error": "confirmation_required",
                "target": tgt,
                "message": "site_build runs project code (npm/node/python) as the current user. "
                "Get the user's approval, then call again with confirm: true.",
            }
        timeout = max(10, min(600, int(timeout_seconds or 180)))

        npm_bin = "npm.cmd" if os.name == "nt" else "npm"
        node_bin = shutil.which("node") or "node"
        py_bin = sys.executable

        steps: List[Tuple[str, List[str]]] = []
        if tgt in ("extract", "all"):
            steps.append(("extract", [py_bin, str(self.repo_root / "scripts" / "extract-early.py")]))
        if tgt in ("visualizers", "all"):
            steps.append(("visualizers", [node_bin, str(self.repo_root / "scripts" / "build-visualizers.mjs")]))
        if tgt in ("build", "all"):
            steps.append(("build", [npm_bin, "run", "build"]))

        if tgt in ("extract", "visualizers", "all"):
            early_dir = pathlib.Path(
                os.environ.get("PHYSPROOF_EARLY_DIR") or (self.repo_root.parent / "PhysProof-early")
            ).resolve()
            if not early_dir.exists():
                return False, {
                    "ok": False,
                    "error": "early_corpus_not_found",
                    "target": tgt,
                    "hint": "Set PHYSPROOF_EARLY_DIR=/path/to/PhysProof-early to run extract/visualizers, or use target='build' for the standalone static site build.",
                }

        self.broker.publish("build_started", {"target": tgt})
        t0 = time.monotonic()
        step_results: List[Dict[str, Any]] = []
        all_ok = True

        for name, cmd in steps:
            st = time.monotonic()
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(self.repo_root),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    env=build_subprocess_env(self.repo_root),
                )
                dt = round(time.monotonic() - st, 2)
                step_ok = proc.returncode == 0
                step_results.append(
                    {
                        "step": name,
                        "ok": step_ok,
                        "exit_code": proc.returncode,
                        "duration_seconds": dt,
                        "stdout_tail": proc.stdout[-3000:],
                        "stderr_tail": proc.stderr[-2000:],
                    }
                )
                if not step_ok:
                    all_ok = False
                    break
            except subprocess.TimeoutExpired:
                all_ok = False
                step_results.append({"step": name, "ok": False, "exit_code": -1, "error": f"Timed out after {timeout}s"})
                break
            except Exception as exc:
                all_ok = False
                step_results.append({"step": name, "ok": False, "exit_code": -1, "error": str(exc)})
                break

        total_dt = round(time.monotonic() - t0, 2)
        payload = {
            "ok": all_ok,
            "target": tgt,
            "duration_seconds": total_dt,
            "steps": step_results,
        }
        self.broker.publish("build_finished", {"target": tgt, "ok": all_ok, "duration_seconds": total_dt})
        return all_ok, payload

    # ----- Resource Reader -----
    def read_resource(self, uri: str) -> Tuple[bool, str]:
        if uri == "physproof-site://status":
            _, data = self.site_status()
            return True, json.dumps(data, indent=2, ensure_ascii=False)
        if uri == "physproof-site://ledger":
            _, data = self.site_ledger("all")
            return True, json.dumps(data, indent=2, ensure_ascii=False)
        if uri == "physproof-site://papers":
            _, p = self.site_list_content("papers")
            _, a = self.site_list_content("archive")
            return True, json.dumps({"flagship": p.get("papers", []), "archive": a.get("archive", {})}, indent=2, ensure_ascii=False)
        if uri == "physproof-site://journal":
            _, j = self.site_list_content("journal")
            return True, json.dumps({"chapters": j.get("journal", [])}, indent=2, ensure_ascii=False)
        return False, json.dumps({"error": "resource_not_found", "uri": uri})

    # ----- Prompt Builder -----
    def get_prompt(self, name: str, arguments: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if name == "draft-flagship-paper":
            topic = str(arguments.get("topic") or "<research topic>").strip()
            legacy = str(arguments.get("legacy_slug") or "").strip()
            legacy_hint = f" Cross-reference archived legacy manuscript `Papers/{legacy}/`." if legacy else ""
            text = (
                f"Draft a new Flagship Monograph paper for physproof.thisness.us on: {topic}.{legacy_hint}\n\n"
                "Follow the Swiss Architectural Monograph & Honest-Count protocol:\n"
                "1. Call `site_ledger` and `site_search_corpus` to gather exact verified module/axiom/sorry metrics.\n"
                "2. Inspect every cited Lean 4 anchor module using `site_read_lean_module` so line numbers and theorem names match the exact static snapshot.\n"
                "3. Disclose every axiom, open sorry, permanent admission, and negative control with zero overclaiming.\n"
                "4. Preview the MDX output with `site_write_paper(..., dry_run=true)` first, verify KaTeX math balance, then write and run `site_validate_content`. Ask the user before running `site_build(confirm=true)`."
            )
            return True, {
                "description": "Draft a schema-validated, honest-count Flagship Paper MDX monograph.",
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
            }
        if name == "audit-monograph-honesty":
            slug = str(arguments.get("slug") or "").strip()
            scope_txt = f"paper/chapter `{slug}`" if slug else "all Flagship Papers and Era Journal chapters"
            text = (
                f"Perform a rigorous epistemic & technical honesty audit of {scope_txt} on physproof.thisness.us:\n"
                "1. Call `site_validate_content` to verify frontmatter schemas, internal links, KaTeX delimiters, and JSON data shards.\n"
                "2. Call `site_ledger` to pull authoritative session, purity, sorry, and benchmark counts.\n"
                "3. Read the target MDX via `site_read_content` and spot-check cited Lean anchor declarations via `site_read_lean_module`.\n"
                "4. Report any numeric drift, missing axiom disclosure, broken anchor line numbers, or overstated verdicts."
            )
            return True, {
                "description": "Audit PhysProof monograph prose against the Honest Ledger and Lean 4 source shards.",
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
            }
        if name == "explore-lean-corpus":
            query = str(arguments.get("query") or "YangMills").strip()
            text = (
                f"Investigate `{query}` across the archived PhysProof-early corpus (1,062 sessions, 1,367 Lean 4 modules):\n"
                "1. Call `site_search_corpus(query=..., scope='all')` to locate matching modules, sessions, papers, and journal chapters.\n"
                "2. Call `site_read_lean_module` on the top 2–3 anchor modules to inspect exact Lean 4 theorem statements, imports, and epistemic verdicts.\n"
                "3. Synthesize what was proved pure-kernel, what rests on named axioms, and what remains honestly open."
            )
            return True, {
                "description": "Explore theorems, sessions, and papers across the 1,367-module PhysProof Lean corpus.",
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
            }
        return False, {"error": "prompt_not_found", "name": name}

    # ----- Unified Tool Dispatch -----
    def call_tool(self, name: str, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
        if not isinstance(args, dict):
            args = {}

        def _ints(spec: Dict[str, Optional[int]]) -> Tuple[Dict[str, Optional[int]], Optional[Dict[str, Any]]]:
            vals: Dict[str, Optional[int]] = {}
            errs: List[str] = []
            for key, default in spec.items():
                v, e = parse_int_arg(args, key, default)
                if e:
                    errs.append(e)
                vals[key] = v
            if errs:
                return vals, {"ok": False, "error": "invalid_arguments", "errors": errs}
            return vals, None

        if name == "site_status":
            return self.site_status()
        if name == "site_ledger":
            return self.site_ledger(section=str(args.get("section", "all")))
        if name == "site_search_corpus":
            nums, num_err = _ints({"limit": 20})
            if num_err:
                return False, num_err
            verdict = args.get("verdict")
            return self.site_search_corpus(
                query=str(args.get("query", "")),
                scope=str(args.get("scope", "all")),
                verdict=str(verdict) if verdict not in (None, "") else None,
                limit=int(nums["limit"] or 20),
            )
        if name == "site_read_lean_module":
            full_flag, full_err = parse_bool_arg(args, "full", False)
            nums, num_err = _ints({"start_line": None, "end_line": None, "max_lines": 250})
            if full_err or num_err:
                errs = ([full_err] if full_err else []) + (num_err["errors"] if num_err else [])
                return False, {"ok": False, "error": "invalid_arguments", "errors": errs}
            return self.site_read_lean_module(
                module=str(args.get("module", "")),
                start_line=nums["start_line"],
                end_line=nums["end_line"],
                max_lines=int(nums["max_lines"] or 250),
                full=full_flag,
            )
        if name == "site_list_content":
            return self.site_list_content(kind=str(args.get("kind", "all")))
        if name == "site_read_content":
            return self.site_read_content(
                collection=str(args.get("collection", "")),
                slug=str(args.get("slug", "")),
            )
        if name == "site_write_paper":
            return self.site_write_paper(args)
        if name == "site_write_journal_chapter":
            return self.site_write_journal_chapter(args)
        if name == "site_validate_content":
            check_shards, cs_err = parse_bool_arg(args, "check_shards", True)
            if cs_err:
                return False, {"ok": False, "error": "invalid_arguments", "errors": [cs_err]}
            return self.site_validate_content(check_shards=bool(check_shards))
        if name == "site_build":
            nums, num_err = _ints({"timeout_seconds": 180})
            if num_err:
                return False, num_err
            return self.site_build(
                target=str(args.get("target", "build")),
                timeout_seconds=int(nums["timeout_seconds"] or 180),
                confirm=args.get("confirm") is True,
            )
        return False, {"ok": False, "error": "unknown_tool", "tool": name}


# ---------------------------------------------------------------------------
# MCP Schema Definitions (10 Tools · 4 Resources · 3 Prompts)
# ---------------------------------------------------------------------------

def _tool_spec(
    name: str,
    title: str,
    description: str,
    properties: Dict[str, Any],
    required: Optional[List[str]] = None,
    read_only: bool = False,
    destructive: bool = False,
    idempotent: bool = True,
) -> Dict[str, Any]:
    schema: Dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": schema,
        "annotations": {
            "title": title,
            "readOnlyHint": read_only,
            "destructiveHint": destructive,
            "idempotentHint": idempotent,
            "openWorldHint": False,
        },
    }


TOOLS_SPEC: List[Dict[str, Any]] = [
    _tool_spec(
        "site_status",
        "Get PhysProof Monograph Status",
        "Return site metadata, live URL (https://physproof.thisness.us), content counts (flagship papers, legacy archive, era chapters, sessions, Lean modules & chunks), build status, and MCP state.",
        {},
        read_only=True,
    ),
    _tool_spec(
        "site_ledger",
        "Read Honest Ledger Metrics",
        "Read the authoritative Honest Ledger (public/data/ledger.json): headline counts, epistemic breakdown (genuine, axiom_discharged, specified, open_sorrys, permanent_admissions), empirical benchmarks, phases, landmarks, and kernel-refuted dead ends.",
        {
            "section": {
                "type": "string",
                "enum": ["all", "corpus", "headline", "epistemic", "empirical", "phases", "subareas", "landmarks", "dead_ends"],
                "description": "Ledger section to return (default: 'all').",
            }
        },
        read_only=True,
    ),
    _tool_spec(
        "site_search_corpus",
        "Search Modules, Sessions, Papers & Lean Source",
        "Fast search across all 1,367 Lean 4 modules/symbols, 987 session chronicle logs, 8 Flagship Papers, 30 legacy archive papers, 10 Era Journal chapters, or full-text across the 32 sharded Lean source chunks.",
        {
            "query": {"type": "string", "description": "Search keywords, theorem name, session topic, or phrase."},
            "scope": {
                "type": "string",
                "enum": ["all", "modules", "sessions", "papers", "journal", "lean_source"],
                "description": "Search scope (default: 'all'; use 'lean_source' for full-text search across all 32 Lean chunks).",
            },
            "verdict": {
                "type": "string",
                "enum": list(VALID_VERDICTS),
                "description": "Optional epistemic verdict filter for module hits.",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Max hits per category (default: 20)."},
        },
        required=["query"],
        read_only=True,
    ),
    _tool_spec(
        "site_read_lean_module",
        "Read Lean 4 Module Source & Metadata",
        "Fetch full or line-sliced Lean 4 source code and dependency/audit metadata of any module directly from the 32 sharded public/data/lean-chunks/*.json files.",
        {
            "module": {
                "type": "string",
                "description": "Lean file path (e.g. 'PhysProof/Targets/YangMillsMassGap.lean') or dotted module name (e.g. 'PhysProof.Targets.YangMillsMassGap').",
            },
            "start_line": {"type": "integer", "minimum": 1, "description": "1-indexed start line (default: 1)."},
            "end_line": {"type": "integer", "minimum": 1, "description": "1-indexed end line inclusive."},
            "max_lines": {"type": "integer", "minimum": 1, "maximum": 2000, "description": "Max lines to return (default: 250)."},
            "full": {"type": "boolean", "description": "Return entire module up to 5,000 lines (default: false)."},
        },
        required=["module"],
        read_only=True,
    ),
    _tool_spec(
        "site_list_content",
        "List Papers, Journal Chapters, Archive & Routes",
        "List all Flagship Papers (src/content/papers/), Era Journal chapters (src/content/journal/), Legacy Archive papers, and all static + dynamic Astro routes.",
        {
            "kind": {
                "type": "string",
                "enum": ["all", "papers", "journal", "archive", "routes"],
                "description": "Content catalog subset to return (default: 'all').",
            }
        },
        read_only=True,
    ),
    _tool_spec(
        "site_read_content",
        "Read Flagship Paper or Era Journal MDX",
        "Read parsed YAML frontmatter, raw MDX body, heading outline, and Lean anchor links for any paper or era journal chapter.",
        {
            "collection": {"type": "string", "enum": ["papers", "journal"], "description": "Content collection."},
            "slug": {"type": "string", "description": "MDX slug (e.g. 'yang-mills-frontier' or '01-genesis')."},
        },
        required=["collection", "slug"],
        read_only=True,
    ),
    _tool_spec(
        "site_write_paper",
        "Create or Update Flagship Paper MDX",
        "Create or update a Flagship MDX paper in src/content/papers/<slug>.mdx with strict Zod-matching frontmatter validation, honest-debt consistency rules (verdict vs. debtSummary, anchor module verdicts, archive manifest), KaTeX balance check, path-traversal guard, and optional dry_run preview.",
        {
            "slug": {"type": "string", "description": "Lowercase kebab-case slug (e.g. 'spectral-gap-note')."},
            "order": {"type": "integer", "description": "Display sort order."},
            "number": {"type": "string", "description": "Two-digit paper number string (e.g. '09')."},
            "title": {"type": "string"},
            "subtitle": {"type": "string"},
            "abstract": {"type": "string"},
            "sessions": {"type": "string", "description": "Session span (e.g. '801–1062')."},
            "legacySlug": {"type": "string", "description": "Archived Papers/<legacySlug>/ directory name."},
            "epistemicVerdict": {
                "type": "string",
                "enum": list(VALID_VERDICTS),
                "description": "Worst debt wins: 'pure' needs 0 axioms and 0 sorrys; 'axiom_backed' needs axioms > 0 and 0 sorrys; any sorrys need 'open_sorry' or 'permanent'. No listed anchor may have a worse modules-index verdict.",
            },
            "verdictLabel": {"type": "string", "description": "Chip text; any 'N axioms' / 'N sorrys' it states must equal debtSummary."},
            "anchorModules": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "module": {"type": "string"},
                        "file": {"type": "string"},
                        "line": {"type": "integer"},
                        "note": {"type": "string"},
                    },
                    "required": ["module", "file", "note"],
                },
            },
            "debtSummary": {
                "type": "object",
                "description": "Must equal the Papers/<legacySlug> manifest in papers-archive.json when one exists; otherwise anchors must equal the number of anchorModules.",
                "properties": {
                    "anchors": {"type": "integer"},
                    "closure": {"type": "integer"},
                    "axioms": {"type": "integer"},
                    "sorrys": {"type": "integer"},
                },
                "required": ["anchors", "closure", "axioms", "sorrys"],
            },
            "tags": {"type": "array", "items": {"type": "string"}},
            "body": {"type": "string", "description": "Markdown body with optional KaTeX math. MDX code is rejected: no import/export, no {expressions} outside math, only plain tags (div, span, p, em, strong, code, ...) with at most a class attribute; write literal braces as &#123; / &#125;."},
            "dry_run": {"type": "boolean", "description": "Preview generated MDX and diff without writing to disk (default: false)."},
            "overwrite": {"type": "boolean", "description": "Allow replacing an existing slug (default: false)."},
            "strict_anchors": {"type": "boolean", "description": "Fail if any anchorModules[].file is absent from static Lean shards (default: false)."},
        },
        required=[
            "slug", "order", "number", "title", "subtitle", "abstract", "sessions",
            "legacySlug", "epistemicVerdict", "verdictLabel", "anchorModules", "debtSummary", "tags", "body",
        ],
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
    _tool_spec(
        "site_write_journal_chapter",
        "Create or Update Era Journal Chapter MDX",
        "Create or update an Era Journal MDX chapter in src/content/journal/<slug>.mdx with strict schema validation, KaTeX check, path-traversal guard, and optional dry_run preview.",
        {
            "slug": {"type": "string", "description": "Lowercase kebab-case slug (e.g. '11-epilogue')."},
            "order": {"type": "integer"},
            "numeral": {"type": "string", "description": "Roman numeral (e.g. 'XI')."},
            "title": {"type": "string"},
            "sessions": {"type": "string", "description": "Session span label (e.g. '900–1062')."},
            "sessionStart": {"type": "integer"},
            "sessionEnd": {"type": "integer"},
            "epigraph": {"type": "string"},
            "summary": {"type": "string"},
            "keyMilestone": {"type": "string"},
            "anchorFile": {"type": "string", "description": "Optional primary Lean anchor path."},
            "body": {"type": "string", "description": "Markdown chapter body with optional KaTeX math (same MDX safety rules as site_write_paper)."},
            "dry_run": {"type": "boolean", "description": "Preview generated MDX and diff without writing to disk (default: false)."},
            "overwrite": {"type": "boolean", "description": "Allow replacing an existing slug (default: false)."},
            "strict_anchors": {"type": "boolean", "description": "Fail if anchorFile is absent from static Lean shards (default: false)."},
        },
        required=[
            "slug", "order", "numeral", "title", "sessions", "sessionStart", "sessionEnd",
            "epigraph", "summary", "keyMilestone", "body",
        ],
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
    _tool_spec(
        "site_validate_content",
        "Validate MDX Schemas, Links, KaTeX & Data Shards",
        "Audit all Flagship Papers and Era Journal MDX files for frontmatter schema conformance, broken internal/Lean anchor links, out-of-bounds line numbers, unbalanced KaTeX math delimiters, and JSON data shard integrity.",
        {
            "check_shards": {"type": "boolean", "description": "Also parse-check all 32 Lean chunks and public/api/* JSON artifacts (default: true)."}
        },
        read_only=True,
    ),
    _tool_spec(
        "site_build",
        "Run Static Site Build or Data Pipelines",
        "Execute npm run build (Astro static production build -> dist/) or optional extract / visualizers pipelines with structured exit code, duration, and log tail. Runs project code as the current user and rewrites dist/: requires confirm=true, which an agent must only send after the user approved the build.",
        {
            "target": {
                "type": "string",
                "enum": ["build", "extract", "visualizers", "all"],
                "description": "Pipeline target to run (default: 'build'). 'extract', 'visualizers' and 'all' run code from the PhysProof-early checkout and rewrite public/; they are refused unless the server was started with PHYSPROOF_SITE_ALLOW_PIPELINES=1.",
            },
            "timeout_seconds": {"type": "integer", "minimum": 10, "maximum": 600, "description": "Command timeout in seconds (default: 180)."},
            "confirm": {"type": "boolean", "description": "Must be true; confirms the user approved running the build."},
        },
        required=["confirm"],
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
]

RESOURCES_SPEC: List[Dict[str, Any]] = [
    {"uri": "physproof-site://status", "name": "Site Metadata & Build Status", "mimeType": "application/json"},
    {"uri": "physproof-site://ledger", "name": "Authoritative Honest Ledger", "mimeType": "application/json"},
    {"uri": "physproof-site://papers", "name": "Flagship & Legacy Papers Catalog", "mimeType": "application/json"},
    {"uri": "physproof-site://journal", "name": "Era Journal Chapters Catalog", "mimeType": "application/json"},
]

PROMPTS_SPEC: List[Dict[str, Any]] = [
    {
        "name": "draft-flagship-paper",
        "description": "Draft a schema-validated Flagship MDX paper grounded in Lean 4 source shards and Honest Ledger metrics.",
        "arguments": [
            {"name": "topic", "description": "Topic or theorem area for the monograph", "required": True},
            {"name": "legacy_slug", "description": "Optional legacy Papers/<slug>/ directory to distill", "required": False},
        ],
    },
    {
        "name": "audit-monograph-honesty",
        "description": "Audit Flagship Papers and Era Journal chapters against the Honest Ledger and Lean 4 source shards.",
        "arguments": [
            {"name": "slug", "description": "Optional specific paper or journal slug to audit", "required": False},
        ],
    },
    {
        "name": "explore-lean-corpus",
        "description": "Search and inspect theorems, sessions, and papers across all 1,367 archived Lean 4 modules.",
        "arguments": [
            {"name": "query", "description": "Theorem, concept, or module keyword to explore", "required": True},
        ],
    },
]


# ---------------------------------------------------------------------------
# MCP JSON-RPC 2.0 Dispatcher
# ---------------------------------------------------------------------------

def handle_rpc(engine: PhysProofSiteEngine, req: Dict[str, Any]) -> Tuple[int, Optional[Dict[str, Any]]]:
    if not isinstance(req, dict):
        return 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = str(req.get("method", ""))
    has_id = "id" in req
    rid = req.get("id")
    params = req.get("params")
    if params is None:
        params = {}

    if not is_mcp_enabled():
        if not has_id:
            return 503, None
        return 503, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": "mcp_disabled"}}

    if method.startswith("notifications/") or not has_id:
        return 202, None

    def _invalid_params(message: str) -> Tuple[int, Dict[str, Any]]:
        return 200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Invalid params: {message}"}}

    if not isinstance(params, dict):
        return _invalid_params("'params' must be an object.")
    if method in ("tools/call", "prompts/get"):
        call_args = params.get("arguments")
        if call_args is None:
            call_args = {}
        if not isinstance(call_args, dict):
            return _invalid_params("'arguments' must be an object.")

    if method == "initialize":
        ver = str(params.get("protocolVersion", "2025-11-25"))
        return 200, {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": ver if ver in SUPPORTED_PROTOCOLS else "2025-11-25",
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return 200, {"jsonrpc": "2.0", "id": rid, "result": {}}

    if method == "tools/list":
        return 200, {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS_SPEC}}

    if method == "resources/list":
        return 200, {"jsonrpc": "2.0", "id": rid, "result": {"resources": RESOURCES_SPEC}}

    if method == "resources/read":
        uri = str(params.get("uri", ""))
        ok, txt = engine.read_resource(uri)
        if not ok:
            return 200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": f"Resource not found: {uri}"}}
        return 200, {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {"contents": [{"uri": uri, "mimeType": "application/json", "text": txt}]},
        }

    if method == "prompts/list":
        return 200, {"jsonrpc": "2.0", "id": rid, "result": {"prompts": PROMPTS_SPEC}}

    if method == "prompts/get":
        pname = str(params.get("name", ""))
        ok, res = engine.get_prompt(pname, call_args)
        if not ok:
            return 200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Prompt not found: {pname}"}}
        return 200, {"jsonrpc": "2.0", "id": rid, "result": res}

    if method == "tools/call":
        tname = str(params.get("name", ""))
        ok, payload = engine.call_tool(tname, call_args)
        safe_payload = redact_secrets(payload)
        return 200, {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "content": [{"type": "text", "text": json.dumps(safe_payload, indent=2, ensure_ascii=False)}],
                "structuredContent": safe_payload,
                "isError": not ok,
            },
        }

    return 200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def dispatch_rpc(engine: PhysProofSiteEngine, req: Any) -> Tuple[int, Optional[Dict[str, Any]]]:
    """handle_rpc that never raises: an unexpected exception becomes JSON-RPC -32603 for that request only."""
    try:
        return handle_rpc(engine, req)
    except Exception as exc:
        sys.stderr.write(f"[{SERVER_NAME}] internal error handling request: {type(exc).__name__}: {exc}\n")
        if not isinstance(req, dict) or "id" not in req:
            return 202, None
        return 200, {
            "jsonrpc": "2.0",
            "id": req.get("id"),
            "error": {"code": -32603, "message": f"Internal error: {type(exc).__name__}"},
        }


# ---------------------------------------------------------------------------
# OpenAPI 3.1 & Agent Manifest Builders
# ---------------------------------------------------------------------------

def build_agent_manifest(base_url: str) -> Dict[str, Any]:
    return {
        "name": SERVER_NAME,
        "version": SERVER_VERSION,
        "description": "AI-native read & write MCP/REST/SSE control plane for the PhysProof Swiss Architectural Monograph & 1,367-module Lean 4 corpus.",
        "live_site": LIVE_URL,
        "repository": SITE_REPO_URL,
        "endpoints": {
            "mcp": f"{base_url}/mcp",
            "openapi": f"{base_url}/openapi.json",
            "status": f"{base_url}/api/v1/status",
            "ledger": f"{base_url}/api/v1/ledger",
            "search": f"{base_url}/api/v1/search",
            "lean": f"{base_url}/api/v1/lean",
            "content": f"{base_url}/api/v1/content",
            "validate": f"{base_url}/api/v1/validate",
            "events_sse": f"{base_url}/api/v1/events",
            "tool_dispatch": f"{base_url}/api/v1/tool/{{tool_name}}",
        },
        "protocols": sorted(SUPPORTED_PROTOCOLS),
        "tools": [t["name"] for t in TOOLS_SPEC],
        "resources": [r["uri"] for r in RESOURCES_SPEC],
        "prompts": [p["name"] for p in PROMPTS_SPEC],
        "security": {
            "loopback_default": True,
            "browser_origin_blocked": True,
            "bearer_token_optional": True,
            "kill_switch_env": "PHYSPROOF_SITE_MCP_ENABLED",
        },
    }


def build_openapi_spec(base_url: str) -> Dict[str, Any]:
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "PhysProof Site AI-Native Control API",
            "version": SERVER_VERSION,
            "description": "Local Streamable HTTP MCP, REST v1, and SSE API for reading, authoring, validating, and building the PhysProof monograph (https://physproof.thisness.us).",
            "license": {"name": "MIT"},
        },
        "servers": [{"url": base_url}],
        "paths": {
            "/mcp": {
                "post": {
                    "summary": "Streamable HTTP MCP JSON-RPC 2.0 endpoint",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "JSON-RPC 2.0 response"}, "202": {"description": "Notification accepted"}},
                }
            },
            "/.well-known/agent.json": {
                "get": {"summary": "Agent Discovery Manifest", "responses": {"200": {"description": "Manifest JSON"}}}
            },
            "/api/v1/status": {
                "get": {"summary": "Get site status, content counts, and build state", "responses": {"200": {"description": "Status JSON"}}}
            },
            "/api/v1/ledger": {
                "get": {
                    "summary": "Read Honest Ledger metrics",
                    "parameters": [{"name": "section", "in": "query", "schema": {"type": "string", "default": "all"}}],
                    "responses": {"200": {"description": "Ledger JSON"}},
                }
            },
            "/api/v1/search": {
                "get": {
                    "summary": "Search modules, sessions, papers, journal, or Lean source",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "scope", "in": "query", "schema": {"type": "string", "default": "all"}},
                        {"name": "verdict", "in": "query", "schema": {"type": "string"}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 20}},
                    ],
                    "responses": {"200": {"description": "Search hits"}},
                }
            },
            "/api/v1/lean": {
                "get": {
                    "summary": "Read Lean 4 module source from sharded static chunks",
                    "parameters": [
                        {"name": "module", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "start_line", "in": "query", "schema": {"type": "integer"}},
                        {"name": "end_line", "in": "query", "schema": {"type": "integer"}},
                        {"name": "max_lines", "in": "query", "schema": {"type": "integer", "default": 250}},
                        {"name": "full", "in": "query", "schema": {"type": "boolean", "default": False}},
                    ],
                    "responses": {"200": {"description": "Lean source & metadata"}},
                }
            },
            "/api/v1/content": {
                "get": {
                    "summary": "List papers, journal chapters, archive, and routes",
                    "parameters": [{"name": "kind", "in": "query", "schema": {"type": "string", "default": "all"}}],
                    "responses": {"200": {"description": "Content catalog"}},
                }
            },
            "/api/v1/content/{collection}/{slug}": {
                "get": {
                    "summary": "Read frontmatter and MDX body of a paper or journal chapter",
                    "parameters": [
                        {"name": "collection", "in": "path", "required": True, "schema": {"type": "string", "enum": ["papers", "journal"]}},
                        {"name": "slug", "in": "path", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "MDX content & metadata"}},
                }
            },
            "/api/v1/validate": {
                "get": {
                    "summary": "Validate all MDX schemas, internal links, KaTeX math balance, and JSON shards",
                    "parameters": [{"name": "check_shards", "in": "query", "schema": {"type": "boolean", "default": True}}],
                    "responses": {"200": {"description": "Validation report"}},
                }
            },
            "/api/v1/papers": {
                "post": {
                    "summary": "Create or update a Flagship Paper MDX",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": TOOLS_SPEC[6]["inputSchema"]}}},
                    "responses": {"200": {"description": "Write or dry_run preview result"}},
                }
            },
            "/api/v1/journal": {
                "post": {
                    "summary": "Create or update an Era Journal MDX chapter",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": TOOLS_SPEC[7]["inputSchema"]}}},
                    "responses": {"200": {"description": "Write or dry_run preview result"}},
                }
            },
            "/api/v1/build": {
                "post": {
                    "summary": "Run static site build or data pipeline",
                    "requestBody": {"required": False, "content": {"application/json": {"schema": TOOLS_SPEC[9]["inputSchema"]}}},
                    "responses": {"200": {"description": "Build execution result"}},
                }
            },
            "/api/v1/tool/{tool_name}": {
                "post": {
                    "summary": "Invoke any MCP tool directly via REST JSON",
                    "parameters": [{"name": "tool_name", "in": "path", "required": True, "schema": {"type": "string"}}],
                    "requestBody": {"required": False, "content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"200": {"description": "Tool structured output"}},
                }
            },
            "/api/v1/events": {
                "get": {
                    "summary": "Live Server-Sent Events (SSE) stream",
                    "responses": {"200": {"description": "text/event-stream"}},
                }
            },
        },
    }


# ---------------------------------------------------------------------------
# Streamable HTTP MCP + REST API v1 + SSE Server
# ---------------------------------------------------------------------------

class ThreadingMCPHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        engine: PhysProofSiteEngine,
        token: str,
        base_url: str,
    ) -> None:
        self.engine = engine
        self.token = token
        self.base_url = base_url
        super().__init__(server_address, MCPHTTPRequestHandler)


class MCPHTTPRequestHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Socket timeout for reads (request line, headers, body) and idle keep-alive connections, so a
    # slow or stalled client cannot pin a handler thread. SSE writes keepalives every 15 s, well inside it.
    timeout = 30

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("PHYSPROOF_SITE_MCP_QUIET") == "1":
            return
        sys.stderr.write(f"[{SERVER_NAME}] {self.address_string()} - {fmt % args}\n")

    def send_response(self, code: int, message: Optional[str] = None) -> None:
        self._response_started = True
        super().send_response(code, message)

    def _guarded(self, route: Any) -> None:
        """Run a route; an unexpected exception becomes a JSON 500 instead of a dropped connection."""
        self._response_started = False
        try:
            route()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:
            sys.stderr.write(f"[{SERVER_NAME}] internal error on {self.command} {self.path.split('?', 1)[0]}: {type(exc).__name__}: {exc}\n")
            self.close_connection = True
            if not self._response_started:
                try:
                    self._send_json(500, {"ok": False, "error": "internal_error", "type": type(exc).__name__})
                except Exception:
                    pass

    def do_GET(self) -> None:
        self._guarded(self._route_get)

    def do_POST(self) -> None:
        self._guarded(self._route_post)

    def do_DELETE(self) -> None:
        self._guarded(self._route_delete)

    def _send_json(self, status: int, obj: Any) -> None:
        body = json.dumps(redact_secrets(obj), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

    def _security_check(self) -> bool:
        # 1. Browser CSRF / DNS-rebinding defense: reject ANY request carrying an Origin header
        if self.headers.get("Origin") is not None:
            self._send_json(403, {"ok": False, "error": "browser_origin_forbidden"})
            return False

        # 2. Master kill switch
        if not is_mcp_enabled():
            self._send_json(503, {"ok": False, "error": "mcp_disabled"})
            return False

        # 3. Optional constant-time Bearer token auth
        expected = getattr(self.server, "token", "") or get_remote_token()
        if expected:
            if not constant_time_bearer_ok(self.headers.get("Authorization", ""), expected):
                self._send_json(401, {"ok": False, "error": "unauthorized", "hint": "Supply Authorization: Bearer <token>"})
                return False
        return True

    def _read_json_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, "Invalid Content-Length header."
        if length > 4 * 1024 * 1024:
            return None, "Request body exceeds 4 MiB safety cap."
        raw = self.rfile.read(length) if length > 0 else b"{}"
        if not raw.strip():
            return {}, None
        try:
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                return None, "JSON body must be an object."
            return parsed, None
        except Exception as exc:
            return None, f"Invalid JSON: {exc}"

    def _route_get(self) -> None:
        if not self._security_check():
            return
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)
        engine: PhysProofSiteEngine = self.server.engine  # type: ignore[attr-defined]
        base_url: str = self.server.base_url  # type: ignore[attr-defined]

        if path == "/.well-known/agent.json":
            self._send_json(200, build_agent_manifest(base_url))
            return
        if path == "/openapi.json":
            self._send_json(200, build_openapi_spec(base_url))
            return
        if path == "/api/v1/status":
            ok, payload = engine.site_status()
            self._send_json(200 if ok else 500, payload)
            return
        if path == "/api/v1/ledger":
            sec = (qs.get("section") or ["all"])[0]
            ok, payload = engine.site_ledger(sec)
            self._send_json(200 if ok else 400, payload)
            return
        if path == "/api/v1/search":
            q = (qs.get("q") or qs.get("query") or [""])[0]
            scope = (qs.get("scope") or ["all"])[0]
            verdict = (qs.get("verdict") or [None])[0]
            lim_s = (qs.get("limit") or ["20"])[0]
            lim = int(lim_s) if lim_s.isdigit() else 20
            ok, payload = engine.site_search_corpus(q, scope=scope, verdict=verdict, limit=lim)
            self._send_json(200 if ok else 400, payload)
            return
        if path == "/api/v1/lean":
            mod = (qs.get("module") or [""])[0]
            s_s = (qs.get("start_line") or [""])[0]
            e_s = (qs.get("end_line") or [""])[0]
            m_s = (qs.get("max_lines") or ["250"])[0]
            full_s = (qs.get("full") or ["false"])[0].lower() in ("1", "true", "yes")
            ok, payload = engine.site_read_lean_module(
                module=mod,
                start_line=int(s_s) if s_s.isdigit() else None,
                end_line=int(e_s) if e_s.isdigit() else None,
                max_lines=int(m_s) if m_s.isdigit() else 250,
                full=full_s,
            )
            self._send_json(200 if ok else 404, payload)
            return
        if path == "/api/v1/content":
            kind = (qs.get("kind") or ["all"])[0]
            ok, payload = engine.site_list_content(kind)
            self._send_json(200 if ok else 400, payload)
            return
        if path.startswith("/api/v1/content/"):
            parts = path[len("/api/v1/content/") :].split("/", 1)
            if len(parts) == 2:
                ok, payload = engine.site_read_content(parts[0], parts[1])
                self._send_json(200 if ok else 404, payload)
                return
        if path == "/api/v1/validate":
            chk = (qs.get("check_shards") or ["true"])[0].lower() not in ("0", "false", "no")
            ok, payload = engine.site_validate_content(check_shards=chk)
            self._send_json(200 if ok else 500, payload)
            return
        if path == "/api/v1/events":
            self._serve_sse(engine, once=(qs.get("once") or ["0"])[0] == "1")
            return
        if path == "/mcp":
            self._send_json(405, {"ok": False, "error": "method_not_allowed", "hint": "Use POST /mcp for Streamable HTTP JSON-RPC 2.0."})
            return

        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def _serve_sse(self, engine: PhysProofSiteEngine, once: bool = False) -> None:
        sub: Optional[queue.Queue] = None
        if not once:
            sub = engine.broker.subscribe()
            if sub is None:
                self._send_json(503, {"ok": False, "error": "too_many_subscribers", "max": engine.broker.max_subscribers})
                return
        try:
            self._stream_sse(engine, sub)
        finally:
            if sub is not None:
                engine.broker.unsubscribe(sub)

    def _stream_sse(self, engine: PhysProofSiteEngine, sub: Optional[queue.Queue]) -> None:
        once = sub is None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close" if once else "keep-alive")
        self.end_headers()

        _, status_payload = engine.site_status()
        first = f"event: status\ndata: {json.dumps(redact_secrets(status_payload), ensure_ascii=False)}\n\n"
        try:
            self.wfile.write(first.encode("utf-8"))
            self.wfile.flush()
        except Exception:
            return
        if sub is None:
            return

        self.close_connection = True
        try:
            while True:
                try:
                    item = sub.get(timeout=15.0)
                    chunk = f"event: {item['event']}\ndata: {json.dumps(redact_secrets(item), ensure_ascii=False)}\n\n"
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except Exception:
            pass

    def _route_post(self) -> None:
        if not self._security_check():
            return
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        engine: PhysProofSiteEngine = self.server.engine  # type: ignore[attr-defined]

        body, err = self._read_json_body()
        if err is not None or body is None:
            self._send_json(400, {"ok": False, "error": "invalid_json", "message": err})
            return

        if path == "/mcp":
            status, resp = dispatch_rpc(engine, body)
            if resp is None:
                self._send_empty(status)
            else:
                self._send_json(status, resp)
            return

        if path == "/api/v1/papers":
            ok, payload = engine.site_write_paper(body)
            self._send_json(200 if ok else 400, payload)
            return

        if path == "/api/v1/journal":
            ok, payload = engine.site_write_journal_chapter(body)
            self._send_json(200 if ok else 400, payload)
            return

        if path == "/api/v1/build":
            ok, payload = engine.call_tool("site_build", body)
            status = 200 if ok else (400 if payload.get("error") in ("confirmation_required", "invalid_target", "invalid_arguments") else 500)
            self._send_json(status, payload)
            return

        if path.startswith("/api/v1/tool/"):
            tname = path[len("/api/v1/tool/") :].strip()
            ok, payload = engine.call_tool(tname, body)
            self._send_json(200 if ok else 400, payload)
            return

        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def _route_delete(self) -> None:
        if not self._security_check():
            return
        if self.path.rstrip("/") == "/mcp":
            self._send_empty(200)
            return
        self._send_json(405, {"ok": False, "error": "method_not_allowed"})


# ---------------------------------------------------------------------------
# Stdio Transport & Optional Remote Proxy
# ---------------------------------------------------------------------------

def proxy_to_http_mcp(raw_line: str) -> Optional[Tuple[int, str]]:
    base_url = os.environ.get("PHYSPROOF_SITE_MCP_URL", "").strip().rstrip("/")
    if not base_url:
        return None
    token = get_remote_token()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{base_url}/mcp",
        data=raw_line.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code in (400, 401, 403, 503):
            return exc.code, body
        return None
    except Exception:
        return None


def serve_stdio(engine: PhysProofSiteEngine) -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue

        proxied = proxy_to_http_mcp(line)
        if proxied is not None:
            status, body = proxied
            if status == 202 or not body.strip():
                continue
            sys.stdout.write(body.strip() + "\n")
            sys.stdout.flush()
            continue

        try:
            req = json.loads(line)
        except Exception as exc:
            sys.stdout.write(
                json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}) + "\n"
            )
            sys.stdout.flush()
            continue

        _, resp = dispatch_rpc(engine, req)
        if resp is not None:
            try:
                out = json.dumps(resp, ensure_ascii=False)
            except Exception as exc:
                out = json.dumps({
                    "jsonrpc": "2.0",
                    "id": req.get("id") if isinstance(req, dict) else None,
                    "error": {"code": -32603, "message": f"Internal error: {type(exc).__name__}"},
                })
            sys.stdout.write(out + "\n")
            sys.stdout.flush()
    return 0


# ---------------------------------------------------------------------------
# Client Configuration Snippets (--print-config)
# ---------------------------------------------------------------------------

def print_client_config(client: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    script_path = str(pathlib.Path(__file__).resolve())
    http_url = f"http://{host}:{port}/mcp"
    c = client.lower()
    if c == "vscode":
        out = {
            "servers": {
                "physproof-site": {
                    "type": "http",
                    "url": http_url,
                }
            }
        }
    elif c in ("claude", "stdio"):
        out = {
            "mcpServers": {
                "physproof-site": {
                    "command": "python3",
                    "args": [script_path],
                }
            }
        }
    else:
        # http / cursor / antigravity / codex
        out = {
            "mcpServers": {
                "physproof-site": {
                    "url": http_url,
                }
            }
        }
    print(json.dumps(out, indent=2))


# ---------------------------------------------------------------------------
# Isolated Self-Test Suite (--self-test, Zero Mutation to Real Repo/Config)
# ---------------------------------------------------------------------------

def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def run_self_test(repo_root: pathlib.Path) -> int:
    print(f"Running isolated self-test for {SERVER_NAME} v{SERVER_VERSION}...")
    passed = 0

    def check(label: str, fn: Any) -> None:
        nonlocal passed
        fn()
        passed += 1
        print(f"  [PASS] {label}")

    with tempfile.TemporaryDirectory(prefix="physproof-site-mcp-test-") as tmp:
        tmp_root = pathlib.Path(tmp)
        # Copy ONLY writable MDX content + package.json into sandbox; share read-only public/data shards
        shutil.copytree(repo_root / "src" / "content", tmp_root / "src" / "content")
        shutil.copy2(repo_root / "package.json", tmp_root / "package.json")
        engine = PhysProofSiteEngine(repo_root=tmp_root, data_root=repo_root / "public" / "data")

        # 1. MCP Handshake & protocol negotiation
        def t_init() -> None:
            for ver in ("2024-11-05", "2025-11-25", "2026-01-26"):
                st, r = handle_rpc(engine, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": ver}})
                _assert(st == 200 and r is not None and r["result"]["protocolVersion"] == ver, f"init failed for {ver}")
            st_n, r_n = handle_rpc(engine, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            _assert(st_n == 202 and r_n is None, "notifications/initialized must return 202/None")
            st_p, r_p = handle_rpc(engine, {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}})
            _assert(st_p == 200 and r_p is not None and r_p["result"] == {}, "ping failed")

        check("MCP initialize (2024-11-05..2026-01-26), notifications/initialized & ping", t_init)

        # 1b. Malformed params/arguments yield JSON-RPC errors instead of killing the server
        def t_malformed() -> None:
            def rpc(method: str, params: Any) -> Dict[str, Any]:
                st, r = dispatch_rpc(engine, {"jsonrpc": "2.0", "id": 9, "method": method, "params": params})
                _assert(st == 200 and r is not None and r.get("id") == 9, f"{method} with {params!r} gave no response")
                return r  # type: ignore[return-value]

            for bad in (["site_status"], "site_status", 7):
                _assert(rpc("tools/call", bad)["error"]["code"] == -32602, f"non-object params {bad!r} not rejected")
            for bad_args in (["x"], "limit=3", 3):
                r = rpc("tools/call", {"name": "site_search_corpus", "arguments": bad_args})
                _assert(r["error"]["code"] == -32602, f"non-object arguments {bad_args!r} not rejected")
                r = rpc("prompts/get", {"name": "audit_paper", "arguments": bad_args})
                _assert(r["error"]["code"] == -32602, f"non-object prompt arguments {bad_args!r} not rejected")
            # null / "" mean "use the default"
            null_calls = [
                ("site_search_corpus", {"query": "StonesTheorem", "scope": "modules", "limit": None}),
                ("site_search_corpus", {"query": "StonesTheorem", "scope": "modules", "limit": ""}),
                ("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "start_line": None, "end_line": None, "max_lines": None}),
                ("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "start_line": "2", "end_line": 4.0}),
            ]
            for tname, targs in null_calls:
                r = rpc("tools/call", {"name": tname, "arguments": targs})
                _assert(r["result"]["isError"] is False, f"{tname} rejected default-valued integers {targs!r}")
            r = rpc("tools/call", {"name": "site_read_lean_module", "arguments": {"module": "PhysProof.Targets.YangMillsMassGap", "start_line": "2", "end_line": 4.0}})
            sc = r["result"]["structuredContent"]
            _assert(sc["start_line"] == 2 and sc["end_line"] == 4, "numeric strings/integral floats not coerced")
            # non-numeric values are validation errors, not crashes
            bad_calls = [
                ("site_search_corpus", {"query": "x", "limit": "abc"}),
                ("site_search_corpus", {"query": "x", "limit": [1]}),
                ("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "start_line": "one"}),
                ("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "max_lines": {"n": 1}}),
                ("site_build", {"target": "build", "timeout_seconds": "soon", "confirm": True}),
                ("site_build", {"target": "build", "timeout_seconds": True}),
            ]
            for tname, targs in bad_calls:
                r = rpc("tools/call", {"name": tname, "arguments": targs})
                sc = r["result"]["structuredContent"]
                _assert(r["result"]["isError"] is True and sc["error"] == "invalid_arguments", f"{tname} accepted {targs!r}")

            # An unexpected exception inside a tool becomes -32603 and the stdio loop keeps serving
            orig_call_tool = engine.call_tool

            def _boom(name: str, args: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
                raise RuntimeError("selftest-injected failure")

            engine.call_tool = _boom  # type: ignore[assignment]
            try:
                r = rpc("tools/call", {"name": "site_status", "arguments": {}})
                _assert(r["error"]["code"] == -32603, "internal exception not mapped to -32603")
            finally:
                engine.call_tool = orig_call_tool  # type: ignore[assignment]

            lines = [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["x"]}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "site_search_corpus", "arguments": {"query": "x", "limit": None}}}),
                json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "site_search_corpus", "arguments": {"query": "x", "limit": "abc"}}}),
                "{not json",
                json.dumps({"jsonrpc": "2.0", "id": 4, "method": "ping"}),
            ]
            prev_in, prev_out, prev_url = sys.stdin, sys.stdout, os.environ.pop("PHYSPROOF_SITE_MCP_URL", None)
            sys.stdin, sys.stdout = io.StringIO("\n".join(lines) + "\n"), io.StringIO()
            try:
                serve_stdio(engine)
                out_lines = [json.loads(x) for x in sys.stdout.getvalue().splitlines() if x.strip()]
            finally:
                sys.stdin, sys.stdout = prev_in, prev_out
                if prev_url is not None:
                    os.environ["PHYSPROOF_SITE_MCP_URL"] = prev_url
            _assert(len(out_lines) == 5, f"stdio loop stopped early: {len(out_lines)} responses")
            _assert(out_lines[0]["error"]["code"] == -32602 and out_lines[3]["error"]["code"] == -32700, "stdio error codes wrong")
            _assert(out_lines[4]["id"] == 4 and out_lines[4]["result"] == {}, "stdio loop did not survive malformed input")

        check("Malformed params/arguments (null, string, list) return JSON-RPC errors; stdio loop survives", t_malformed)

        # 2. Tools, Resources, Prompts discovery
        def t_catalogs() -> None:
            _, tl = handle_rpc(engine, {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}})
            tools = tl["result"]["tools"]  # type: ignore[index]
            _assert(len(tools) == 10, f"expected 10 tools, got {len(tools)}")
            for t in tools:
                _assert("annotations" in t and "readOnlyHint" in t["annotations"], f"missing annotations on {t['name']}")
                if t["name"] in ("site_write_paper", "site_write_journal_chapter", "site_build"):
                    ann = t["annotations"]
                    _assert(
                        not ann["readOnlyHint"] and ann["destructiveHint"] and not ann["idempotentHint"],
                        f"{t['name']} must be annotated destructive and non-idempotent",
                    )
            _, rl = handle_rpc(engine, {"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}})
            _assert(len(rl["result"]["resources"]) == 4, "expected 4 resources")  # type: ignore[index]
            for res in rl["result"]["resources"]:  # type: ignore[index]
                _, rr = handle_rpc(engine, {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": res["uri"]}})
                txt = rr["result"]["contents"][0]["text"]  # type: ignore[index]
                json.loads(txt)
            _, pl = handle_rpc(engine, {"jsonrpc": "2.0", "id": 6, "method": "prompts/list", "params": {}})
            _assert(len(pl["result"]["prompts"]) == 3, "expected 3 prompts")  # type: ignore[index]
            for pr in pl["result"]["prompts"]:  # type: ignore[index]
                _, pg = handle_rpc(engine, {"jsonrpc": "2.0", "id": 7, "method": "prompts/get", "params": {"name": pr["name"], "arguments": {"topic": "Yang-Mills", "query": "Stone"}}})
                _assert(len(pg["result"]["messages"]) >= 1, f"prompt {pr['name']} empty")  # type: ignore[index]

        check("MCP tools/list (10), resources/read (4), prompts/get (3)", t_catalogs)

        # 3. Core Read Tools
        def t_reads() -> None:
            ok, st = engine.site_status()
            _assert(ok and st["counts"]["flagship_papers"] >= 8 and st["counts"]["lean_modules"] > 1000, "site_status mismatch")
            ok, ld = engine.site_ledger("epistemic")
            _assert(ok and ld["epistemic"]["done_total"] == 650, "site_ledger mismatch")
            ok, sr = engine.site_search_corpus("StonesTheorem", scope="modules", limit=5)
            _assert(ok and sr["total_matches"] >= 1, "site_search_corpus module miss")
            ok, lm = engine.site_read_lean_module("PhysProof.Targets.YangMillsMassGap", start_line=1, end_line=40)
            _assert(ok and lm["total_lines"] > 100 and "YangMills" in lm["file"], "site_read_lean_module failed")
            ok, lc = engine.site_list_content("all")
            _assert(ok and len(lc["papers"]) >= 8 and len(lc["journal"]) >= 10, "site_list_content mismatch")
            ok, rc = engine.site_read_content("papers", "yang-mills-frontier")
            _assert(ok and rc["frontmatter"]["number"] == "02" and len(rc["body"]) > 200, "site_read_content failed")

        check("Read tools: status, ledger, search_corpus, read_lean_module, list_content, read_content", t_reads)

        # 4. Content Validator on real corpus
        def t_validate() -> None:
            ok, val = engine.site_validate_content(check_shards=True)
            _assert(ok and val["valid"] and val["error_count"] == 0, f"site_validate_content errors: {val.get('errors')}")

        check("site_validate_content (18 MDX files + 32 Lean chunks + /api/* JSON shards)", t_validate)

        # 5. Isolated Write Tools (dry_run, create, read-back, update, path-traversal guard, schema rejection)
        def t_writes() -> None:
            paper_args = {
                "slug": "selftest-monograph-note",
                "order": 99,
                "number": "99",
                "title": "Self-Test Monograph Note",
                "subtitle": "Isolated Sandbox Verification",
                "abstract": "Verifies schema validation, KaTeX balance, and round-trip MDX serialization.",
                "sessions": "1062",
                "legacySlug": "yang-mills",
                "epistemicVerdict": "pure",
                "verdictLabel": "0 axioms · sandbox test",
                "anchorModules": [
                    {
                        "module": "PhysProof.Analysis.UnboundedOperator.StonesTheorem",
                        "file": "PhysProof/Analysis/UnboundedOperator/StonesTheorem.lean",
                        "line": 10,
                        "note": "Verified pure anchor",
                    }
                ],
                "debtSummary": {"anchors": 1, "closure": 1, "axioms": 0, "sorrys": 0},
                "tags": ["Self-Test", "MCP"],
                "body": "## Section 1\n\nInline math $\\Delta > 0$ and display:\n\n$$E = mc^2$$\n",
                "dry_run": True,
            }
            ok, prev = engine.site_write_paper(paper_args)
            _assert(ok and prev["dry_run"] and not (tmp_root / "src/content/papers/selftest-monograph-note.mdx").exists(), "paper dry_run wrote to disk!")
            paper_args["dry_run"] = False
            ok, created = engine.site_write_paper(paper_args)
            _assert(ok and created["action"] == "created", "paper create failed")
            ok, rd = engine.site_read_content("papers", "selftest-monograph-note")
            _assert(ok and rd["frontmatter"]["title"] == "Self-Test Monograph Note", "paper round-trip read failed")

            # Journal chapter dry_run + create
            j_args = {
                "slug": "99-selftest-era",
                "order": 99,
                "numeral": "XCIX",
                "title": "Self-Test Era",
                "sessions": "1062–1062",
                "sessionStart": 1062,
                "sessionEnd": 1062,
                "epigraph": "Verify reality before declaring done.",
                "summary": "Sandbox journal write verification.",
                "keyMilestone": "Session 1062 · Sandbox Check",
                "anchorFile": "PhysProof/Targets/YangMillsMassGap.lean",
                "body": "## Notes\n\nAll tests pass with $\\epsilon = 0$.\n",
                "dry_run": False,
            }
            ok, j_cr = engine.site_write_journal_chapter(j_args)
            _assert(ok and j_cr["action"] == "created", "journal create failed")

            # Path traversal & invalid schema rejection
            ok_bad1, err1 = engine.site_write_paper({**paper_args, "slug": "../escape"})
            _assert(not ok_bad1 and err1["error"] == "invalid_slug", "path traversal not blocked!")
            ok_bad2, err2 = engine.site_write_paper({**paper_args, "slug": "bad-verdict", "epistemicVerdict": "invalid_kind"})
            _assert(not ok_bad2 and err2["error"] == "validation_failed", "invalid verdict not rejected!")
            ok_bad3, err3 = engine.site_write_paper({**paper_args, "slug": "bad-math", "body": "Broken $x + y math"})
            _assert(not ok_bad3 and err3["error"] == "validation_failed", "unbalanced KaTeX not rejected!")

            # Existing slugs are only replaced with an explicit overwrite=true
            ok_dup, err_dup = engine.site_write_paper(paper_args)
            _assert(not ok_dup and err_dup["error"] == "already_exists", "existing paper overwritten without overwrite=true!")
            ok_upd, upd = engine.site_write_paper({**paper_args, "overwrite": True})
            _assert(ok_upd and upd["action"] == "updated", "overwrite=true update failed")
            ok_jdup, err_jdup = engine.site_write_journal_chapter(j_args)
            _assert(not ok_jdup and err_jdup["error"] == "already_exists", "existing chapter overwritten without overwrite=true!")

            # Flags are parsed strictly ("false" means false) and files are written atomically with LF endings
            ok_sf, err_sf = engine.site_write_paper({**paper_args, "overwrite": "false"})
            _assert(not ok_sf and err_sf["error"] == "already_exists", "overwrite='false' overwrote an existing paper!")
            ok_bf, err_bf = engine.site_write_paper({**paper_args, "slug": "bad-flag", "dry_run": "yes"})
            _assert(not ok_bf and err_bf["error"] == "invalid_arguments", "non-boolean dry_run accepted")
            _assert(not (tmp_root / "src/content/papers/bad-flag.mdx").exists(), "invalid flag still wrote a file")
            ok_sd, _ = engine.site_write_paper({**paper_args, "slug": "string-dry-run", "dry_run": "true"})
            _assert(ok_sd and not (tmp_root / "src/content/papers/string-dry-run.mdx").exists(), "dry_run='true' wrote to disk!")
            ok_su, su = engine.site_write_paper({**paper_args, "overwrite": "true"})
            _assert(ok_su and su["action"] == "updated", "overwrite='true' update failed")
            written = (tmp_root / "src/content/papers/selftest-monograph-note.mdx").read_bytes()
            _assert(b"\r\n" not in written and written.endswith(b"\n"), "MDX not written with LF line endings")
            leftovers = [p.name for p in (tmp_root / "src/content").rglob("*.tmp")]
            _assert(not leftovers, f"atomic write left temp files: {leftovers}")
            ok_cs, err_cs = engine.call_tool("site_validate_content", {"check_shards": "nope"})
            _assert(not ok_cs and err_cs["error"] == "invalid_arguments", "non-boolean check_shards accepted")
            ok_fl, fl = engine.call_tool("site_read_lean_module", {"module": "PhysProof.Targets.YangMillsMassGap", "full": "false", "max_lines": 5})
            _assert(ok_fl and fl["end_line"] - fl["start_line"] + 1 <= 5, "full='false' was treated as true")

            # MDX bodies are code: ESM, expressions, unknown tags/attributes and script URLs are rejected
            unsafe_bodies = {
                "esm export": "export const x = 1\n\nText.",
                "esm import": "import Evil from '../../evil.js'\n\nText.",
                "script tag": "Text <script>alert(1)</script>",
                "event attribute": '<div class="sidenote-box" onclick="alert(1)">x</div>',
                "img onerror": "<img src=x onerror=alert(1)>",
                "iframe": '<iframe src="https://evil.example"></iframe>',
                "jsx component": "<Evil />",
                "expression": "Total {process.env.HOME} here.",
                "javascript link": "[x](javascript:alert(1))",
                "entity-encoded javascript link": "[x](javascript&#58;alert(1))",
                "angle javascript link": "[x](<java\tscript:alert(1)>)",
                "data link definition": "[x]: data:text/html,hi\n\n[x]",
                "math hiding a paragraph break": "$ open\n\n{evil}\n\n$",
                "math inside link title": '[a](/papers "$") {evil} $',
                "math inside link destination": "[a](/x$){evil}$)",
                "math inside code spans": "`$`{evil}`$`",
                "escaped backslash before dollar": "\\\\$a$ {evil} $b$",
                "math across table cells": "| $ {evil} | x $ |\n|---|---|",
            }
            for label, ub in unsafe_bodies.items():
                ok_u, err_u = engine.site_write_paper({**paper_args, "slug": "unsafe-body", "dry_run": True, "body": ub})
                _assert(not ok_u and err_u["error"] == "validation_failed", f"unsafe MDX body accepted ({label})")
                ok_uj, err_uj = engine.site_write_journal_chapter({**j_args, "slug": "99-unsafe-body", "dry_run": True, "body": ub})
                _assert(not ok_uj and err_uj["error"] == "validation_failed", f"unsafe journal MDX body accepted ({label})")
            ok_safe, safe_res = engine.site_write_paper({
                **paper_args, "slug": "safe-body", "dry_run": True,
                "body": '<div class="sidenote-box">\n**Note:** $x^{2}$ and ($\\mathbf{P}$) with $$\\frac{a}{b}$$.\n</div>\n\n'
                "$$\n\\left|\\frac{dP}{dt}\\right|\n$$\n\n[Explorer](/explore?module=A.lean&line=3), [GitHub](https://github.com/x), \\$5, &#123;x&#125;.\n",
            })
            _assert(ok_safe, f"safe Markdown/KaTeX body rejected: {safe_res.get('errors')}")

            # Honest-debt consistency: verdict, label, counts, anchors and archive manifest must agree
            def _debt_rejected(label: str, needle: str, **overrides: Any) -> None:
                ok_d, err_d = engine.site_write_paper({**paper_args, "slug": "bad-debt", "dry_run": True, **overrides})
                _assert(
                    not ok_d and err_d["error"] == "validation_failed" and any(needle in e for e in err_d["errors"]),
                    f"debt rule not enforced ({label}): {err_d.get('errors')}",
                )

            _debt_rejected("pure with sorrys", "'pure' requires", debtSummary={"anchors": 1, "closure": 1, "axioms": 0, "sorrys": 6})
            _debt_rejected(
                "axiom_backed with 0 axioms", "'axiom_backed' requires",
                epistemicVerdict="axiom_backed", debtSummary={"anchors": 1, "closure": 1, "axioms": 0, "sorrys": 0},
            )
            _debt_rejected(
                "axiom_backed with sorrys", "worst debt wins",
                epistemicVerdict="axiom_backed", verdictLabel="2 axioms", debtSummary={"anchors": 1, "closure": 1, "axioms": 2, "sorrys": 1},
            )
            _debt_rejected(
                "permanent with 0 sorrys", "'permanent' requires",
                epistemicVerdict="permanent", debtSummary={"anchors": 1, "closure": 1, "axioms": 0, "sorrys": 0},
            )
            _debt_rejected(
                "label contradicts counts", "verdictLabel says 0 sorrys",
                epistemicVerdict="permanent", verdictLabel="0 axioms · 0 sorrys", debtSummary={"anchors": 1, "closure": 1, "axioms": 0, "sorrys": 3},
            )
            _debt_rejected(
                "anchor worse than paper", "worse than the paper's epistemicVerdict",
                anchorModules=[{"module": "PhysProof.Targets.GridAreaLaw", "file": "PhysProof/Targets/GridAreaLaw.lean", "note": "Open target"}],
            )
            _debt_rejected(
                "figures differ from archive manifest", "manifest in papers-archive.json says",
                legacySlug="cluster-area-law", debtSummary={"anchors": 1, "closure": 1, "axioms": 0, "sorrys": 0},
            )
            _debt_rejected(
                "anchor count without manifest", "must equal the number of listed anchorModules",
                debtSummary={"anchors": 23, "closure": 89, "axioms": 0, "sorrys": 0},
            )
            ok_good, _ = engine.site_write_paper({
                **paper_args, "slug": "good-debt", "dry_run": True, "epistemicVerdict": "open_sorry",
                "verdictLabel": "2 axioms · 1 open sorry", "debtSummary": {"anchors": 1, "closure": 4, "axioms": 2, "sorrys": 1},
                "anchorModules": [{"module": "PhysProof.Targets.GridAreaLaw", "file": "PhysProof/Targets/GridAreaLaw.lean", "note": "Open target"}],
            })
            _assert(ok_good, "consistent open_sorry paper was rejected")

            # site_validate_content reports the same contradictions for files already on disk
            pi_path = tmp_root / "src" / "content" / "papers" / "proof-indigestion.mdx"
            pi_orig = pi_path.read_bytes()
            pi_path.write_bytes(pi_orig.replace(b'epistemicVerdict: "permanent"', b'epistemicVerdict: "pure"'))
            _, val_bad = engine.site_validate_content(check_shards=False)
            _assert(
                not val_bad["valid"] and any("'pure' requires" in e["message"] for e in val_bad["errors"]),
                "site_validate_content accepted a 'pure' paper with sorrys",
            )
            pi_path.write_bytes(pi_orig)

            # ... and flags MDX code smuggled into files on disk
            pi_path.write_bytes(pi_orig + b"\nexport const x = 1\n\n<script>alert(1)</script>\n")
            _, val_unsafe = engine.site_validate_content(check_shards=False)
            _assert(
                not val_unsafe["valid"] and sum(e["kind"] == "unsafe_mdx" for e in val_unsafe["errors"]) >= 2,
                "site_validate_content accepted MDX with export/script",
            )
            pi_path.write_bytes(pi_orig)

            # A quoted, commented or null 'order' is reported by the validator instead of crashing every listing tool
            j1_path = tmp_root / "src" / "content" / "journal" / "01-genesis.mdx"
            j1_orig = j1_path.read_bytes()
            for bad_order in (b'order: "3"', b"order: 3 # moved", b"order: null"):
                pi_path.write_bytes(re.sub(rb"(?m)^order: 3(?=\r?$)", bad_order, pi_orig, count=1))
                j1_path.write_bytes(re.sub(rb"(?m)^order: 1(?=\r?$)", bad_order, j1_orig, count=1))
                _assert(bad_order in pi_path.read_bytes() and bad_order in j1_path.read_bytes(), "order fixture not applied")
                ok_lc, lc_bad = engine.site_list_content("all")
                _assert(ok_lc and len(lc_bad["papers"]) >= 8, f"site_list_content failed with {bad_order!r}")
                ok_sc, _ = engine.site_search_corpus("Yang", scope="all", limit=5)
                _assert(ok_sc, f"site_search_corpus failed with {bad_order!r}")
                ok_st, _ = engine.site_status()
                _assert(ok_st, f"site_status failed with {bad_order!r}")
                _, val_ord = engine.site_validate_content(check_shards=False)
                msgs = [e["message"] for e in val_ord["errors"] if e["kind"] == "schema"]
                _assert(
                    not val_ord["valid"] and any("paper.order" in m for m in msgs) and any("order" in m and "journal" in m.lower() for m in msgs),
                    f"non-integer order {bad_order!r} not reported: {msgs}",
                )
            pi_path.write_bytes(pi_orig)
            j1_path.write_bytes(j1_orig)

            # site_build never runs without an explicit confirm=true, and its subprocesses get a minimal env
            ok_b, b_res = engine.call_tool("site_build", {"target": "build"})
            _assert(not ok_b and b_res["error"] == "confirmation_required", "site_build ran without confirm=true")
            ok_b2, b_res2 = engine.call_tool("site_build", {"target": "build", "confirm": "true"})
            _assert(not ok_b2 and b_res2["error"] == "confirmation_required", "site_build accepted a non-boolean confirm")
            prev_allow = os.environ.pop("PHYSPROOF_SITE_ALLOW_PIPELINES", None)
            try:
                for ptgt in PIPELINE_TARGETS:
                    ok_p, p_res = engine.call_tool("site_build", {"target": ptgt, "confirm": True})
                    _assert(not ok_p and p_res["error"] == "pipelines_disabled", f"site_build target={ptgt} ran without PHYSPROOF_SITE_ALLOW_PIPELINES=1")
            finally:
                if prev_allow is not None:
                    os.environ["PHYSPROOF_SITE_ALLOW_PIPELINES"] = prev_allow

            # Vendored bundles are pinned by public/vendor/PROVENANCE.json
            vend_root = tmp_root / "provenance-check" / "public"
            (vend_root / "vendor").mkdir(parents=True)
            (vend_root / "vendor" / "atlas.js").write_bytes(b"console.log(1);\r\n")
            (vend_root / "vendor" / "PROVENANCE.json").write_text(
                json.dumps({"outputs": {"vendor/atlas.js": hashlib.sha256(b"console.log(1);\n").hexdigest()}}), encoding="utf-8"
            )
            vend_engine = PhysProofSiteEngine(repo_root=tmp_root, data_root=vend_root / "data")
            v_errs: List[Dict[str, Any]] = []
            vend_engine._check_vendor_provenance(v_errs, [])
            _assert(not v_errs, f"CRLF checkout of a pinned bundle failed provenance: {v_errs}")
            (vend_root / "vendor" / "atlas.js").write_bytes(b"console.log('tampered');\n")
            vend_engine._check_vendor_provenance(v_errs, [])
            _assert(any(e["kind"] == "vendor_provenance" for e in v_errs), "tampered vendor bundle passed provenance check")
            prev_tok = os.environ.get("PHYSPROOF_SITE_MCP_TOKEN")
            os.environ["PHYSPROOF_SITE_MCP_TOKEN"] = "selftest-placeholder"
            try:
                benv = build_subprocess_env(tmp_root)
                _assert("PHYSPROOF_SITE_MCP_TOKEN" not in benv and benv["PHYSPROOF_SITE_DIR"] == str(tmp_root), "build env leaks server secrets")
            finally:
                if prev_tok is None:
                    os.environ.pop("PHYSPROOF_SITE_MCP_TOKEN", None)
                else:
                    os.environ["PHYSPROOF_SITE_MCP_TOKEN"] = prev_tok

            # Re-validate sandbox with new valid paper & chapter
            ok_v, val2 = engine.site_validate_content(check_shards=False)
            _assert(ok_v and val2["valid"], f"sandbox re-validation failed: {val2.get('errors')}")

        check("Write tools (paper & journal dry_run/create/round-trip) + path-traversal, schema & honest-debt guards", t_writes)

        # 6. Live Ephemeral Streamable HTTP MCP + REST + OpenAPI + Agent Manifest + SSE + Security Guardrails
        def t_http_and_security() -> None:
            prev_quiet = os.environ.get("PHYSPROOF_SITE_MCP_QUIET")
            os.environ["PHYSPROOF_SITE_MCP_QUIET"] = "1"
            test_token = "selftest-secret-token-value"
            srv = ThreadingMCPHTTPServer(("127.0.0.1", 0), engine=engine, token=test_token, base_url="")
            port = srv.server_address[1]
            srv.base_url = f"http://127.0.0.1:{port}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = f"http://127.0.0.1:{port}"

                # 6a. Unauthorized request rejected (401)
                try:
                    urllib.request.urlopen(f"{base}/api/v1/status", timeout=5)
                    raise AssertionError("Expected 401 without Bearer token")
                except urllib.error.HTTPError as e:
                    _assert(e.code == 401, f"expected 401, got {e.code}")

                # 6b. Browser Origin header blocked (403) even with valid token
                req_origin = urllib.request.Request(
                    f"{base}/api/v1/status",
                    headers={"Authorization": f"Bearer {test_token}", "Origin": "https://evil.example"},
                )
                try:
                    urllib.request.urlopen(req_origin, timeout=5)
                    raise AssertionError("Expected 403 for Origin header")
                except urllib.error.HTTPError as e:
                    _assert(e.code == 403, f"expected 403, got {e.code}")

                auth_h = {"Authorization": f"Bearer {test_token}"}

                # 6c. Discovery & REST endpoints + Cache-Control: no-store
                for ep in ("/.well-known/agent.json", "/openapi.json", "/api/v1/status", "/api/v1/ledger", "/api/v1/validate?check_shards=false"):
                    req = urllib.request.Request(f"{base}{ep}", headers=auth_h)
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        _assert(resp.status == 200, f"{ep} status {resp.status}")
                        _assert(resp.headers.get("Cache-Control") == "no-store", f"{ep} missing Cache-Control: no-store")
                        json.loads(resp.read().decode("utf-8"))

                # 6d. Streamable HTTP POST /mcp
                rpc_req = urllib.request.Request(
                    f"{base}/mcp",
                    data=json.dumps({"jsonrpc": "2.0", "id": 42, "method": "tools/call", "params": {"name": "site_status", "arguments": {}}}).encode("utf-8"),
                    headers={**auth_h, "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rpc_req, timeout=5) as resp:
                    _assert(resp.status == 200, "POST /mcp failed")
                    parsed = json.loads(resp.read().decode("utf-8"))
                    _assert(parsed["id"] == 42 and parsed["result"]["structuredContent"]["ok"] is True, "POST /mcp payload invalid")

                # 6e. Live SSE /api/v1/events?once=1
                sse_req = urllib.request.Request(f"{base}/api/v1/events?once=1", headers=auth_h)
                with urllib.request.urlopen(sse_req, timeout=5) as resp:
                    _assert("text/event-stream" in (resp.headers.get("Content-Type") or ""), "SSE content-type wrong")
                    sse_body = resp.read().decode("utf-8")
                    _assert("event: status" in sse_body and "data: " in sse_body, "SSE body missing status event")

                # 6e'. SSE subscribers are capped, handler sockets time out, route exceptions become JSON 500s
                _assert(MCPHTTPRequestHandler.timeout and MCPHTTPRequestHandler.timeout <= 60, "HTTP handler has no socket timeout")
                capped = EventBroker(max_subscribers=2)
                _assert(capped.subscribe() is not None and capped.subscribe() is not None and capped.subscribe() is None, "EventBroker cap not enforced")
                prev_cap = engine.broker.max_subscribers
                engine.broker.max_subscribers = 0
                try:
                    urllib.request.urlopen(urllib.request.Request(f"{base}/api/v1/events", headers=auth_h), timeout=5)
                    raise AssertionError("Expected 503 when SSE subscriber cap is reached")
                except urllib.error.HTTPError as e:
                    _assert(e.code == 503, f"expected 503 at SSE cap, got {e.code}")
                finally:
                    engine.broker.max_subscribers = prev_cap
                orig_status = engine.site_status

                def _status_boom() -> Tuple[bool, Dict[str, Any]]:
                    raise RuntimeError("selftest-injected failure")

                engine.site_status = _status_boom  # type: ignore[assignment]
                try:
                    urllib.request.urlopen(urllib.request.Request(f"{base}/api/v1/status", headers=auth_h), timeout=5)
                    raise AssertionError("Expected 500 for a failing route")
                except urllib.error.HTTPError as e:
                    _assert(e.code == 500 and json.loads(e.read().decode("utf-8"))["error"] == "internal_error", f"expected JSON 500, got {e.code}")
                finally:
                    engine.site_status = orig_status  # type: ignore[assignment]

                # 6f. Master kill switch -> 503
                os.environ["PHYSPROOF_SITE_MCP_ENABLED"] = "false"
                try:
                    urllib.request.urlopen(urllib.request.Request(f"{base}/api/v1/status", headers=auth_h), timeout=5)
                    raise AssertionError("Expected 503 when PHYSPROOF_SITE_MCP_ENABLED=false")
                except urllib.error.HTTPError as e:
                    _assert(e.code == 503, f"expected 503 when disabled, got {e.code}")
                finally:
                    os.environ.pop("PHYSPROOF_SITE_MCP_ENABLED", None)
            finally:
                srv.shutdown()
                srv.server_close()
                if prev_quiet is None:
                    os.environ.pop("PHYSPROOF_SITE_MCP_QUIET", None)
                else:
                    os.environ["PHYSPROOF_SITE_MCP_QUIET"] = prev_quiet

        check("Live HTTP /mcp, /openapi.json, /.well-known/agent.json, /api/v1/*, SSE & security guardrails", t_http_and_security)

    print(f"ALL {passed}/{passed} SELF-TESTS PASSED (real repository untouched).")
    return 0


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    for stream in (sys.stdout, sys.stdin, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(
        description="PhysProof Monograph AI-Native Read/Write MCP, REST API v1, OpenAPI 3.1 & SSE Server"
    )
    parser.add_argument("--http", action="store_true", help="Run Streamable HTTP MCP + REST API v1 + SSE server")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"HTTP bind host (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HTTP bind port (default: {DEFAULT_PORT})")
    parser.add_argument("--token", default="", help="Optional Bearer token (or set PHYSPROOF_SITE_MCP_TOKEN)")
    parser.add_argument("--repo-root", default="", help="Optional physproof-site repository path override")
    parser.add_argument(
        "--print-config",
        choices=["http", "stdio", "claude", "cursor", "antigravity", "codex", "vscode"],
        help="Print copy-pasteable MCP client configuration JSON",
    )
    parser.add_argument("--self-test", action="store_true", help="Run isolated self-test suite (zero mutation)")
    args = parser.parse_args()

    if args.print_config:
        print_client_config(args.print_config, host=args.host, port=args.port)
        return

    repo_root = detect_repo_root(args.repo_root or None)

    if args.self_test:
        sys.exit(run_self_test(repo_root))

    engine = PhysProofSiteEngine(repo_root=repo_root)

    if args.http:
        token = get_remote_token(args.token)
        if not is_loopback_host(args.host) and not token:
            sys.stderr.write(
                f"ERROR: Refusing to bind non-loopback host {args.host!r} without authentication.\n"
                "Set PHYSPROOF_SITE_MCP_TOKEN or pass --token <strong-secret> for remote bindings.\n"
            )
            sys.exit(2)
        base_url = f"http://{args.host}:{args.port}"
        srv = ThreadingMCPHTTPServer((args.host, args.port), engine=engine, token=token, base_url=base_url)
        sys.stderr.write(
            f"[{SERVER_NAME} v{SERVER_VERSION}] Listening on {base_url}\n"
            f"  MCP Streamable HTTP : {base_url}/mcp\n"
            f"  Agent Manifest      : {base_url}/.well-known/agent.json\n"
            f"  OpenAPI 3.1         : {base_url}/openapi.json\n"
            f"  REST API v1         : {base_url}/api/v1/status\n"
            f"  Live SSE Stream     : {base_url}/api/v1/events\n"
            f"  Auth Required       : {'Bearer token' if token else 'No (loopback-only + Origin blocked)'}\n"
        )
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return

    sys.exit(serve_stdio(engine))


if __name__ == "__main__":
    main()
