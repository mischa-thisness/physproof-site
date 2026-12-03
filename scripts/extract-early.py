#!/usr/bin/env python3
"""Read-only static extractor: PhysProof-early -> physproof-site/public/.

Reads strictly read-only from the archived PhysProof-early corpus (and an optional
KV Atlas/state backup) and emits deterministic, CDN-ready static JSON, sharded Lean
source chunks, and static /api/* files for 2D Atlas & 3D Argon.
NEVER modifies PhysProof-early or the public PhysProof repository.

/api/state and /api/events are built from an allowlist of fields (STATE_SPEC, EVENT_SPEC)
rather than copied, and every JSON file is checked with scripts/privacy-scan.py's patterns
before it is written; the run stops instead of publishing an e-mail, home path, private
IP or credential.

Every number in the ledger is read from an input; a missing key stops the run instead of
falling back to a remembered value. Output is generated into .extract-staging/, validated, and
only then moved onto public/, with public/data/provenance.json recording the corpus commit,
the extractor version and the SHA-256 of every input.

    python scripts/extract-early.py                   # full extraction (needs PhysProof-early)
    python scripts/extract-early.py --check           # regenerate and diff against public/, write nothing
    python scripts/extract-early.py --reproject-api   # re-apply the allowlist to the committed
                                                      # public/api/state and public/api/events
    python scripts/extract-early.py --self-test       # unit checks, no corpus needed

Environment variables (all optional; portable relative defaults are used if unset):
  PHYSPROOF_SITE_DIR      Path to this physproof-site checkout (default: repo root)
  PHYSPROOF_EARLY_DIR     Path to local PhysProof-early archive (default: ../PhysProof-early)
  PHYSPROOF_KV_BACKUP_DIR Optional directory containing current-state.json backup (without it the
                          committed public/api/state snapshot is kept)
  PHYSPROOF_ATLAS_DIR     Output directory of PhysProof-early's scripts/build-proof-atlas.py
                          (default: public/data/atlas; without inputs the committed Atlas is kept)
  PHYSPROOF_SNAPSHOT_DATE Snapshot date (YYYY-MM-DD); default: commit date of the corpus HEAD
"""

import bisect
import collections
import datetime
import gzip
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from types import ModuleType
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

SITE = pathlib.Path(
    os.environ.get("PHYSPROOF_SITE_DIR") or pathlib.Path(__file__).resolve().parent.parent
).resolve()
EARLY = pathlib.Path(
    os.environ.get("PHYSPROOF_EARLY_DIR") or (SITE.parent / "PhysProof-early")
).resolve()
_kv_env = os.environ.get("PHYSPROOF_KV_BACKUP_DIR", "").strip()
KV_BACKUP = pathlib.Path(_kv_env).resolve() if _kv_env else None

PUBLIC = SITE / "public"
DATA_DIR = PUBLIC / "data"
API_DIR = PUBLIC / "api"
# Atlas v2 inputs: the output directory of PhysProof-early's scripts/build-proof-atlas.py
# (manifest.json, atlas-<hash>.bin.gz, detail-<hash>-d<k>.json). PHYSPROOF_ATLAS_DIR points at
# it directly; the legacy default is a copy dropped into public/data/atlas, which is deleted
# once it has been published (an external directory is never deleted).
LEGACY_ATLAS_SRC = DATA_DIR / "atlas"
_atlas_env = os.environ.get("PHYSPROOF_ATLAS_DIR", "").strip()
ATLAS_SRC = pathlib.Path(_atlas_env).resolve() if _atlas_env else LEGACY_ATLAS_SRC
STAGE = SITE / ".extract-staging"
EXTRACTOR_VERSION = "3"


def load_json(path: pathlib.Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class MissingInput(SystemExit):
    pass


def require(obj: Any, path: str, source: str) -> Any:
    """obj[a][b]... for path 'a.b'; stop the run if any key is missing or null.

    The extractor never substitutes a remembered value for a missing input: a renamed key or a
    partial upstream file must fail loudly rather than republish yesterday's numbers.
    """
    cur = obj
    for key in path.split("."):
        if not isinstance(cur, dict) or cur.get(key) is None:
            raise MissingInput(f"ERROR: required key '{path}' is missing from {source}; refusing to guess it.")
        cur = cur[key]
    return cur


def sha256_file(path: "pathlib.Path | str") -> str:
    """SHA-256 over LF-normalised bytes, so Windows (autocrlf) and Linux checkouts record the same
    digest (as scripts/build-visualizers.mjs does for PROVENANCE.json)."""
    return hashlib.sha256(pathlib.Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def sha256_tree(root: pathlib.Path, pattern: str) -> str:
    """One digest over every file matching pattern under root (relative path + content)."""
    h = hashlib.sha256()
    for p in sorted(root.rglob(pattern)):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0" + sha256_file(p).encode() + b"\n")
    return h.hexdigest()


def git_out(repo: pathlib.Path, *args: str) -> Optional[str]:
    """Output of a read-only git command in repo, or None if repo is not a git checkout."""
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                              check=True, timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def git_last_commit(repo: pathlib.Path, paths: Sequence[str] = ()) -> Tuple[Optional[str], Optional[str]]:
    """(commit, ISO commit date) of the newest commit touching paths (all of HEAD if none)."""
    out = (git_out(repo, "log", "-1", "--format=%H %cI", "--", *paths) or "").split()
    return (out[0], out[1]) if len(out) == 2 else (None, None)


def _load_privacy_scan() -> ModuleType:
    spec = importlib.util.spec_from_file_location("privacy_scan", pathlib.Path(__file__).resolve().parent / "privacy-scan.py")
    if spec is None or spec.loader is None:
        sys.exit("ERROR: cannot load scripts/privacy-scan.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PRIVACY = _load_privacy_scan()


def refuse_leaks(path: pathlib.Path, txt: str) -> None:
    """Exit instead of publishing text that the CI privacy scan would reject."""
    leaks = PRIVACY.find_leaks(txt)
    if leaks:
        rel = path.relative_to(SITE).as_posix() if path.is_relative_to(SITE) else path.name
        for label, sample in leaks[:20]:
            print(f"ERROR: {rel}: {label}: {sample}", file=sys.stderr)
        sys.exit(f"Refusing to write {rel}: {len(leaks)} PII/secret match(es). Fix the source or the projection.")


def save_json(path: pathlib.Path, obj: Any, compact: bool = True) -> None:
    if compact:
        txt = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    else:
        txt = json.dumps(obj, ensure_ascii=False, indent=2)
    # Everything written here is published. Refuse output that the CI privacy scan would
    # reject (e-mails, home paths, private IPs, credential formats) instead of writing it.
    refuse_leaks(path, txt)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(txt, encoding="utf-8")


def copy_public_text(src: pathlib.Path, dst: pathlib.Path) -> None:
    """shutil.copy2 for verbatim-published text (JSON) files, with the same leak guard as save_json."""
    refuse_leaks(dst, src.read_text(encoding="utf-8", errors="ignore"))
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def parse_dashboard_header(text: str) -> Dict[str, str]:
    """Extract metadata from v1 /- @dashboard ... -/ header if present."""
    m = re.search(r"/-\s*@dashboard\s*\n(.*?)\n-/", text, re.S)
    if not m:
        return {}
    meta = {}
    cur_key = None
    for line in m.group(1).splitlines():
        if not line.strip():
            continue
        km = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*):\s*(.*)$", line)
        if km:
            k, v = km.group(1), km.group(2).strip()
            meta[k] = v
            cur_key = k
        elif cur_key == "links":
            pass
    return meta


def parse_plain_summary(text: str) -> str:
    m = re.search(r"/-\s*PLAIN\s*\n(.*?)\n(?:confidence:|<svg|-/)", text, re.S)
    if not m:
        return ""
    s = re.sub(r"\s+", " ", m.group(1)).strip()
    return s[:320]


def clean_prose(text: Optional[str]) -> str:
    """Strip raw markdown links, LaTeX $ delimiters, backticks, and inline SVG XML."""
    if not text:
        return ""
    s = re.sub(r"<svg[\s\S]*?</svg>", "[Archived figure snapshot]", text, flags=re.I)
    s = re.sub(r"<svg[\s\S]*$", "[Archived figure snapshot]", s, flags=re.I)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("\\times", "×").replace("\\ge", "≥").replace("\\le", "≤").replace("\\Delta", "Δ").replace("\\leftrightarrow", "↔")
    s = re.sub(r"[$`*_]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def strip_v1_cms_headers(text: str) -> str:
    """For clean reading in the Static Lean Drawer, keep the mathematical source intact
    while noting whether v1 headers existed; return full source so line numbers match."""
    return text


def sanitize_state_obj(obj: Any) -> Any:
    """Strip host-specific seat names from archived state snapshots before publishing."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "seat" and isinstance(v, str):
                out[k] = "archive"
            else:
                out[k] = sanitize_state_obj(v)
        return out
    if isinstance(obj, list):
        return [sanitize_state_obj(x) for x in obj]
    return obj


# ── Public allowlist for /api/state and /api/events ──
# Both files are built from private operational sources (the KV state backup and the agent
# event log in .session-continuity.json). Only fields that the Argon/Atlas bundles in
# public/vendor read are published, by building new objects from these keys. Everything
# else is dropped, including publish nonces, git tree/root hashes, refresh timestamps,
# event and investigation ids, and any field that appears upstream in the future.
# KEEP copies a subtree as is; it is only used for numeric summaries.
KEEP = "keep"


def _fields(*names: str, **nested: Any) -> Dict[str, Any]:
    spec = {n: KEEP for n in names}
    spec.update(nested)
    return spec


EVENT_SPEC = _fields(
    "type", "target", "message", "timestamp", "session_id", "agent", "attribution",
    "branch", "channel", "depth", "analogy", "analogy_conf", "analogy_breaks",
)
STATE_SPEC = _fields(
    "synced_at",
    sorry_db=_fields(
        "generated", "stats", "meta", "session",
        sorrys=[_fields(
            "name", "file", "line", "status", "difficulty", "kind", "attempts", "note", "description",
            "reference", "sorry_count", "strategy", "tags", "blocks", "proof_kind", "provenance",
            "vacuous", "verification",
            attempt_history=[_fields("session", "strategy", "result", "reason", "timestamp", "source")],
        )],
        nodes=[_fields(
            "file", "body", "id", "label", "phase", "difficulty", "blocks", "blockedBy", "desc",
            "relevance", "ref", "url", "integrity", "findings", "contagion", "axiom_count", "status",
            "sorry_count", "milestone", "domain",
            links=[_fields("title", "url", "type")],
        )],
        derived_bounds=_fields(
            "count", "files_with", "files_total", "core_count", "wave_w_count", "wave_s_count", "wave_count",
            items=[_fields("thm", "file")],
        ),
    ),
    audit=_fields(
        "generated", "stats",
        findings=[_fields("type", "axioms", "file", "line", "declaration", "session", "reason")],
        nodes=[_fields("file", "id", "label", "phase", "integrity", "findings", "contagion", "tainted")],
    ),
)


def project(obj: Any, spec: Any) -> Any:
    """Rebuild obj from the keys named in spec, keeping the source key order."""
    if spec == KEEP:
        return obj
    if isinstance(spec, list):
        return [project(x, spec[0]) for x in obj] if isinstance(obj, list) else []
    if not isinstance(obj, dict):
        return {}
    return {k: project(v, spec[k]) for k, v in obj.items() if k in spec}


def public_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    ev2: Dict[str, Any] = project(ev, EVENT_SPEC)
    if isinstance(ev2.get("message"), str) and "<svg" in ev2["message"].lower():
        ev2["message"] = clean_prose(ev2["message"])
    return ev2


def build_static_api(
    cur_state: Any, raw_events: List[Any]
) -> Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]:
    """Return the public /api/state and /api/events payloads."""
    cur_state = project(sanitize_state_obj(cur_state or {}), STATE_SPEC)
    recent_events = [public_event(ev) for ev in raw_events if isinstance(ev, dict)]
    static_state = {
        "state": cur_state,
        "lastSync": cur_state.get("synced_at", "2026-11-19T19:02:30Z"),
        "lastActivity": recent_events[-1].get("timestamp") if recent_events else "2026-11-19T19:02:30Z",
        "events": recent_events[-80:],
        "sessions": [],
        "archived": True,
    }
    events = {"events": recent_events, "revision": len(recent_events), "archived": True}
    return static_state, events, recent_events


def place_curve(raw_samples: List[Dict[str, Any]], sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Place growth-history samples (one per sampled git commit) on the session axis.

    A sample that names its session keeps it. Otherwise its commit time is mapped to the
    session logs by date: onto the sessions logged that UTC day (spread by time of day), or
    else onto the latest session logged before it. Undated sessions in between are left to
    the client's interpolation. Every real sample is kept, the last one included, and no
    point is invented; several samples can share a session and stay in commit order.
    """
    run = ""
    axis = []  # (monotone date, session n); a few logs are dated out of order
    for n, d in sorted((s["n"], s["d"]) for s in sessions if s.get("d")):
        run = max(run, d)
        axis.append((run, n))
    days = [d for d, _ in axis]
    curve = []
    for sm in raw_samples:
        n = sm.get("session")
        ts = sm.get("ts")
        if n is None:
            if not isinstance(ts, (int, float)) or not axis:
                sys.exit(f"growth sample {sm.get('commit')!r} has neither a session nor a timestamp to place it by")
            t = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
            day = t.date().isoformat()
            lo, hi = bisect.bisect_left(days, day), bisect.bisect_right(days, day)
            if hi > lo:
                frac = (t.hour * 3600 + t.minute * 60 + t.second) / 86400
                n = axis[lo][1] + round(frac * (axis[hi - 1][1] - axis[lo][1]))
            else:
                n = axis[lo - 1][1] if lo > 0 else 1
        curve.append({
            "n": int(n),
            "done": sm.get("done") or 0,
            "open": sm.get("open") or 0,
            "nodes": sm.get("nodes") or 0,
            "ts": ts,
            "commit": (sm.get("commit") or "")[:8],
        })
    return sorted(curve, key=lambda c: (c["n"], c["ts"] or 0))


PAPER_MD_PREFERENCE = ("paper.md", "index.md", "main.md", "{slug}.md", "readme.md")
# "**Status:** ...", "**Source:** ...", "Author: ...", "Published at ...": front matter, not prose.
_META_PARA = re.compile(r"^(?:\*\*[^*\n]{1,40}:\*\*|\*\*[^*\n]{1,40}\*\*:|[A-Z][\w /-]{0,30}:\s|Published at\b|Version\s+\d)")
_GUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_PLAN_SUFFIX = re.compile(r"\s+[—–-]\s+(?:chapter plan|media contract)\b.*$", re.I)
_SUMMARY_LABEL = re.compile(r"^(?:one-sentence\s+)?summary(?:\s+for\s+the\s+reader)?\s*[.:]\s*", re.I)


def pick_paper_markdown(d: pathlib.Path) -> Optional[pathlib.Path]:
    """The manuscript's main markdown file: paper/index/main/<slug>/README.md in that order, then the largest."""
    md = {f.name.lower(): f for f in d.glob("*.md") if f.is_file()}
    for name in PAPER_MD_PREFERENCE:
        name = name.format(slug=d.name.lower())
        if name in md:
            return md[name]
    return max(md.values(), key=lambda f: (f.stat().st_size, f.name)) if md else None


def markdown_paragraphs(text: str) -> Iterator[Tuple[str, str]]:
    """Yield (preceding heading, paragraph) with hard-wrapped lines joined; code blocks dropped."""
    heading, fenced = "", False
    buf: List[str] = []
    for raw in text.splitlines() + [""]:
        ln = raw.strip()
        if ln.startswith("```"):
            fenced = not fenced
            buf = []
            continue
        if fenced:
            continue
        if not ln or ln.startswith("#"):
            if buf:
                yield heading, " ".join(buf)
                buf = []
            if ln.startswith("#"):
                heading = re.sub(r"^#+\s*", "", ln)
            continue
        buf.append(ln)


def excerpt_from_markdown(text: str, limit: int = 240) -> str:
    """First full prose paragraph (the abstract's, if there is one), cut at a word boundary."""
    candidates: List[str] = []
    has_heading = any(ln.lstrip().startswith("#") for ln in text.splitlines())
    for heading, para in markdown_paragraphs(text):
        if has_heading and heading == "":  # masthead/generator lines above the first heading
            continue
        if para.startswith((">", "|", "-", "* ", "+ ", "<", "!", "[", "`", "$$", "---")) or _GUID.search(para):
            continue
        if re.match(r"\d+[.)]\s", para):  # numbered list item
            continue
        if _META_PARA.match(para) or (para.startswith("*") and para.endswith("*") and not para.startswith("**")):
            continue
        prose = _SUMMARY_LABEL.sub("", clean_prose(para))
        if len(prose) < 80:
            continue
        if heading.lower().startswith("abstract"):
            candidates.insert(0, prose)
            break
        candidates.append(prose)
    if not candidates:
        return ""
    prose = candidates[0]
    if len(prose) <= limit:
        return prose
    return prose[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def paper_title_excerpt(d: pathlib.Path, pm: Dict[str, Any]) -> Tuple[str, str]:
    """(title, excerpt) for a legacy Papers/<slug>/ directory; the manifest title wins."""
    mf = pick_paper_markdown(d)
    text = mf.read_text(encoding="utf-8", errors="replace") if mf else ""
    title = pm.get("title")
    if not title:
        h1 = next((ln.strip()[2:].strip() for ln in text.splitlines()[:40] if ln.strip().startswith("# ")), "")
        title = _PLAN_SUFFIX.sub("", h1) or d.name.replace("-", " ").title()
    return clean_prose(title), excerpt_from_markdown(text)


# A Lean declaration header: optional attributes and modifiers, a keyword, then the name.
DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|partial|unsafe|nonrec)\s+)*"
    r"(?:theorem|lemma|def|abbrev|instance|structure|inductive|axiom|class|opaque)\s+([^\s:({\[]+)"
)


def decl_name_matches(declared: str, name: str) -> bool:
    """`theorem Foo.bar` inside `namespace PhysProof` declares PhysProof.Foo.bar, and so on."""
    return declared == name or name.endswith("." + declared) or declared.endswith("." + name)


def resolve_decl_line(text: str, name: str, line: int) -> Optional[int]:
    """1-based line where `name` is declared in text, nearest to the recorded line; None if absent."""
    hits = [i for i, ln in enumerate(text.splitlines(), 1)
            if (m := DECL_RE.match(ln)) and decl_name_matches(m.group(1), name)]
    return min(hits, key=lambda i: (abs(i - line), i)) if hits else None


def reresolve_decl_lines(obj: Any, read_source: Callable[[str], Optional[str]]) -> List[str]:
    """Point every {name, file, line} in obj at the line that declares name (in place).

    progress-evidence.json records lines by hand and they drift onto docstrings and #check lines
    as files change; the site highlights exactly that line. Returns the refs that did not resolve.
    """
    unresolved = []
    if isinstance(obj, list):
        for x in obj:
            unresolved += reresolve_decl_lines(x, read_source)
    elif isinstance(obj, dict):
        name, f, line = obj.get("name"), obj.get("file"), obj.get("line")
        if isinstance(name, str) and isinstance(f, str) and isinstance(line, int):
            text = read_source(f)
            found = resolve_decl_line(text, name, line) if text is not None else None
            if found is None:
                unresolved.append(f"{f}:{line} {name}")
            else:
                obj["line"] = found
        for v in obj.values():
            if isinstance(v, (dict, list)):
                unresolved += reresolve_decl_lines(v, read_source)
    return unresolved


def reproject_committed_api() -> None:
    """Apply the allowlist to the committed public/api/state and /api/events (no corpus needed).

    /api/events holds the newest 200 events and /api/state the newest 80 of them, so both are
    rebuilt from the committed /api/events plus the committed state snapshot.
    """
    committed_state = load_json(API_DIR / "state")
    committed_events = load_json(API_DIR / "events").get("events") or []
    static_state, events, _ = build_static_api(committed_state.get("state") or {}, committed_events)
    save_json(API_DIR / "state", static_state, compact=True)
    save_json(API_DIR / "events", events, compact=True)
    print(f"Re-projected public/api/state and public/api/events ({len(events['events'])} events).")


def find_atlas_inputs(
    src: pathlib.Path,
) -> Optional[Tuple[Dict[str, Any], pathlib.Path, Dict[str, pathlib.Path]]]:
    """Return (manifest, gz_path, {shard: detail_path}) if src holds a complete Atlas v2 build.

    Completeness is checked before anything is written: the PATL bin and every detail shard the
    manifest lists must be present, or the run stops (a manifest pointing at a missing bin would
    404 on /atlas). Returns None when src has no manifest at all.
    """
    manifest_src = src / "manifest.json"
    if not manifest_src.exists():
        return None
    manifest = load_json(manifest_src)
    h = require(manifest, "hash", manifest_src.name)
    require(manifest, "counts.nodes", manifest_src.name)
    require(manifest, "counts.edges", manifest_src.name)
    # build-proof-atlas.py writes atlas-<h>.bin.gz; older hand-made copies used bin-<h>.gz.
    gz_path = next((p for p in (src / f"atlas-{h}.bin.gz", src / f"bin-{h}.gz") if p.exists()), None)
    shards = {}
    missing = [] if gz_path else [f"atlas-{h}.bin.gz"]
    for entry in require(manifest, "detail", manifest_src.name):
        shard = entry.get("shard")
        dpath = src / f"detail-{h}-{shard}.json"
        if not shard or not dpath.exists():
            missing.append(dpath.name)
        else:
            shards[shard] = dpath
    if missing or gz_path is None:
        sys.exit(f"ERROR: incomplete Atlas build in {src.name}/ for hash {h}: missing {', '.join(missing)}. Nothing was written.")
    return manifest, gz_path, shards


def committed_atlas_complete(manifest: Dict[str, Any]) -> bool:
    """True if the committed public/api/atlas holds the bin and every detail shard of manifest."""
    h = manifest.get("hash")
    if not h or not (API_DIR / "atlas" / "bin" / h).is_file():
        return False
    return all((API_DIR / "atlas" / "detail" / h / str(e.get("shard"))).is_file() for e in manifest.get("detail") or [])


def validate_outputs(pub: pathlib.Path, final_session: int) -> None:
    """Structural checks on the staged tree before anything replaces the committed files."""
    data = pub / "data"
    problems = []
    ledger = load_json(data / "ledger.json")
    for section in ("headline", "epistemic", "empirical"):
        for k, v in (ledger.get(section) or {}).items():
            if v is None or (isinstance(v, str) and not v):
                problems.append(f"ledger.json {section}.{k} is empty")
    if not ledger.get("landmarks"):
        problems.append("ledger.json has no landmarks")
    tl = load_json(data / "timeline-1062.json")
    if tl.get("maxSession") != final_session or not tl.get("sessions") or not tl.get("curve"):
        problems.append("timeline-1062.json is missing sessions, curve or maxSession")
    elif [c["n"] for c in tl["curve"]] != sorted(c["n"] for c in tl["curve"]):
        problems.append("timeline-1062.json curve is not in session order")
    mi = load_json(data / "modules-index.json")
    if not mi.get("modules") or mi.get("total") != len(mi["modules"]):
        problems.append("modules-index.json total does not match its modules")
    shards = load_json(data / "lean-path-shards.json")
    for sid in sorted(set(shards.values())):
        if not (data / "lean-chunks" / f"chunk-{sid}.json").is_file():
            problems.append(f"lean-chunks/chunk-{sid}.json is missing")
    pa = load_json(data / "papers-archive.json")
    if not pa.get("papers") or pa.get("total") != len(pa["papers"]):
        problems.append("papers-archive.json total does not match its papers")
    if problems:
        sys.exit("ERROR: staged output failed validation; nothing was published:\n  " + "\n  ".join(problems))


def publish_stage(pub: pathlib.Path, check: bool) -> List[str]:
    """Compare (check=True) or move (check=False) every staged file onto its public/ counterpart."""
    changed = []
    for p in sorted(x for x in pub.rglob("*") if x.is_file()):
        rel = p.relative_to(pub)
        dst = PUBLIC / rel
        same = dst.is_file() and dst.read_bytes() == p.read_bytes()
        if not same and rel.as_posix() == "data/provenance.json" and dst.is_file():
            def strip(d: Dict[str, Any]) -> Dict[str, Any]:
                return {k: v for k, v in d.items() if k != "generated_at"}

            same = strip(load_json(dst)) == strip(load_json(p))
        if not same:
            changed.append(rel.as_posix())
        if not check and not same:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dst)
    return changed


def main(check: bool = False) -> None:
    if not EARLY.exists():
        print(
            f"ERROR: PhysProof-early archive not found at {EARLY}.\n"
            "Set PHYSPROOF_EARLY_DIR=/path/to/PhysProof-early to re-extract static data.",
            file=sys.stderr,
        )
        sys.exit(1)
    # Everything is generated into a staging tree, validated, and only then moved onto public/,
    # so a failed or partial run leaves the committed data untouched.
    shutil.rmtree(STAGE, ignore_errors=True)
    pub = STAGE / "public"
    try:
        final_session, atlas_published = generate(pub)
        validate_outputs(pub, final_session)
        changed = publish_stage(pub, check)
    finally:
        shutil.rmtree(STAGE, ignore_errors=True)
    if check:
        if changed:
            print(f"--check: {len(changed)} file(s) differ from the committed public/ tree:")
            for rel in changed:
                print(f"   {rel}")
            sys.exit(1)
        print("--check: regenerated output matches the committed public/ tree.")
        return
    if atlas_published and ATLAS_SRC == LEGACY_ATLAS_SRC:
        # The bin and shards are now under public/api/atlas; drop the duplicate input copy.
        shutil.rmtree(LEGACY_ATLAS_SRC)
    print(f"Published {len(changed)} changed file(s) into public/.")
    print("DONE!")


def generate(pub: pathlib.Path) -> Tuple[int, bool]:
    """Build every published file under pub (a staging copy of public/). Returns (final session, atlas rebuilt?)."""
    data = pub / "data"
    api = pub / "api"
    chunks_dir = data / "lean-chunks"
    inputs = {}

    def load_input(rel: str) -> Any:
        path = EARLY / rel
        inputs[rel] = sha256_file(path)
        return load_json(path)

    PK, SORRY, AUD, IG, AX = ".proof-kind-summary.json", ".sorry-db", ".audit-db", ".module-import-graph.json", ".axiom-closure-census.json"
    PROGRESS, BENCH = "data/progress-evidence.json", "data/experiment-benchmark.json"
    print(f"1. Loading authoritative JSON datasets from {EARLY.name} (read-only)...")
    proof_kind = load_input(".proof-kind-summary.json")
    sorry_db = load_input(".sorry-db")
    audit_db = load_input(".audit-db")
    growth = load_input(".growth-history.json")
    import_graph = load_input(".module-import-graph.json")
    axiom_census = load_input(".axiom-closure-census.json")
    paper_manifests = load_input(".paper-manifests.json")
    progress_ev = load_input("data/progress-evidence.json")
    benchmark = load_input("data/experiment-benchmark.json")
    continuity = load_input(".session-continuity.json")

    # The snapshot is the newest corpus commit that changed any input (later commits elsewhere
    # in the corpus do not change the published data).
    input_paths = [*inputs, "PhysProof", "JOURNAL", "Papers", "lean-toolchain", "dashboard/src/data/unified-validation.json"]
    corpus_commit, corpus_date = git_last_commit(EARLY)
    inputs_commit, inputs_date = git_last_commit(EARLY, input_paths)
    inputs_dirty = bool(git_out(EARLY, "status", "--porcelain", "--", *input_paths))
    snapshot_date = os.environ.get("PHYSPROOF_SNAPSHOT_DATE", "").strip() or (
        datetime.datetime.fromisoformat(inputs_date).astimezone(datetime.timezone.utc).date().isoformat()
        if inputs_date else "")
    if not snapshot_date:
        sys.exit("ERROR: PhysProof-early is not a git checkout; set PHYSPROOF_SNAPSHOT_DATE=YYYY-MM-DD.")
    if inputs_dirty:
        print("   WARNING: PhysProof-early has uncommitted changes to extractor inputs (recorded in provenance.json).")
    toolchain = (EARLY / "lean-toolchain").read_text(encoding="utf-8").strip()
    tm = re.search(r"v?(\d+\.\d+\.\d+[\w.-]*)$", toolchain)
    if not tm:
        sys.exit(f"ERROR: cannot read a Lean version from lean-toolchain ({toolchain!r}).")

    session_files = {}
    for sp in (EARLY / "JOURNAL").glob("session-*.md"):
        m = re.match(r"session-(\d+)\.md$", sp.name)
        if m:
            session_files[int(m.group(1))] = sp
    if not session_files:
        sys.exit("ERROR: no JOURNAL/session-*.md logs found.")
    final_session = max(session_files)
    paper_dirs = sorted(d for d in (EARLY / "Papers").iterdir() if d.is_dir())
    flagship_count = len(list((SITE / "src" / "content" / "papers").glob("*.mdx")))

    # ── Copy self-hosted fonts ──
    fonts_src = EARLY / "dashboard" / "src" / "fonts"
    (pub / "fonts").mkdir(parents=True, exist_ok=True)
    for wf in fonts_src.glob("*.woff2"):
        shutil.copy2(wf, pub / "fonts" / wf.name)

    # ── 2. Wire Atlas v2 static CDN files under /api/atlas/* ──
    print("2. Preparing static /api/atlas/* CDN assets (zero KV)...")
    atlas_in = find_atlas_inputs(ATLAS_SRC)
    if atlas_in:
        manifest, gz_path, detail_files = atlas_in
        h = manifest["hash"]
        inputs[f"atlas/{gz_path.name}"] = sha256_file(gz_path)
        save_json(api / "atlas" / "manifest" / "v2", manifest, compact=True)
        # Decompress .gz PATL binary so Cloudflare Pages serves raw PATL. Cloudflare only
        # compresses it over the wire because public/_headers labels /api/atlas/bin/* with a
        # compressible Content-Type (application/x-protobuf, not application/octet-stream).
        raw_bin = gzip.decompress(gz_path.read_bytes())
        (api / "atlas" / "bin").mkdir(parents=True, exist_ok=True)
        (api / "atlas" / "bin" / h).write_bytes(raw_bin)
        print(f"   Decompressed PATL bin: {len(raw_bin):,} bytes -> /api/atlas/bin/{h}")
        for shard, dfile in sorted(detail_files.items()):
            copy_public_text(dfile, api / "atlas" / "detail" / h / shard)
        atlas_source = f"build-proof-atlas output, hash {h}"
    else:
        committed = API_DIR / "atlas" / "manifest" / "v2"
        if not committed.exists():
            sys.exit(f"ERROR: no Atlas inputs in {ATLAS_SRC.name}/ and no committed /api/atlas/manifest/v2 to reuse.")
        manifest = load_json(committed)
        if not committed_atlas_complete(manifest):
            sys.exit("ERROR: the committed /api/atlas/manifest/v2 names a bin or detail shard that is not committed.")
        print(f"   Reusing existing static /api/atlas/manifest/v2 (hash {manifest.get('hash')})")
        atlas_source = f"committed public/api/atlas, hash {manifest.get('hash')}"
    atlas_counts = manifest["counts"]

    # Static /api/unified-validation, /api/state, /api/intelligence, /api/events for Atlas & Argon
    uv_src = EARLY / "dashboard" / "src" / "data" / "unified-validation.json"
    if uv_src.exists():
        inputs["dashboard/src/data/unified-validation.json"] = sha256_file(uv_src)
        copy_public_text(uv_src, api / "unified-validation")

    if KV_BACKUP is not None:
        cur_state = load_json(KV_BACKUP / "current-state.json")
        inputs["kv-backup/current-state.json"] = sha256_file(KV_BACKUP / "current-state.json")
        state_source = "PHYSPROOF_KV_BACKUP_DIR/current-state.json"
    else:
        # Without a KV backup, keep the committed (already allowlisted) state snapshot instead
        # of publishing an empty one.
        cur_state = load_json(API_DIR / "state").get("state") or {}
        state_source = "committed public/api/state"
    static_state, events_payload, recent_events = build_static_api(cur_state, (continuity.get("events") or [])[-200:])
    save_json(api / "state", static_state, compact=True)
    save_json(api / "events", events_payload, compact=True)
    save_json(
        api / "intelligence",
        {
            "proof_kind": {"counts": require(proof_kind, "counts", PK),
                           "headline_done": require(proof_kind, "proof_form_headline_done", PK)},
            "experiment_benchmark": {"stats": require(benchmark, "stats", BENCH)},
            "axioms": list(require(axiom_census, "carriers", AX).keys()),
            "audit": require(audit_db, "stats", AUD),
        },
        compact=True,
    )

    # ── 3. Build public/data/ledger.json ──
    # Every number comes from an input; a missing key stops the run (see require()).
    print("3. Building public/data/ledger.json...")
    pk_counts = require(proof_kind, "counts", PK)
    sorry_stats = require(sorry_db, "stats", SORRY)
    audit_stats = require(audit_db, "stats", AUD)
    bench_stats = require(benchmark, "stats", BENCH)
    # Experiments scored neither pass nor fail (datum records such as etp_equational_laws carry
    # pass: null). Published so pass + fail + unscored always adds up to the total on the site.
    bench_unscored = (require(bench_stats, "total_experiments", BENCH + " stats")
                      - require(bench_stats, "pass_count", BENCH + " stats")
                      - require(bench_stats, "fail_count", BENCH + " stats"))
    if bench_unscored < 0:
        sys.exit(f"ERROR: {BENCH} stats: pass_count + fail_count exceeds total_experiments.")
    ig_stats = require(import_graph, "stats", IG)
    scanned = require(axiom_census, "scanned", AX)
    pure = require(axiom_census, "pure", AX)
    archive_count = len(paper_dirs)
    landmarks = require(progress_ev, "landmarks", PROGRESS)
    dead_ends = require(progress_ev, "dead_ends", PROGRESS)

    def read_lean(rel: str) -> Optional[str]:
        path = EARLY / rel
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    unresolved = reresolve_decl_lines([landmarks, dead_ends], read_lean)
    if unresolved:
        sys.exit("ERROR: ledger declarations not found in the Lean source:\n  " + "\n  ".join(unresolved))

    ledger = {
        "corpus": {
            "name": "PhysProof-early",
            "status": f"Archived Exhibition Corpus (Sessions 1–{final_session:,})",
            "lean_toolchain": f"Lean {tm.group(1)} + Mathlib",
            "public_lean_repo": "https://github.com/mischa-thisness/PhysProof",
            "final_session": final_session,
            "snapshot_date": snapshot_date,
        },
        "headline": {
            "modules": len(require(import_graph, "modules", IG)),
            "import_edges": len(require(import_graph, "edges", IG)),
            "declarations_scanned": scanned,
            "declarations_pure": pure,
            "declarations_impure": require(axiom_census, "impure_count", AX),
            "purity_pct": round(100.0 * pure / max(1, scanned), 2),
            "sessions": final_session,
            "papers_legacy": archive_count,
            "papers_flagship": flagship_count,
            "atlas_nodes": require(atlas_counts, "nodes", "the Atlas manifest"),
            "atlas_edges": require(atlas_counts, "edges", "the Atlas manifest"),
        },
        "epistemic": {
            "done_total": require(proof_kind, "proof_form_headline_done", PK),
            "genuine": require(pk_counts, "genuine", PK + " counts"),
            "axiom_discharged": require(pk_counts, "axiom_discharged", PK + " counts"),
            "specified": require(pk_counts, "specified", PK + " counts"),
            "open_sorrys": require(sorry_stats, "open", SORRY + " stats"),
            "permanent_admissions": require(sorry_stats, "permanent", SORRY + " stats"),
            "vacuous": require(pk_counts, "vacuous", PK + " counts"),
            "inhabitation_only": require(pk_counts, "inhabitation_only", PK + " counts"),
            "sorry_transitive": require(pk_counts, "sorry_transitive", PK + " counts"),
            "axiom_carriers": len(require(axiom_census, "carriers", AX)),
            "files_audited": require(audit_stats, "files_audited", AUD + " stats"),
            "files_clean": require(audit_stats, "files_clean", AUD + " stats"),
            "integrity_avg": require(audit_stats, "integrity_avg", AUD + " stats"),
        },
        "empirical": {
            "total_experiments": require(bench_stats, "total_experiments", BENCH + " stats"),
            "pass_count": require(bench_stats, "pass_count", BENCH + " stats"),
            "fail_count": require(bench_stats, "fail_count", BENCH + " stats"),
            "unscored_count": bench_unscored,
            "pass_rate_pct": round(100.0 * require(bench_stats, "pass_rate", BENCH + " stats"), 1),
            "unique_labs": require(bench_stats, "unique_labs", BENCH + " stats"),
            "year_span": f"{require(bench_stats, 'year_min', BENCH)}–{require(bench_stats, 'year_max', BENCH)}",
            "omnibus_predictions": require(bench_stats, "omnibus.registered_predictions", BENCH + " stats"),
            "omnibus_refutations": require(bench_stats, "omnibus.registered_refutations", BENCH + " stats"),
        },
        "phases": require(sorry_stats, "phases", SORRY + " stats"),
        "subareas": require(ig_stats, "subareas", IG + " stats"),
        "landmarks": landmarks,
        "dead_ends": dead_ends,
        "honest_note": require(proof_kind, "headline_done_scope", PK),
    }
    save_json(data / "ledger.json", ledger, compact=False)

    # ── 4. Build public/data/modules-index.json + 32 sharded lean-chunks/*.json ──
    print("4. Indexing all Lean modules + sharding static Lean source chunks...")
    audit_by_file = {}
    for n in (audit_db.get("nodes") or []):
        f = (n.get("file") or "").replace("\\", "/")
        if f:
            audit_by_file[f] = n

    sorry_by_file = collections.defaultdict(list)
    for s in (sorry_db.get("sorrys") or []):
        f = (s.get("file") or "").replace("\\", "/")
        if f:
            sorry_by_file[f].append(s)

    imports_out = collections.defaultdict(list)
    imports_in = collections.defaultdict(list)
    for e in (import_graph.get("edges") or []):
        fr, to = e.get("from"), e.get("to")
        if fr and to:
            imports_out[fr].append(to)
            imports_in[to].append(fr)

    mod_totals = axiom_census.get("module_totals") or {}

    lean_root = EARLY / "PhysProof"
    modules = []
    chunks: Dict[str, Dict[str, str]] = collections.defaultdict(dict)  # shard_id -> { rel_path: source_text }
    domain_counts: "collections.Counter[str]" = collections.Counter()

    for p in sorted(lean_root.rglob("*.lean")):
        rel_sub = p.relative_to(lean_root).as_posix()
        rel_full = f"PhysProof/{rel_sub}"
        mod_name = "PhysProof." + rel_sub[:-5].replace("/", ".")
        text = p.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        hdr = parse_dashboard_header(text)
        plain = parse_plain_summary(text)
        aud = audit_by_file.get(rel_full) or {}
        s_list = sorry_by_file.get(rel_full) or []
        open_s = sum(1 for x in s_list if x.get("status") == "open")
        perm_s = sum(1 for x in s_list if x.get("status") == "permanent")
        mt = mod_totals.get(mod_name)
        if isinstance(mt, dict):
            decls_n = mt.get("scanned") or mt.get("total") or 0
            impure_n = mt.get("impure") or 0
        else:
            decls_n = len(re.findall(r"^(?:theorem|lemma|def|structure|inductive|class|axiom)\s+", text, re.M))
            impure_n = 0

        # Domain classification from folder path or @dashboard domain
        parts = rel_sub.split("/")
        top_area = parts[0] if len(parts) > 1 else "Core"
        sub_area = parts[1] if len(parts) > 2 else top_area
        domain = hdr.get("domain") or top_area.lower()
        domain_counts[top_area] += 1

        # Verdict classification
        if open_s > 0:
            verdict = "open_sorry"
        elif perm_s > 0:
            verdict = "permanent"
        elif impure_n > 0:
            verdict = "axiom_backed"
        else:
            verdict = "pure"

        shard = hashlib.sha1(rel_full.encode("utf-8")).hexdigest()[:2]
        # Collapse 256 buckets -> 32 buckets (00..31) for ideal CDN cache density (~120-250 KB/shard)
        shard_id = f"{int(shard, 16) % 32:02d}"
        chunks[shard_id][rel_full] = strip_v1_cms_headers(text)

        # Extract key declaration names for search
        decl_names = re.findall(r"^(?:theorem|lemma|def|structure|axiom)\s+([A-Za-z0-9_']+)", text, re.M)[:12]

        modules.append({
            "m": mod_name,
            "f": rel_full,
            "s": shard_id,
            "a": top_area,
            "sa": sub_area,
            "d": domain,
            "l": hdr.get("label") or aud.get("label") or parts[-1][:-5],
            "desc": (hdr.get("desc") or plain or "")[:240],
            "p": int(hdr["phase"]) if str(hdr.get("phase", "")).isdigit() else (aud.get("phase") if isinstance(aud.get("phase"), int) else None),
            "v": verdict,
            "loc": len(lines),
            "decls": decls_n,
            "impure": impure_n,
            "openS": open_s,
            "permS": perm_s,
            "int": aud.get("integrity"),
            "out": imports_out.get(mod_name, [])[:24],
            "in": imports_in.get(mod_name, [])[:24],
            "inC": len(imports_in.get(mod_name, [])),
            "outC": len(imports_out.get(mod_name, [])),
            "syms": decl_names,
        })

    # Write 32 shards + path->shard map
    path_shards = {}
    for sid, mapping in sorted(chunks.items()):
        save_json(chunks_dir / f"chunk-{sid}.json", mapping, compact=True)
        for rel_path in mapping.keys():
            path_shards[rel_path] = sid
    save_json(data / "lean-path-shards.json", path_shards, compact=True)
    save_json(
        data / "modules-index.json",
        {
            "total": len(modules),
            "areas": dict(domain_counts.most_common()),
            "modules": modules,
        },
        compact=True,
    )
    print(f"   Indexed {len(modules)} Lean modules across {len(chunks)} CDN shards.")

    # ── 5. Build public/data/timeline-1062.json (Static-JSON /live Playback Scrubber) ──
    print(f"5. Building public/data/timeline-1062.json ({final_session:,}-session playback)...")
    sessions = []
    ERAS = [
        (1, 100, "era-1-genesis", "I · Genesis & First Hundred"),
        (101, 200, "era-2-overreach", "II · Overreach & Correction"),
        (201, 300, "era-3-roadmap", "III · Rewriting the Roadmap"),
        (301, 400, "era-4-operators", "IV · Unbounded Operators"),
        (401, 500, "era-5-honest-count", "V · Birth of Honest Count"),
        (501, 600, "era-6-walls", "VI · Learning to Wait at Walls"),
        (601, 700, "era-7-lucidity", "VII · Self-Audit & Lucidity"),
        (701, 800, "era-8-in-house", "VIII · Building In-House"),
        (801, final_session, "era-9-synthesis", "IX · Multi-Agent Synthesis & Archival"),
    ]

    def era_for(n: int) -> Tuple[str, str]:
        for lo, hi, slug, title in ERAS:
            if lo <= n <= hi:
                return slug, title
        return "era-9-synthesis", "IX · Multi-Agent Synthesis & Archival"

    # Parse session titles/dates/excerpts cleanly
    for num in sorted(session_files.keys()):
        sp = session_files[num]
        raw = sp.read_text(encoding="utf-8", errors="replace")
        head_lines = raw.splitlines()[:25]
        title = ""
        date = ""
        summary = ""
        for ln in head_lines:
            s = ln.strip()
            if not title and s.startswith("#"):
                title = re.sub(r"^#+\s*", "", s)[:140]
            if not date:
                dm = re.search(r"(202[56]-\d{2}-\d{2})", s)
                if dm:
                    date = dm.group(1)
        # Extract first meaningful non-heading paragraph line
        for ln in raw.splitlines()[1:40]:
            s = ln.strip()
            if not s or s.startswith("#") or s.startswith("---") or s.startswith("|") or s.startswith("```"):
                continue
            if len(s) > 28:
                summary = re.sub(r"[*_`]+", "", s)[:200]
                break
        eslug, etitle = era_for(num)
        sessions.append({
            "n": num,
            "d": date,
            "t": clean_prose(title) if title else f"Session {num}",
            "s": clean_prose(summary),
            "era": eslug,
        })

    # Key curated milestones; the final one quotes the ledger built above.
    hl, ep = ledger["headline"], ledger["epistemic"]
    milestones = [
        {"n": 1, "label": "Session 1 · First Lean 4 Formalization", "tag": "genesis", "note": "Project opens on Wheeler's It from Bit and Yang-Mills foundations."},
        {"n": 100, "label": "Session 100 · Fun-100-Done", "tag": "milestone", "note": "First hundred proofs closed; foundational algebra and QFT scaffolding online."},
        {"n": 200, "label": "Session 200 · Crazy-200-Done", "tag": "audit", "note": "Overreach audit catches weakened statements; typed-sorry discipline hardens."},
        {"n": 300, "label": "Session 300 · Curious-300-Done", "tag": "roadmap", "note": "AWARENESS A1–A4 formalization begins; Sheaf of Sorries enters the roadmap."},
        {"n": 400, "label": "Session 400 · Deep-400-Done", "tag": "physics", "note": "Deep dive into unbounded self-adjoint operators and Stone's theorem."},
        {"n": 500, "label": "Session 500 · Honest-500-Done", "tag": "epistemic", "note": "Six-bucket Honest Count framework lands; trust-weighted graph allowed to go down."},
        {"n": 600, "label": "Session 600 · Patient-600-Done", "tag": "wall", "note": "Confronting genuine mathematical walls instead of smuggling axioms."},
        {"n": 700, "label": "Session 700 · Lucid-700-Done", "tag": "audit", "note": "Čech set-cohomology H¹/H² non-triviality witnesses close axiom schemas."},
        {"n": 800, "label": "Session 800 · Building-800-Done", "tag": "milestone", "note": "In-house constructive machinery; kernel-refuted dyadic Borel dead end recorded."},
        {"n": 914, "label": "Session 914 · Stone Correspondence", "tag": "landmark", "note": "Unconditional Stone theorem & native Borel evolution replace supplied witnesses."},
        {"n": final_session, "label": f"Session {final_session:,} · Final Verified Snapshot", "tag": "archive",
         "note": f"{hl['modules']:,} modules, {hl['declarations_scanned']:,} scanned declarations ({hl['purity_pct']}% pure), "
                 f"{ep['done_total']} done, {ep['open_sorrys']} open sorrys, {ep['permanent_admissions']} permanent admissions."},
    ]

    # Growth curve: each sampled commit is placed on the session it was taken during (by date).
    curve = place_curve(require(growth, "samples", ".growth-history.json"), sessions)

    # Sample key activity events for the live feed log
    feed_events = []
    for ev in recent_events[-120:]:
        feed_events.append({
            "ts": ev.get("timestamp", ""),
            "type": ev.get("type", "event"),
            "target": ev.get("target", ""),
            "msg": clean_prose(ev.get("message") or "")[:180],
            "session": ev.get("session_id"),
        })

    save_json(
        data / "timeline-1062.json",
        {
            "maxSession": final_session,
            "eras": [{"lo": lo, "hi": hi, "slug": sl, "title": ti} for lo, hi, sl, ti in ERAS],
            "milestones": milestones,
            "curve": curve,
            "sessions": sessions,
            "events": feed_events,
        },
        compact=True,
    )
    print(f"   Timeline built: {len(sessions)} session logs, {len(curve)} growth points, {len(feed_events)} recent events.")

    # ── 6. Build public/data/papers-archive.json (all legacy Papers/) ──
    print(f"6. Indexing all {archive_count} legacy Papers/ into public/data/papers-archive.json...")
    FLAGSHIP_MAP = {
        "awareness": "participatory-proof",
        "yang-mills": "yang-mills-frontier",
        "proof-indigestion": "proof-indigestion",
        "extractable-fraction": "extractable-fraction",
        "p-vs-np": "polynomial-haystack",
        "language-of-thought": "executable-alphabet",
        "validation-as-proof": "validation-as-proof",
        "in-verse-elephant": "it-from-bit",
    }
    archive_papers = []
    for d in paper_dirs:
        slug = d.name
        pm = paper_manifests.get(slug) or {}
        title, excerpt = paper_title_excerpt(d, pm)
        exts = sorted({f.suffix.lstrip(".") for f in d.rglob("*") if f.is_file() and f.suffix})
        def count_or_int(val: Any) -> int:
            if isinstance(val, int):
                return val
            if isinstance(val, (list, dict)):
                return len(val)
            return 0

        archive_papers.append({
            "slug": slug,
            "title": clean_prose(title),
            "excerpt": excerpt,
            "flagshipSlug": FLAGSHIP_MAP.get(slug),
            "anchors": count_or_int(pm.get("anchor_modules")),
            "closure": count_or_int(pm.get("closure_modules")),
            "axioms": pm.get("axiom_count_sum"),
            "sorrys": pm.get("sorry_count_sum"),
            "formats": exts[:8],
        })

    save_json(data / "papers-archive.json", {"total": len(archive_papers), "papers": archive_papers}, compact=False)
    print(f"   Indexed {len(archive_papers)} legacy papers.")

    # ── 7. public/data/provenance.json: which corpus revision and inputs produced this tree ──
    inputs["PhysProof/**/*.lean"] = sha256_tree(lean_root, "*.lean")
    inputs["JOURNAL/session-*.md"] = sha256_tree(EARLY / "JOURNAL", "session-*.md")
    inputs["Papers/**"] = sha256_tree(EARLY / "Papers", "*")
    save_json(data / "provenance.json", {
        "extractor": "scripts/extract-early.py",
        "extractor_version": EXTRACTOR_VERSION,
        "extractor_sha256": sha256_file(pathlib.Path(__file__).resolve()),
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "corpus": {"name": "PhysProof-early", "head_commit": corpus_commit, "head_date": corpus_date,
                   "inputs_commit": inputs_commit, "inputs_date": inputs_date, "inputs_dirty": inputs_dirty,
                   "snapshot_date": snapshot_date, "lean_toolchain": toolchain},
        "atlas_source": atlas_source,
        "state_source": state_source,
        "inputs": dict(sorted(inputs.items())),
    }, compact=False)
    return final_session, atlas_in is not None


def self_test() -> None:
    """Check the allowlist and the leak guard without touching public/ (run by CI)."""
    import tempfile

    state = {
        "sorry_db": {
            "stats": {"open": 8, "phases": {"0": {"done": 1}}},
            "sorrys": [{"name": "s", "file": "F.lean", "secret_field": "x",
                        "attempt_history": [{"session": 1, "reclassified_by": "agent-host"}]}],
            "publish": {"nonce": "0" * 32, "seat": "workstation", "git_hash_full": "f" * 40},
        },
        "audit": {"stats": {"high": 0}, "auto_checks": {"x": 1}},
        "git_hash": "abc", "lessons": "free text", "synced_at": "2026-01-01T00:00:00Z",
        "new_upstream_field": {"hostname": "box"},
    }
    events = [{"type": "build", "message": "ok", "timestamp": "t1", "session_id": "1", "event_id": "u-1",
               "investigation_id": "i-1", "git_hash": "abc", "webhook_url": "https://hooks.invalid/x"}]
    st, ev, recent = build_static_api(state, events)
    expect_state = {
        "sorry_db": {"stats": {"open": 8, "phases": {"0": {"done": 1}}},
                     "sorrys": [{"name": "s", "file": "F.lean", "attempt_history": [{"session": 1}]}]},
        "audit": {"stats": {"high": 0}},
        "synced_at": "2026-01-01T00:00:00Z",
    }
    assert st["state"] == expect_state, st["state"]
    assert ev["events"] == [{"type": "build", "message": "ok", "timestamp": "t1", "session_id": "1"}], ev
    assert st["lastSync"] == "2026-01-01T00:00:00Z" and st["lastActivity"] == "t1" and recent == ev["events"]

    with tempfile.TemporaryDirectory() as tmp:
        ok = pathlib.Path(tmp) / "ok.json"
        save_json(ok, {"msg": "contact user@example.com about 8.8.8.8"})
        assert ok.exists()
        for bad in ({"m": "ops" + "@" + "corp-internal.invalid.org"}, {"m": "host 192.168.0." + "7"},
                    {"m": "/home/" + "someone/x"}, {"m": "gh" + "p_" + "A" * 36}):
            out = pathlib.Path(tmp) / "bad.json"
            try:
                save_json(out, bad)
            except SystemExit:
                pass
            else:
                raise AssertionError(f"save_json wrote leaking output: {bad}")
            assert not out.exists(), bad
        # Verbatim copies may use JSON/JS escapes (`\/`, `@`) that hide a match from a plain scan.
        for leaky in ('{"m": "host 10.0.0.' + '9"}', '{"p": "\\/home\\/' + 'someone\\/x"}',
                      '{"m": "ops\\u0040' + 'corp-internal.invalid.org"}'):
            src = pathlib.Path(tmp) / "src.json"
            src.write_text(leaky, encoding="utf-8")
            dst = pathlib.Path(tmp) / "copied" / "dst"
            try:
                copy_public_text(src, dst)
            except SystemExit:
                pass
            else:
                raise AssertionError(f"copy_public_text copied leaking output: {leaky}")
            assert not dst.exists(), leaky
    # Growth samples go on the session logged at their commit date, never on their index.
    def day(d: int, h: int = 0) -> int:
        return int(datetime.datetime(2026, 3, d, h, tzinfo=datetime.timezone.utc).timestamp())

    logs: List[Dict[str, Any]] = [{"n": 1, "d": "2026-03-12"}, {"n": 3, "d": "2026-03-12"}, {"n": 4, "d": ""},
            {"n": 7, "d": "2026-03-14"}, {"n": 8, "d": "2026-03-13"}, {"n": 9, "d": "2026-03-20"}]
    samples: List[Dict[str, Any]] = [{"done": 1, "ts": day(12, 0), "commit": "a" * 10}, {"done": 2, "ts": day(12, 23), "commit": "b"},
               {"done": 3, "ts": day(13), "commit": "c"}, {"done": 4, "ts": day(16), "commit": "d"},
               {"done": 5, "ts": day(16, 5), "commit": "e"}, {"done": 6, "session": 9, "ts": None, "commit": "f"}]
    placed = [(c["n"], c["done"]) for c in place_curve(samples, logs)]
    assert placed == [(1, 1), (3, 2), (3, 3), (8, 4), (8, 5), (9, 6)], placed

    # Missing inputs stop the run; nothing is substituted.
    assert require({"a": {"b": 0}}, "a.b", "x") == 0
    bad_inputs: List[Any] = [{}, {"a": {}}, {"a": {"b": None}}, {"a": 3}]
    for bad in bad_inputs:
        try:
            require(bad, "a.b", "x.json")
        except MissingInput as e:
            assert "a.b" in str(e) and "x.json" in str(e)
        else:
            raise AssertionError(f"require() accepted {bad}")

    # An incomplete Atlas build is refused before anything is written.
    with tempfile.TemporaryDirectory() as tmp:
        src = pathlib.Path(tmp)
        # Provenance digests do not depend on the checkout's line endings.
        (src / "crlf.txt").write_bytes(b"a\r\nb\r\n")
        (src / "lf.txt").write_bytes(b"a\nb\n")
        assert sha256_file(src / "crlf.txt") == sha256_file(src / "lf.txt")
        (src / "crlf.txt").unlink()
        (src / "lf.txt").unlink()
        assert find_atlas_inputs(src) is None
        man = {"hash": "abc", "counts": {"nodes": 1, "edges": 2},
               "detail": [{"shard": "d0"}, {"shard": "d1"}]}
        (src / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        (src / "atlas-abc.bin.gz").write_bytes(gzip.compress(b"PATL"))
        (src / "detail-abc-d0.json").write_text("{}", encoding="utf-8")
        try:
            find_atlas_inputs(src)
        except SystemExit as e:
            assert "detail-abc-d1.json" in str(e)
        else:
            raise AssertionError("find_atlas_inputs accepted a build with a missing detail shard")
        (src / "detail-abc-d1.json").write_text("{}", encoding="utf-8")
        found = find_atlas_inputs(src)
        assert found is not None
        got, gz, shards = found
        assert got["hash"] == "abc" and gz.name == "atlas-abc.bin.gz" and sorted(shards) == ["d0", "d1"]
    # Archive titles/excerpts: preferred file over alphabetical order, whole paragraphs, no front matter.
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp) / "demo-paper"
        d.mkdir()
        (d / "AUDIT-2026.md").write_text("# Audit notes\n\nHEAD by five agents; deltas captured in a file that is long enough.\n", encoding="utf-8")
        (d / "README.md").write_text(
            "<!-- generated -->\nMasthead line above the title that should never become the excerpt text at all.\n\n"
            "# Demo Paper — Chapter Plan (v2)\n\n**Status:** V1 · 2026-01-01\nAuthor: someone\n\n"
            "## Abstract\n\nThe first sentence of the abstract is hard-wrapped\nacross two lines and keeps going "
            "well past eighty characters.\n", encoding="utf-8")
        title, excerpt = paper_title_excerpt(d, {})
        assert title == "Demo Paper", title
        assert excerpt.startswith("The first sentence of the abstract is hard-wrapped across two lines"), excerpt
        assert paper_title_excerpt(d, {"title": "Manifest Title"})[0] == "Manifest Title"
        assert len(excerpt_from_markdown("# T\n\n" + "word " * 100)) <= 240
    # Ledger declaration lines are re-pointed at the declaration, not left on its docstring.
    lean = "/-- Proved honestly in\nthe kernel. -/\ntheorem stones (x : Nat) : True := trivial\n#check @stones\n" \
           "namespace Foo\nprivate noncomputable def bar : Nat := 0\nend Foo\n"
    refs: Dict[str, Any] = {"declaration": {"name": "PhysProof.stones", "file": "A.lean", "line": 1},
            "supporting_sources": [{"name": "PhysProof.Foo.bar", "file": "A.lean", "line": 9},
                                   {"name": "PhysProof.gone", "file": "A.lean", "line": 2}]}
    missing = reresolve_decl_lines(refs, lambda f: lean if f == "A.lean" else None)
    assert refs["declaration"]["line"] == 3 and refs["supporting_sources"][0]["line"] == 6, refs
    assert missing == ["A.lean:2 PhysProof.gone"], missing
    print("extract-early self-test PASSED (allowlist projection, leak guard, curve placement, "
          "required inputs, atlas completeness, archive excerpts, declaration lines).")


if __name__ == "__main__":
    if "--self-test" in sys.argv[1:]:
        self_test()
    elif "--reproject-api" in sys.argv[1:]:
        reproject_committed_api()
    else:
        main(check="--check" in sys.argv[1:])
