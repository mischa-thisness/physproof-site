import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Search,
  ExternalLink,
  Copy,
  Check,
  GitBranch,
  FileCode2,
  Compass,
  Box,
} from 'lucide-react';

interface ModuleEntry {
  m: string;
  f: string;
  s: string;
  a: string;
  sa: string;
  d: string;
  l: string;
  desc: string;
  p: number | null;
  v: 'pure' | 'axiom_backed' | 'open_sorry' | 'permanent';
  loc: number;
  decls: number;
  impure: number;
  openS: number;
  permS: number;
  int: number | null;
  out: string[];
  in: string[];
  inC: number;
  outC: number;
  syms: string[];
}

type SortKey = 'decls' | 'inC' | 'loc' | 'name';
const SORT_KEYS: readonly SortKey[] = ['decls', 'inC', 'loc', 'name'];

interface IndexPayload {
  total: number;
  areas: Record<string, number>;
  modules: ModuleEntry[];
}

const VERDICT_META: Record<ModuleEntry['v'], { label: string; cls: string }> = {
  pure: { label: 'Pure Kernel', cls: 'verdict-pure' },
  axiom_backed: { label: 'Axiom-Backed', cls: 'verdict-axiom' },
  open_sorry: { label: 'Open Sorry', cls: 'verdict-open' },
  permanent: { label: 'Permanent Gap', cls: 'verdict-perm' },
};

const INDEX_URL = '/data/modules-index.json';

/**
 * Resolve a `?module=` deep link: an exact file path or module name wins; otherwise a
 * suffix match on a path ('/') or module ('.') boundary is accepted only when unique.
 */
function resolveModuleParam(
  modules: ModuleEntry[],
  q: string
): { hit: ModuleEntry | null; ambiguous: boolean } {
  const exact = modules.find((x) => x.f === q || x.m === q);
  if (exact) return { hit: exact, ambiguous: false };
  const trimmed = q.replace(/^\/+/, '');
  if (!trimmed) return { hit: null, ambiguous: false };
  const suffix = modules.filter(
    (x) => x.f.endsWith('/' + trimmed) || x.m.endsWith('.' + trimmed)
  );
  if (suffix.length === 1) return { hit: suffix[0], ambiguous: false };
  return { hit: null, ambiguous: suffix.length > 1 };
}

const LEAN_KW = new Set([
  'theorem', 'lemma', 'def', 'structure', 'inductive', 'class', 'instance', 'axiom',
  'import', 'open', 'namespace', 'end', 'section', 'variable', 'universe', 'noncomputable',
  'private', 'protected', 'where', 'by', 'have', 'let', 'in', 'match', 'with', 'fun',
  'if', 'then', 'else', 'do', 'return', 'for', 'abbrev', 'opaque', 'example', 'set_option',
  'attribute', 'deriving', 'extends', 'mutual', 'partial', 'Prop', 'Type', 'Sort',
]);

function renderLeanLine(line: string): React.ReactNode {
  const trimmed = line.trim();
  if (trimmed.startsWith('--')) {
    return <span className="text-[var(--ink-3)] italic">{line}</span>;
  }
  const tokens = line.split(/(\b[A-Za-z_][A-Za-z0-9_']*\b)/g);
  return tokens.map((tok, i) => {
    if (tok === 'sorry') {
      return (
        <span key={i} className="font-bold text-[var(--accent)] bg-[var(--accent-soft)] px-0.5">
          {tok}
        </span>
      );
    }
    if (tok === 'axiom') {
      return (
        <span key={i} className="font-bold text-[var(--amber)] bg-[var(--amber-soft)] px-0.5">
          {tok}
        </span>
      );
    }
    if (LEAN_KW.has(tok)) {
      return (
        <span key={i} className="font-semibold text-[var(--cobalt)]">
          {tok}
        </span>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function LocalDependencyGraph({
  mod,
  moduleByName,
  onSelectModule,
}: {
  mod: ModuleEntry;
  moduleByName: Map<string, ModuleEntry>;
  onSelectModule: (m: ModuleEntry) => void;
}) {
  const incoming = mod.in.slice(0, 8);
  const outgoing = mod.out.slice(0, 8);
  const rows = Math.max(incoming.length, outgoing.length, 3);
  const height = Math.max(170, rows * 28 + 36);
  const cy = height / 2;

  return (
    <div className="border border-[var(--rule)] bg-[var(--surface)]/60 p-3 space-y-2">
      <div className="flex items-center justify-between font-mono-coord text-[10px] text-[var(--ink-3)] uppercase tracking-wider">
        <span>← Imported By ({mod.inC})</span>
        <span>Local Dependency Graph</span>
        <span>Imports ({mod.outC}) →</span>
      </div>
      <svg viewBox={`0 0 640 ${height}`} className="w-full h-auto block select-none">
        {/* Incoming edges & nodes */}
        {incoming.map((name, i) => {
          const y = ((i + 1) / (incoming.length + 1)) * (height - 20) + 10;
          const target = moduleByName.get(name);
          const short = name.split('.').slice(-2).join('.');
          return (
            <g
              key={`in-${name}`}
              className={target ? 'cursor-pointer' : ''}
              onClick={() => target && onSelectModule(target)}
            >
              <path
                d={`M 188 ${y} C 230 ${y}, 230 ${cy}, 268 ${cy}`}
                fill="none"
                stroke="var(--rule-strong)"
                strokeWidth="1"
              />
              <rect
                x="6"
                y={y - 10}
                width="182"
                height="20"
                fill="var(--surface-elevated)"
                stroke="var(--rule)"
              />
              <text
                x="14"
                y={y + 3.5}
                fill="var(--ink-2)"
                fontSize="10"
                fontFamily="var(--font-mono)"
              >
                {short.length > 24 ? short.slice(0, 23) + '…' : short}
              </text>
            </g>
          );
        })}

        {/* Outgoing edges & nodes */}
        {outgoing.map((name, i) => {
          const y = ((i + 1) / (outgoing.length + 1)) * (height - 20) + 10;
          const target = moduleByName.get(name);
          const short = name.split('.').slice(-2).join('.');
          return (
            <g
              key={`out-${name}`}
              className={target ? 'cursor-pointer' : ''}
              onClick={() => target && onSelectModule(target)}
            >
              <path
                d={`M 372 ${cy} C 410 ${cy}, 410 ${y}, 452 ${y}`}
                fill="none"
                stroke="var(--cobalt)"
                strokeOpacity="0.45"
                strokeWidth="1"
              />
              <rect
                x="452"
                y={y - 10}
                width="182"
                height="20"
                fill="var(--surface-elevated)"
                stroke="var(--rule)"
              />
              <text
                x="460"
                y={y + 3.5}
                fill="var(--ink-2)"
                fontSize="10"
                fontFamily="var(--font-mono)"
              >
                {short.length > 24 ? short.slice(0, 23) + '…' : short}
              </text>
            </g>
          );
        })}

        {/* Center active module */}
        <rect
          x="268"
          y={cy - 18}
          width="104"
          height="36"
          fill="var(--ink)"
          stroke="var(--accent)"
          strokeWidth="1.5"
        />
        <text
          x="320"
          y={cy + 3.5}
          textAnchor="middle"
          fill="var(--ground)"
          fontSize="10"
          fontWeight="700"
          fontFamily="var(--font-mono)"
        >
          {mod.l.length > 13 ? mod.l.slice(0, 12) + '…' : mod.l}
        </text>
      </svg>
    </div>
  );
}

export default function ExplorerApp() {
  const [data, setData] = useState<IndexPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [area, setArea] = useState<string>('ALL');
  const [verdict, setVerdict] = useState<string>('ALL');
  const [sortBy, setSortBy] = useState<SortKey>('decls');
  const [limit, setLimit] = useState(80);
  const [selected, setSelected] = useState<ModuleEntry | null>(null);
  const [targetLine, setTargetLine] = useState<number | null>(null);
  const [sourceText, setSourceText] = useState<string | null>(null);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [indexAttempt, setIndexAttempt] = useState(0);
  const [sourceAttempt, setSourceAttempt] = useState(0);
  // User-driven window changes ("load earlier/next", "expand all"), tagged with the
  // module/line they were made for so a new selection falls back to the derived default.
  const [windowOverride, setWindowOverride] = useState<{ key: string; start: number; end: number } | null>(null);
  const [copied, setCopied] = useState(false);
  const chunkCache = useRef<Map<string, Record<string, string>>>(new Map());
  const sourceScrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    setError(null);
    fetch(INDEX_URL)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((payload: IndexPayload) => {
        if (!alive) return;
        if (!payload || !Array.isArray(payload.modules)) throw new Error('malformed index payload');
        setData(payload);
        // Check URL query ?module=...&line=...
        const sp = new URLSearchParams(window.location.search);
        const qMod = sp.get('module');
        const qLine = sp.get('line');
        if (qMod) {
          const { hit, ambiguous } = resolveModuleParam(payload.modules, qMod);
          if (hit) {
            setSelected(hit);
            if (qLine && /^\d+$/.test(qLine)) setTargetLine(Number(qLine));
            return;
          }
          // Several modules share that suffix: list the candidates instead of guessing.
          if (ambiguous) setQuery(qMod);
        }
        // Default initial selection: StonesTheorem or first landmark
        const def =
          payload.modules.find((x) => x.f.includes('StonesTheorem.lean')) ||
          payload.modules[0] ||
          null;
        setSelected(def);
      })
      .catch((e) => {
        if (!alive) return;
        console.error(`[explore] failed to load ${INDEX_URL}:`, e);
        setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      alive = false;
    };
  }, [indexAttempt]);

  const moduleByName = useMemo(() => {
    const map = new Map<string, ModuleEntry>();
    if (!data) return map;
    for (const m of data.modules) map.set(m.m, m);
    return map;
  }, [data]);

  // Load sharded static Lean 4 source on demand. Only successfully parsed shards are
  // cached; an HTTP or network failure becomes an error state with a retry button.
  useEffect(() => {
    setSourceError(null);
    if (!selected) {
      setSourceText(null);
      return;
    }
    let alive = true;
    const shard = selected.s;
    const filePath = selected.f;
    const cached = chunkCache.current.get(shard);
    if (cached) {
      setSourceText(cached[filePath] ?? '-- Source unavailable in static chunk');
      setSourceLoading(false);
      return;
    }
    const url = `/data/lean-chunks/chunk-${shard}.json`;
    setSourceLoading(true);
    setSourceText(null);
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((obj: Record<string, string>) => {
        if (!obj || typeof obj !== 'object') throw new Error('malformed shard payload');
        chunkCache.current.set(shard, obj);
        if (alive) {
          setSourceText(obj[filePath] ?? '-- Source unavailable in static chunk');
          setSourceLoading(false);
        }
      })
      .catch((e) => {
        console.error(`[explore] failed to load ${url}:`, e);
        if (alive) {
          setSourceText(null);
          setSourceError(`${url}: ${e instanceof Error ? e.message : String(e)}`);
          setSourceLoading(false);
        }
      });
    return () => {
      alive = false;
    };
  }, [selected, sourceAttempt]);

  const filtered = useMemo(() => {
    if (!data) return [];
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const out = data.modules.filter((m) => {
      if (area !== 'ALL' && m.a !== area) return false;
      if (verdict !== 'ALL' && m.v !== verdict) return false;
      if (terms.length > 0) {
        const hay = `${m.m} ${m.f} ${m.l} ${m.desc} ${m.syms.join(' ')}`.toLowerCase();
        if (!terms.every((t) => hay.includes(t))) return false;
      }
      return true;
    });
    out.sort((a, b) => {
      if (sortBy === 'decls') return b.decls - a.decls;
      if (sortBy === 'inC') return b.inC - a.inC;
      if (sortBy === 'loc') return b.loc - a.loc;
      return a.m.localeCompare(b.m);
    });
    return out;
  }, [data, query, area, verdict, sortBy]);

  const selectMod = (m: ModuleEntry, line: number | null = null) => {
    setSelected(m);
    setTargetLine(line);
    const url = new URL(window.location.href);
    url.searchParams.set('module', m.f);
    if (line) url.searchParams.set('line', String(line));
    else url.searchParams.delete('line');
    window.history.replaceState({}, '', url.toString());
  };

  const copySource = () => {
    if (!sourceText) return;
    navigator.clipboard?.writeText(sourceText).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    });
  };

  // Every area gets a chip (the index has 18); the chip row wraps.
  const areaChips = useMemo(() => {
    if (!data) return [];
    return Object.entries(data.areas);
  }, [data]);

  // Drop one trailing newline so the count matches the extractor's splitlines()-based `loc`.
  const lines = useMemo(
    () => (sourceText ? sourceText.replace(/\r?\n$/, '').split('\n') : []),
    [sourceText]
  );

  // Keep large Lean files (e.g. StonesTheorem.lean ~5k LOC) instant (<15ms) via windowed slice.
  // The default window is derived during render from (lines, targetLine), so the target row
  // already exists in the same commit that delivers the source text.
  const windowKey = `${selected?.f ?? ''}|${lines.length}|${targetLine ?? ''}`;
  const defaultWindow = useMemo(() => {
    const total = lines.length;
    if (total === 0) return { start: 1, end: 360 };
    if (targetLine && targetLine > 0) {
      const t = Math.min(targetLine, total);
      return { start: Math.max(1, t - 140), end: Math.min(total, t + 220) };
    }
    return { start: 1, end: Math.min(total, 360) };
  }, [lines.length, targetLine]);
  const sourceWindow =
    windowOverride && windowOverride.key === windowKey ? windowOverride : defaultWindow;
  const setSourceWindow = (
    next: { start: number; end: number } | ((w: { start: number; end: number }) => { start: number; end: number })
  ) => {
    const w = typeof next === 'function' ? next(sourceWindow) : next;
    setWindowOverride({ key: windowKey, start: w.start, end: w.end });
  };

  const visibleSlice = useMemo(() => {
    if (lines.length === 0) return [];
    const s = Math.max(1, sourceWindow.start);
    const e = Math.min(lines.length, sourceWindow.end);
    return lines.slice(s - 1, e).map((text, offset) => ({ lineNo: s + offset, text }));
  }, [lines, sourceWindow.start, sourceWindow.end]);

  // Auto-scroll to the highlighted line once its row has been rendered. Runs after the
  // commit that renders the derived window, and only when the source or target changes,
  // so "load earlier/next" does not yank the view back.
  useEffect(() => {
    if (sourceLoading || !sourceText || !targetLine) return;
    const container = sourceScrollRef.current;
    const row = document.getElementById(`lean-line-${targetLine}`);
    if (!container || !row) return;
    const cRect = container.getBoundingClientRect();
    const rRect = row.getBoundingClientRect();
    container.scrollTop += rRect.top - cRect.top - (cRect.height - rRect.height) / 2;
    // Bring the drawer itself on screen too (no-op for the container once centred).
    row.scrollIntoView({ block: 'nearest' });
  }, [sourceText, targetLine, sourceLoading]);

  return (
    <div className="space-y-6">
      {/* Unified Observatory Mode Bar */}
      <div className="border border-[var(--rule)] bg-[var(--surface-elevated)] p-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 flex-wrap">
          <a
            href="/explore"
            aria-current="page"
            className="px-3.5 py-1.5 text-xs font-mono-coord uppercase tracking-wider bg-[var(--ink)] text-[var(--ground)] no-underline flex items-center gap-1.5"
          >
            <FileCode2 className="w-3.5 h-3.5" />
            <span>01 · Index &amp; Lean Drawer</span>
          </a>
          <a
            href="/atlas"
            className="px-3.5 py-1.5 text-xs font-mono-coord uppercase tracking-wider border border-[var(--rule)] text-[var(--ink-2)] hover:text-[var(--ink)] hover:border-[var(--rule-strong)] no-underline flex items-center gap-1.5"
          >
            <Compass className="w-3.5 h-3.5" />
            <span>02 · 2D Proof Atlas (42,334)</span>
          </a>
          <a
            href="/argon"
            className="px-3.5 py-1.5 text-xs font-mono-coord uppercase tracking-wider border border-[var(--rule)] text-[var(--ink-2)] hover:text-[var(--ink)] hover:border-[var(--rule-strong)] no-underline flex items-center gap-1.5"
          >
            <Box className="w-3.5 h-3.5" />
            <span>03 · 3D Argon Cosmos</span>
          </a>
        </div>
        <div className="font-mono-coord text-[11px] text-[var(--ink-3)]">
          {data ? `${filtered.length.toLocaleString()} / ${data.total.toLocaleString()} MODULES · 32 STATIC SHARDS` : error ? 'INDEX UNAVAILABLE' : 'LOADING INDEX…'}
        </div>
      </div>

      {/* Filter & Search Bar */}
      <div className="border border-[var(--rule)] bg-[var(--surface-elevated)] p-4 space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
          <div className="md:col-span-6 relative">
            <Search className="w-4 h-4 text-[var(--ink-3)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="search"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setLimit(80);
              }}
              placeholder="Filter by module path, theorem identifier, or topic (e.g. StonesTheorem, YangMills, Awareness)…"
              className="w-full h-9 pl-9 pr-3 bg-[var(--ground)] border border-[var(--rule)] text-sm text-[var(--ink)] placeholder:text-[var(--ink-3)] outline-none focus:border-[var(--accent)]"
            />
          </div>
          <div className="md:col-span-3">
            <select
              value={verdict}
              onChange={(e) => setVerdict(e.target.value)}
              aria-label="Filter by epistemic verdict"
              className="w-full h-9 px-2.5 bg-[var(--ground)] border border-[var(--rule)] text-xs font-mono-coord text-[var(--ink)] outline-none"
            >
              <option value="ALL">All Verdicts</option>
              <option value="pure">Pure Kernel Only</option>
              <option value="axiom_backed">Axiom-Backed</option>
              <option value="open_sorry">Open Sorrys</option>
              <option value="permanent">Permanent Admissions</option>
            </select>
          </div>
          <div className="md:col-span-3">
            <select
              value={sortBy}
              onChange={(e) => {
                const next = SORT_KEYS.find((k) => k === e.target.value);
                if (next) setSortBy(next);
              }}
              aria-label="Sort modules"
              className="w-full h-9 px-2.5 bg-[var(--ground)] border border-[var(--rule)] text-xs font-mono-coord text-[var(--ink)] outline-none"
            >
              <option value="decls">Sort: Most Declarations</option>
              <option value="inC">Sort: Most Imported (Hub)</option>
              <option value="loc">Sort: Lines of Code</option>
              <option value="name">Sort: Module Path A–Z</option>
            </select>
          </div>
        </div>

        {/* Area chips */}
        <div className="flex flex-wrap gap-1.5 pt-1">
          <button
            type="button"
            onClick={() => setArea('ALL')}
            className={`px-2.5 py-1 font-mono-coord text-[11px] border cursor-pointer transition-colors ${
              area === 'ALL'
                ? 'bg-[var(--ink)] text-[var(--ground)] border-[var(--ink)]'
                : 'bg-[var(--ground)] text-[var(--ink-2)] border-[var(--rule)] hover:border-[var(--rule-strong)]'
            }`}
          >
            ALL ({data?.total ?? 1367})
          </button>
          {areaChips.map(([k, count]) => (
            <button
              key={k}
              type="button"
              onClick={() => setArea(k)}
              className={`px-2.5 py-1 font-mono-coord text-[11px] border cursor-pointer transition-colors ${
                area === k
                  ? 'bg-[var(--ink)] text-[var(--ground)] border-[var(--ink)]'
                  : 'bg-[var(--ground)] text-[var(--ink-2)] border-[var(--rule)] hover:border-[var(--rule-strong)]'
              }`}
            >
              {k} ({count})
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="p-4 border border-[var(--accent)] text-[var(--accent)] font-mono-coord text-xs flex flex-wrap items-center justify-between gap-3"
        >
          <span>
            Could not load the module index ({error}).{' '}
            <a href={INDEX_URL} className="underline text-[var(--accent)]">Open the JSON</a>
          </span>
          <button
            type="button"
            onClick={() => setIndexAttempt((n) => n + 1)}
            className="px-3 py-1 border border-[var(--accent)] bg-[var(--ground)] text-[var(--accent)] cursor-pointer"
          >
            Retry
          </button>
        </div>
      )}

      {/* Master-Detail Split Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left: Module Ledger List */}
        <div className="lg:col-span-5 border border-[var(--rule)] bg-[var(--surface-elevated)] divide-y divide-[var(--rule)] max-h-[78vh] overflow-y-auto">
          {filtered.slice(0, limit).map((m) => {
            const isSel = selected?.f === m.f;
            const vm = VERDICT_META[m.v];
            return (
              <button
                key={m.f}
                type="button"
                onClick={() => selectMod(m, null)}
                className={`w-full text-left p-3.5 border-0 cursor-pointer transition-colors block ${
                  isSel ? 'bg-[var(--surface)] border-l-2 border-l-[var(--accent)]' : 'bg-transparent hover:bg-[var(--surface)]/60'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-mono-coord text-xs font-semibold text-[var(--ink)] break-all">
                    {m.m.replace(/^PhysProof\./, '')}
                  </span>
                  <span className={`verdict-chip shrink-0 ${vm.cls}`}>{vm.label}</span>
                </div>
                {m.desc && (
                  <p className="text-xs text-[var(--ink-2)] mt-1 mb-0 line-clamp-2 leading-relaxed">
                    {m.desc}
                  </p>
                )}
                <div className="mt-2 flex items-center gap-3 font-mono-coord text-[10px] text-[var(--ink-3)]">
                  <span>{m.decls} decls</span>
                  <span>{m.loc.toLocaleString()} loc</span>
                  <span>↓{m.inC} ↑{m.outC}</span>
                  {m.openS > 0 && <span className="text-[var(--accent)]">{m.openS} open sorry</span>}
                  {m.impure > 0 && <span className="text-[var(--cobalt)]">{m.impure} impure</span>}
                </div>
              </button>
            );
          })}

          {filtered.length > limit && (
            <div className="p-3 text-center">
              <button
                type="button"
                onClick={() => setLimit((n) => n + 120)}
                className="px-4 py-1.5 font-mono-coord text-xs border border-[var(--rule-strong)] bg-[var(--ground)] text-[var(--ink)] cursor-pointer hover:border-[var(--accent)]"
              >
                Show more ({filtered.length - limit} remaining)
              </button>
            </div>
          )}
        </div>

        {/* Right: Built-in Static Lean Source Drawer & Dependency Inspector */}
        <div className="lg:col-span-7 border border-[var(--rule)] bg-[var(--surface-elevated)] overflow-hidden">
          {!selected ? (
            <div className="p-10 text-center text-sm text-[var(--ink-3)] font-mono-coord">
              Select any Lean 4 module on the left to inspect its dependency graph and source code.
            </div>
          ) : (
            <div className="divide-y divide-[var(--rule)]">
              {/* Inspector Header */}
              <div className="p-5 space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="swiss-kicker">{selected.a} / {selected.sa}</span>
                      <span className={`verdict-chip ${VERDICT_META[selected.v].cls}`}>
                        {VERDICT_META[selected.v].label}
                      </span>
                      {selected.int != null && (
                        <span className="font-mono-coord text-[10px] text-[var(--ink-3)] border border-[var(--rule)] px-1.5 py-0.5">
                          AUDIT {selected.int}/100
                        </span>
                      )}
                    </div>
                    <h2 className="font-mono-coord text-sm md:text-base font-bold text-[var(--ink)] m-0 break-all">
                      {selected.f}
                    </h2>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={copySource}
                      className="h-8 px-2.5 border border-[var(--rule)] bg-[var(--ground)] hover:border-[var(--rule-strong)] text-xs font-mono-coord text-[var(--ink-2)] flex items-center gap-1.5 cursor-pointer"
                    >
                      {copied ? <Check className="w-3.5 h-3.5 text-[var(--emerald)]" /> : <Copy className="w-3.5 h-3.5" />}
                      <span>{copied ? 'Copied' : 'Copy'}</span>
                    </button>
                    <a
                      href={`https://github.com/mischa-thisness/PhysProof/blob/main/${selected.f}${targetLine ? '#L' + targetLine : ''}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="h-8 px-2.5 border border-[var(--rule)] bg-[var(--ground)] hover:border-[var(--cobalt)] text-xs font-mono-coord text-[var(--cobalt)] no-underline flex items-center gap-1.5"
                    >
                      <span>GitHub</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  </div>
                </div>

                {selected.desc && (
                  <p className="text-sm text-[var(--ink-2)] m-0 leading-relaxed">{selected.desc}</p>
                )}

                {/* Key metadata bar */}
                <div className="flex flex-wrap gap-4 pt-1 font-mono-coord text-[11px] text-[var(--ink-3)]">
                  <span>LINES: <strong className="text-[var(--ink)]">{selected.loc.toLocaleString()}</strong></span>
                  <span>DECLS: <strong className="text-[var(--ink)]">{selected.decls}</strong></span>
                  <span>IMPURE: <strong className="text-[var(--ink)]">{selected.impure}</strong></span>
                  <span>OPEN SORRYS: <strong className={selected.openS > 0 ? 'text-[var(--accent)]' : 'text-[var(--ink)]'}>{selected.openS}</strong></span>
                  <span>SHARD: <strong className="text-[var(--ink)]">chunk-{selected.s}.json</strong></span>
                </div>

                {/* Key Symbols */}
                {selected.syms.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {selected.syms.slice(0, 8).map((sym) => (
                      <span
                        key={sym}
                        className="font-mono-coord text-[10px] px-1.5 py-0.5 bg-[var(--surface)] border border-[var(--rule)] text-[var(--ink-2)]"
                      >
                        {sym}
                      </span>
                    ))}
                  </div>
                )}

                {/* Local Dependency Neighborhood SVG */}
                <LocalDependencyGraph
                  mod={selected}
                  moduleByName={moduleByName}
                  onSelectModule={(next) => selectMod(next, null)}
                />
              </div>

              {/* Static Lean 4 Source Code Drawer */}
              <div className="bg-[var(--ground)]">
                <div className="px-4 py-2 border-b border-[var(--rule)] bg-[var(--surface)] flex items-center justify-between font-mono-coord text-[11px] text-[var(--ink-3)]">
                  <span className="flex items-center gap-1.5">
                    <GitBranch className="w-3.5 h-3.5" />
                    <span>STATIC LEAN 4 SOURCE SNAPSHOT ({lines.length.toLocaleString()} LINES)</span>
                  </span>
                  {targetLine && (
                    <span className="text-[var(--accent)]">JUMPED TO LINE {targetLine}</span>
                  )}
                </div>

                <div ref={sourceScrollRef} className="max-h-[54vh] overflow-auto font-mono-coord text-xs leading-relaxed">
                  {sourceLoading ? (
                    <div className="p-8 text-center text-[var(--ink-3)]">Loading shard chunk-{selected.s}.json…</div>
                  ) : sourceError ? (
                    <div role="alert" className="p-8 text-center space-y-3">
                      <p className="m-0 text-[var(--accent)]">Could not load the Lean source shard ({sourceError}).</p>
                      <button
                        type="button"
                        onClick={() => setSourceAttempt((n) => n + 1)}
                        className="px-3 py-1 border border-[var(--rule-strong)] bg-[var(--ground)] text-[var(--ink)] cursor-pointer"
                      >
                        Retry
                      </button>
                    </div>
                  ) : (
                    <>
                      {sourceWindow.start > 1 && (
                        <div className="px-3 py-2 border-b border-[var(--rule)] bg-[var(--surface)]/70 flex items-center justify-between text-[11px]">
                          <span className="text-[var(--ink-3)]">
                            Showing lines {sourceWindow.start.toLocaleString()}–{Math.min(lines.length, sourceWindow.end).toLocaleString()} of {lines.length.toLocaleString()}
                          </span>
                          <div className="flex gap-2">
                            <button
                              type="button"
                              onClick={() => setSourceWindow((w) => ({ ...w, start: Math.max(1, w.start - 400) }))}
                              className="px-2 py-0.5 border border-[var(--rule-strong)] bg-[var(--ground)] text-[var(--ink)] cursor-pointer"
                            >
                              ↑ Load earlier 400 lines
                            </button>
                            <button
                              type="button"
                              onClick={() => setSourceWindow({ start: 1, end: Math.min(lines.length, 400) })}
                              className="px-2 py-0.5 border border-[var(--rule)] bg-[var(--ground)] text-[var(--ink-2)] cursor-pointer"
                            >
                              Jump to top
                            </button>
                          </div>
                        </div>
                      )}
                      <table className="w-full border-collapse">
                        <tbody>
                          {visibleSlice.map(({ lineNo, text }) => {
                            const isHi = targetLine === lineNo;
                            return (
                              <tr
                                key={lineNo}
                                id={`lean-line-${lineNo}`}
                                className={isHi ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--surface)]/70'}
                              >
                                <td className="select-none text-right pr-3 pl-3 py-0 text-[var(--ink-3)] border-r border-[var(--rule)] w-12 align-top">
                                  {lineNo}
                                </td>
                                <td className="pl-3 pr-4 py-0 whitespace-pre text-[var(--ink)]">
                                  {renderLeanLine(text)}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                      {sourceWindow.end < lines.length && (
                        <div className="px-3 py-2 border-t border-[var(--rule)] bg-[var(--surface)]/70 flex items-center justify-between text-[11px]">
                          <span className="text-[var(--ink-3)]">
                            {(lines.length - sourceWindow.end).toLocaleString()} more lines below
                          </span>
                          <div className="flex gap-2">
                            <button
                              type="button"
                              onClick={() => setSourceWindow((w) => ({ ...w, end: Math.min(lines.length, w.end + 400) }))}
                              className="px-2 py-0.5 border border-[var(--rule-strong)] bg-[var(--ground)] text-[var(--ink)] cursor-pointer"
                            >
                              ↓ Load next 400 lines
                            </button>
                            <button
                              type="button"
                              onClick={() => setSourceWindow({ start: 1, end: lines.length })}
                              className="px-2 py-0.5 border border-[var(--rule)] bg-[var(--ground)] text-[var(--ink-2)] cursor-pointer"
                            >
                              Expand all ({lines.length.toLocaleString()})
                            </button>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
