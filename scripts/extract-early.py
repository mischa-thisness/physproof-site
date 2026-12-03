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

    python scripts/extract-early.py                   # full extraction (needs PhysProof-early)
    python scripts/extract-early.py --reproject-api   # re-apply the allowlist to the committed
                                                      # public/api/state and public/api/events

Environment variables (all optional; portable relative defaults are used if unset):
  PHYSPROOF_SITE_DIR      Path to this physproof-site checkout (default: repo root)
  PHYSPROOF_EARLY_DIR     Path to local PhysProof-early archive (default: ../PhysProof-early)
  PHYSPROOF_KV_BACKUP_DIR Optional directory containing current-state.json backup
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
import sys

SITE = pathlib.Path(
    os.environ.get("PHYSPROOF_SITE_DIR") or pathlib.Path(__file__).resolve().parent.parent
).resolve()
EARLY = pathlib.Path(
    os.environ.get("PHYSPROOF_EARLY_DIR") or (SITE.parent / "PhysProof-early")
).resolve()
_kv_env = os.environ.get("PHYSPROOF_KV_BACKUP_DIR", "").strip()
KV_BACKUP = pathlib.Path(_kv_env).resolve() if _kv_env else None

DATA_DIR = SITE / "public" / "data"
CHUNKS_DIR = DATA_DIR / "lean-chunks"
API_DIR = SITE / "public" / "api"
ATLAS_SRC = DATA_DIR / "atlas"

DATA_DIR.mkdir(parents=True, exist_ok=True)
CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
(API_DIR / "atlas" / "manifest").mkdir(parents=True, exist_ok=True)
(API_DIR / "atlas" / "bin").mkdir(parents=True, exist_ok=True)
(SITE / "public" / "fonts").mkdir(parents=True, exist_ok=True)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8", errors="replace"))


def _load_privacy_scan():
    spec = importlib.util.spec_from_file_location("privacy_scan", pathlib.Path(__file__).resolve().parent / "privacy-scan.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PRIVACY = _load_privacy_scan()


def refuse_leaks(path, txt):
    """Exit instead of publishing text that the CI privacy scan would reject."""
    leaks = PRIVACY.find_leaks(txt)
    if leaks:
        rel = path.relative_to(SITE).as_posix() if path.is_relative_to(SITE) else path.name
        for label, sample in leaks[:20]:
            print(f"ERROR: {rel}: {label}: {sample}", file=sys.stderr)
        sys.exit(f"Refusing to write {rel}: {len(leaks)} PII/secret match(es). Fix the source or the projection.")


def save_json(path, obj, compact=True):
    if compact:
        txt = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    else:
        txt = json.dumps(obj, ensure_ascii=False, indent=2)
    # Everything written here is published. Refuse output that the CI privacy scan would
    # reject (e-mails, home paths, private IPs, credential formats) instead of writing it.
    refuse_leaks(path, txt)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(txt, encoding="utf-8")


def copy_public_text(src, dst):
    """shutil.copy2 for verbatim-published text (JSON) files, with the same leak guard as save_json."""
    refuse_leaks(dst, src.read_text(encoding="utf-8", errors="ignore"))
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def parse_dashboard_header(text):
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


def parse_plain_summary(text):
    m = re.search(r"/-\s*PLAIN\s*\n(.*?)\n(?:confidence:|<svg|-/)", text, re.S)
    if not m:
        return ""
    s = re.sub(r"\s+", " ", m.group(1)).strip()
    return s[:320]


def clean_prose(text):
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


def strip_v1_cms_headers(text):
    """For clean reading in the Static Lean Drawer, keep the mathematical source intact
    while noting whether v1 headers existed; return full source so line numbers match."""
    return text


def sanitize_state_obj(obj):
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


def _fields(*names, **nested):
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


def project(obj, spec):
    """Rebuild obj from the keys named in spec, keeping the source key order."""
    if spec == KEEP:
        return obj
    if isinstance(spec, list):
        return [project(x, spec[0]) for x in obj] if isinstance(obj, list) else []
    if not isinstance(obj, dict):
        return {}
    return {k: project(v, spec[k]) for k, v in obj.items() if k in spec}


def public_event(ev):
    ev2 = project(ev, EVENT_SPEC)
    if isinstance(ev2.get("message"), str) and "<svg" in ev2["message"].lower():
        ev2["message"] = clean_prose(ev2["message"])
    return ev2


def build_static_api(cur_state, raw_events):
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


def place_curve(raw_samples, sessions):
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


def reproject_committed_api():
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


def main():
    if not EARLY.exists():
        print(
            f"ERROR: PhysProof-early archive not found at {EARLY}.\n"
            "Set PHYSPROOF_EARLY_DIR=/path/to/PhysProof-early to re-extract static data.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"1. Loading authoritative JSON datasets from {EARLY.name} (read-only)...")
    proof_kind = load_json(EARLY / ".proof-kind-summary.json")
    sorry_db = load_json(EARLY / ".sorry-db")
    audit_db = load_json(EARLY / ".audit-db")
    growth = load_json(EARLY / ".growth-history.json")
    import_graph = load_json(EARLY / ".module-import-graph.json")
    axiom_census = load_json(EARLY / ".axiom-closure-census.json")
    paper_manifests = load_json(EARLY / ".paper-manifests.json")
    progress_ev = load_json(EARLY / "data" / "progress-evidence.json")
    benchmark = load_json(EARLY / "data" / "experiment-benchmark.json")
    continuity = load_json(EARLY / ".session-continuity.json")

    # ── Copy self-hosted fonts ──
    fonts_src = EARLY / "dashboard" / "src" / "fonts"
    for wf in fonts_src.glob("*.woff2"):
        shutil.copy2(wf, SITE / "public" / "fonts" / wf.name)

    # ── 2. Wire Atlas v2 static CDN files under /api/atlas/* ──
    print("2. Preparing static /api/atlas/* CDN assets (zero KV)...")
    manifest_src = ATLAS_SRC / "manifest.json"
    manifest_dst = API_DIR / "atlas" / "manifest" / "v2"
    atlas_counts = {}
    if manifest_src.exists():
        manifest = load_json(manifest_src)
        h = manifest["hash"]
        atlas_counts = manifest.get("counts", {})
        save_json(manifest_dst, manifest, compact=True)
        # Decompress .gz PATL binary so Cloudflare Pages serves raw PATL. Cloudflare only
        # compresses it over the wire because public/_headers labels /api/atlas/bin/* with a
        # compressible Content-Type (application/x-protobuf, not application/octet-stream).
        gz_path = ATLAS_SRC / f"bin-{h}.gz"
        if gz_path.exists():
            raw_bin = gzip.decompress(gz_path.read_bytes())
            (API_DIR / "atlas" / "bin" / h).write_bytes(raw_bin)
            print(f"   Decompressed PATL bin: {len(raw_bin):,} bytes -> /api/atlas/bin/{h}")
        det_dir = API_DIR / "atlas" / "detail" / h
        det_dir.mkdir(parents=True, exist_ok=True)
        for dfile in sorted(ATLAS_SRC.glob(f"detail-{h}-d*.json")):
            shard = dfile.stem.split("-")[-1]  # d0..d12
            copy_public_text(dfile, det_dir / shard)
        # Clean up duplicate gz/json copies inside public/data/atlas so Pages deploys lean
        shutil.rmtree(ATLAS_SRC, ignore_errors=True)
    elif manifest_dst.exists():
        manifest = load_json(manifest_dst)
        atlas_counts = manifest.get("counts", {})
        print(f"   Reusing existing static /api/atlas/manifest/v2 (hash {manifest.get('hash')})")

    # Static /api/unified-validation, /api/state, /api/intelligence, /api/events for Atlas & Argon
    uv_src = EARLY / "dashboard" / "src" / "data" / "unified-validation.json"
    if uv_src.exists():
        copy_public_text(uv_src, API_DIR / "unified-validation")

    cur_state = (
        load_json(KV_BACKUP / "current-state.json")
        if KV_BACKUP is not None and (KV_BACKUP / "current-state.json").exists()
        else {}
    )
    static_state, events_payload, recent_events = build_static_api(cur_state, (continuity.get("events") or [])[-200:])
    save_json(API_DIR / "state", static_state, compact=True)
    save_json(API_DIR / "events", events_payload, compact=True)
    save_json(
        API_DIR / "intelligence",
        {
            "proof_kind": {"counts": proof_kind.get("counts"), "headline_done": proof_kind.get("proof_form_headline_done")},
            "experiment_benchmark": {"stats": benchmark.get("stats")},
            "axioms": list((axiom_census.get("carriers") or {}).keys()),
            "audit": audit_db.get("stats"),
        },
        compact=True,
    )

    # ── 3. Build public/data/ledger.json ──
    print("3. Building public/data/ledger.json...")
    pk_counts = proof_kind.get("counts") or {}
    sorry_stats = sorry_db.get("stats") or {}
    audit_stats = audit_db.get("stats") or {}
    bench_stats = benchmark.get("stats") or {}
    ig_stats = import_graph.get("stats") or {}

    ledger = {
        "corpus": {
            "name": "PhysProof-early",
            "status": "Archived Exhibition Corpus (Sessions 1–1,062)",
            "lean_toolchain": "Lean 4.36.0-rc2 + Mathlib",
            "public_lean_repo": "https://github.com/mischa-thisness/PhysProof",
            "final_session": 1062,
            "snapshot_date": "2026-11-19",
        },
        "headline": {
            "modules": len(import_graph.get("modules") or []),
            "import_edges": len(import_graph.get("edges") or []),
            "declarations_scanned": axiom_census.get("scanned", 79627),
            "declarations_pure": axiom_census.get("pure", 79004),
            "declarations_impure": axiom_census.get("impure_count", 623),
            "purity_pct": round(100.0 * axiom_census.get("pure", 79004) / max(1, axiom_census.get("scanned", 79627)), 2),
            "sessions": 1062,
            "papers_legacy": 30,
            "papers_flagship": 8,
            "atlas_nodes": atlas_counts.get("nodes", 42334),
            "atlas_edges": atlas_counts.get("edges", 177746),
        },
        "epistemic": {
            "done_total": proof_kind.get("proof_form_headline_done", 650),
            "genuine": pk_counts.get("genuine", 570),
            "axiom_discharged": pk_counts.get("axiom_discharged", 58),
            "specified": pk_counts.get("specified", 22),
            "open_sorrys": sorry_stats.get("open", 8),
            "permanent_admissions": sorry_stats.get("permanent", 32),
            "vacuous": pk_counts.get("vacuous", 3),
            "inhabitation_only": pk_counts.get("inhabitation_only", 7),
            "sorry_transitive": pk_counts.get("sorry_transitive", 7),
            "axiom_carriers": len(axiom_census.get("carriers") or {}),
            "files_audited": audit_stats.get("files_audited", 1301),
            "files_clean": audit_stats.get("files_clean", 1287),
            "integrity_avg": audit_stats.get("integrity_avg", 98),
        },
        "empirical": {
            "total_experiments": bench_stats.get("total_experiments", 376),
            "pass_count": bench_stats.get("pass_count", 368),
            "fail_count": bench_stats.get("fail_count", 7),
            "pass_rate_pct": round(100.0 * bench_stats.get("pass_rate", 0.9787), 1),
            "unique_labs": bench_stats.get("unique_labs", 205),
            "year_span": f"{bench_stats.get('year_min', 1929)}–{bench_stats.get('year_max', 2026)}",
            "omnibus_predictions": (bench_stats.get("omnibus") or {}).get("registered_predictions", 258),
            "omnibus_refutations": (bench_stats.get("omnibus") or {}).get("registered_refutations", 93),
        },
        "phases": sorry_stats.get("phases") or {},
        "subareas": ig_stats.get("subareas") or {},
        "landmarks": progress_ev.get("landmarks") or [],
        "dead_ends": progress_ev.get("dead_ends") or [],
        "honest_note": proof_kind.get("headline_done_scope", ""),
    }
    save_json(DATA_DIR / "ledger.json", ledger, compact=False)

    # ── 4. Build public/data/modules-index.json + 32 sharded lean-chunks/*.json ──
    print("4. Indexing all 1,367 Lean modules + sharding static Lean source chunks...")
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
    chunks = collections.defaultdict(dict)  # shard_id -> { rel_path: source_text }
    domain_counts = collections.Counter()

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
        save_json(CHUNKS_DIR / f"chunk-{sid}.json", mapping, compact=True)
        for rel_path in mapping.keys():
            path_shards[rel_path] = sid
    save_json(DATA_DIR / "lean-path-shards.json", path_shards, compact=True)
    save_json(
        DATA_DIR / "modules-index.json",
        {
            "total": len(modules),
            "areas": dict(domain_counts.most_common()),
            "modules": modules,
        },
        compact=True,
    )
    print(f"   Indexed {len(modules)} Lean modules across {len(chunks)} CDN shards.")

    # ── 5. Build public/data/timeline-1062.json (Static-JSON /live Playback Scrubber) ──
    print("5. Building public/data/timeline-1062.json (1,062-session playback)...")
    jdir = EARLY / "JOURNAL"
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
        (801, 1062, "era-9-synthesis", "IX · Multi-Agent Synthesis & Archival"),
    ]

    def era_for(n):
        for lo, hi, slug, title in ERAS:
            if lo <= n <= hi:
                return slug, title
        return "era-9-synthesis", "IX · Multi-Agent Synthesis & Archival"

    session_files = {}
    for sp in jdir.glob("session-*.md"):
        m = re.match(r"session-(\d+)\.md$", sp.name)
        if m:
            session_files[int(m.group(1))] = sp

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

    # Key curated milestones across 1..1062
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
        {"n": 1062, "label": "Session 1,062 · Final Verified Snapshot", "tag": "archive", "note": "1,367 modules, 79,627 scanned declarations (99.22% pure), 650 done, 8 open sorrys, 32 permanent admissions."},
    ]

    # Growth curve: each sampled commit is placed on the session it was taken during (by date).
    curve = place_curve(growth.get("samples") or [], sessions)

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
        DATA_DIR / "timeline-1062.json",
        {
            "maxSession": 1062,
            "eras": [{"lo": lo, "hi": hi, "slug": sl, "title": ti} for lo, hi, sl, ti in ERAS],
            "milestones": milestones,
            "curve": curve,
            "sessions": sessions,
            "events": feed_events,
        },
        compact=True,
    )
    print(f"   Timeline built: {len(sessions)} session logs, {len(curve)} growth points, {len(feed_events)} recent events.")

    # ── 6. Build public/data/papers-archive.json (all 30 legacy Papers/) ──
    print("6. Indexing all 30 legacy Papers/ into public/data/papers-archive.json...")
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
    pdir = EARLY / "Papers"
    for d in sorted(pdir.iterdir()):
        if not d.is_dir():
            continue
        slug = d.name
        pm = paper_manifests.get(slug) or {}
        # Try finding title & excerpt from markdown
        title = pm.get("title") or slug.replace("-", " ").title()
        excerpt = ""
        md_files = sorted(d.glob("*.md"))
        for mf in md_files:
            if mf.name.lower() in ("paper.md", "index.md", "main.md", "readme.md") or not excerpt:
                txt = mf.read_text(encoding="utf-8", errors="replace")
                for ln in txt.splitlines()[:12]:
                    if ln.strip().startswith("# "):
                        title = ln.strip()[2:].strip()
                        break
                for ln in txt.splitlines()[1:45]:
                    s = ln.strip()
                    if len(s) > 45 and not s.startswith(("#", ">", "|", "-", "*", "```", "<", "!", "---")):
                        excerpt = re.sub(r"[*_`]+", "", s)[:240]
                        break
                if excerpt:
                    break
        exts = sorted({f.suffix.lstrip(".") for f in d.rglob("*") if f.is_file() and f.suffix})
        def count_or_int(val):
            if isinstance(val, int):
                return val
            if isinstance(val, (list, dict)):
                return len(val)
            return 0

        archive_papers.append({
            "slug": slug,
            "title": clean_prose(title),
            "excerpt": clean_prose(excerpt)[:240],
            "flagshipSlug": FLAGSHIP_MAP.get(slug),
            "anchors": count_or_int(pm.get("anchor_modules")),
            "closure": count_or_int(pm.get("closure_modules")),
            "axioms": pm.get("axiom_count_sum"),
            "sorrys": pm.get("sorry_count_sum"),
            "formats": exts[:8],
        })

    save_json(DATA_DIR / "papers-archive.json", {"total": len(archive_papers), "papers": archive_papers}, compact=False)
    print(f"   Indexed {len(archive_papers)} legacy papers.")
    print("DONE!")


def self_test():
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
    day = lambda d, h=0: int(datetime.datetime(2026, 3, d, h, tzinfo=datetime.timezone.utc).timestamp())
    logs = [{"n": 1, "d": "2026-03-12"}, {"n": 3, "d": "2026-03-12"}, {"n": 4, "d": ""},
            {"n": 7, "d": "2026-03-14"}, {"n": 8, "d": "2026-03-13"}, {"n": 9, "d": "2026-03-20"}]
    samples = [{"done": 1, "ts": day(12, 0), "commit": "a" * 10}, {"done": 2, "ts": day(12, 23), "commit": "b"},
               {"done": 3, "ts": day(13), "commit": "c"}, {"done": 4, "ts": day(16), "commit": "d"},
               {"done": 5, "ts": day(16, 5), "commit": "e"}, {"done": 6, "session": 9, "ts": None, "commit": "f"}]
    placed = [(c["n"], c["done"]) for c in place_curve(samples, logs)]
    assert placed == [(1, 1), (3, 2), (3, 3), (8, 4), (8, 5), (9, 6)], placed
    print("extract-early self-test PASSED (allowlist projection, leak guard, curve placement).")


if __name__ == "__main__":
    if "--self-test" in sys.argv[1:]:
        self_test()
    elif "--reproject-api" in sys.argv[1:]:
        reproject_committed_api()
    else:
        main()
