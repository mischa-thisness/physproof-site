#!/usr/bin/env python3
"""Zero-PII, hardcoded-path and secret scan for every file that would be committed.

    python3 scripts/privacy-scan.py          # exit 1 and list hits, exit 0 when clean

Run by CI (`verify` job) before anything is deployed. It scans the files git
tracks plus untracked files that are not ignored (what `git add .` would pick
up), so a local, git-ignored `.env.local` or `.dev.vars` never fails the scan
but a staged one does. Outside a git checkout it walks the tree instead.

Two kinds of finding:
  - content: personal home paths, Tailscale names, personal e-mail domains,
    agent scratch paths, and common credential formats (private keys, GitHub,
    AWS, Slack, OpenAI/Anthropic-style, Google, npm, Stripe live keys);
  - file names that hold secrets by convention (.env.*, .dev.vars, *.pem,
    *.key, *.p12, .npmrc, config.local.json), which .gitignore also excludes.

Stdlib only, like the rest of the Python tooling.
"""
from __future__ import annotations

import fnmatch
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", "node_modules", "dist", ".astro", ".wrangler", "__pycache__"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".woff2", ".woff", ".ico", ".gz", ".br", ".wasm", ".pyc"}
# The scanner itself spells out the patterns below.
SELF_EXEMPT = {"scripts/privacy-scan.py"}

PII_PATTERNS = [
    ("windows_home", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9._-]+", re.I)),
    ("macos_home", re.compile(r"/Users/[A-Za-z0-9._-]+")),
    ("tailscale_dns", re.compile(r"\b[a-z0-9-]+\.[a-z0-9-]+\.ts\.net\b", re.I)),
    ("personal_email", re.compile(r"[a-zA-Z0-9._%+-]+@(?:gmail\.com|thisness\.us)\b", re.I)),
    ("agent_scratch", re.compile(r"\.gemini[/\\]antigravity", re.I)),
]

SECRET_PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("openai_anthropic_key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("npm_token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("stripe_live_key", re.compile(r"\b[rs]k_live_[0-9A-Za-z]{20,}")),
    ("bearer_header", re.compile(r"(?i)\bauthorization\s*[:=]\s*[\"']?bearer\s+[A-Za-z0-9._~+/=-]{24,}")),
]

CONTENT_PATTERNS = PII_PATTERNS + SECRET_PATTERNS
SECRET_LABELS = {label for label, _ in SECRET_PATTERNS}

# Basenames that hold credentials by convention. `.env.example` is the one
# allowed template.
SECRET_FILE_GLOBS = [".env", ".env.*", ".dev.vars", ".dev.vars.*", "*.pem", "*.key", "*.p12", "*.pfx", ".npmrc", "config.local.json"]
SECRET_FILE_ALLOW = {".env.example"}


def candidate_files() -> list[pathlib.Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, check=True,
        ).stdout
        rels = sorted({r for r in out.decode("utf-8", "surrogateescape").split("\0") if r})
        return [ROOT / r for r in rels]
    except (OSError, subprocess.CalledProcessError):
        return sorted(p for p in ROOT.rglob("*") if p.is_file())


def scan() -> list[tuple[str, str, str]]:
    hits: list[tuple[str, str, str]] = []
    for path in candidate_files():
        rel = path.relative_to(ROOT).as_posix()
        parts = rel.split("/")
        if any(part in SKIP_DIRS for part in parts) or not path.is_file():
            continue
        name = parts[-1]
        if name not in SECRET_FILE_ALLOW and any(fnmatch.fnmatch(name, g) for g in SECRET_FILE_GLOBS):
            hits.append((rel, "secret_file", name))
        if rel in SELF_EXEMPT or path.suffix.lower() in BINARY_SUFFIXES:
            continue
        if "atlas" in parts and "bin" in parts:
            continue
        txt = path.read_text(encoding="utf-8", errors="ignore")
        for label, rx in CONTENT_PATTERNS:
            for m in rx.finditer(txt):
                sample = m.group(0)
                # CI logs are public: never echo a credential, only its prefix.
                sample = sample[:8] + "***" if label in SECRET_LABELS else sample[:80]
                hits.append((rel, label, sample))
    return hits


def main() -> int:
    hits = scan()
    if hits:
        for rel, label, sample in hits[:50]:
            print(f"PII/SECRET LEAK: {rel}: {label}: {sample}")
        if len(hits) > 50:
            print(f"... and {len(hits) - 50} more")
        return 1
    print("Zero-PII, portable-path & secret audit PASSED (0 hits).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
