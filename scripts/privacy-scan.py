#!/usr/bin/env python3
"""Zero-PII, hardcoded-path and secret scan for every file that would be committed.

    python3 scripts/privacy-scan.py          # exit 1 and list hits, exit 0 when clean

Run by CI (`verify` job) before anything is deployed. It scans the files git
tracks plus untracked files that are not ignored (what `git add .` would pick
up), so a local, git-ignored `.env.local` or `.dev.vars` never fails the scan
but a staged one does. Outside a git checkout it walks the tree instead.

Two kinds of finding:
  - content: home paths (Windows, macOS, Linux), Tailscale names, e-mail
    addresses (other than example.* and no-reply placeholders), private,
    CGNAT and link-local IPv4 addresses, agent scratch paths, and common
    credential formats (private keys, GitHub, AWS, Slack, OpenAI/Anthropic-
    style, Google, npm, Stripe live keys);
  - file names that hold secrets by convention (.env.*, .dev.vars, *.pem,
    *.key, *.p12, .npmrc, config.local.json), which .gitignore also excludes.

`find_leaks(text)` is also used by scripts/extract-early.py, which refuses to
write public JSON that would fail this scan.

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
    ("linux_home", re.compile(r"(?<![A-Za-z0-9_.-])/home/[A-Za-z0-9._-]+")),
    ("tailscale_dns", re.compile(r"\b[a-z0-9-]+\.[a-z0-9-]+\.ts\.net\b", re.I)),
    ("personal_email", re.compile(r"[a-zA-Z0-9._%+-]+@(?:gmail\.com|thisness\.us)\b", re.I)),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")),
    ("private_ipv4", re.compile(
        r"(?<![0-9.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
        r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.\d{1,3}){2}|169\.254(?:\.\d{1,3}){2})(?![0-9]|\.\d)"
    )),
    ("agent_scratch", re.compile(r"\.gemini[/\\]antigravity", re.I)),
]
PERSONAL_EMAIL = PII_PATTERNS[4][1]
# Placeholder addresses that may appear in docs and examples.
ALLOWED_EMAIL = re.compile(
    r"@(?:example\.(?:com|org|net)|[a-z0-9-]+\.example|users\.noreply\.github\.com)$|^no-?reply@", re.I
)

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


JSON_UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")


def _decoded_variant(text: str) -> str | None:
    r"""Undo JSON/JS string escapes (`\/`, `@`) that would hide a path or address from the
    patterns, e.g. `\/home\/someone` or `ops@corp.org` in a verbatim-copied JSON file."""
    if "\\/" not in text and "\\u" not in text:
        return None
    decoded = JSON_UNICODE_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), text.replace("\\/", "/"))
    return decoded if decoded != text else None


def find_leaks(text: str) -> list[tuple[str, str]]:
    """Return (label, sample) for every PII/secret match in text; credential samples are masked."""
    found: list[tuple[str, str]] = []
    variants = [text]
    decoded = _decoded_variant(text)
    if decoded is not None:
        variants.append(decoded)
    for variant in variants:
        for label, rx in CONTENT_PATTERNS:
            for m in rx.finditer(variant):
                sample = m.group(0)
                if label == "email" and (ALLOWED_EMAIL.search(sample) or PERSONAL_EMAIL.fullmatch(sample)):
                    continue  # documentation placeholder, or already reported as personal_email
                # CI logs are public: never echo a credential, only its prefix.
                hit = (label, sample[:8] + "***" if label in SECRET_LABELS else sample[:80])
                if variant is text or hit not in found:
                    found.append(hit)
    return found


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
        hits.extend((rel, label, sample) for label, sample in find_leaks(txt))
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
