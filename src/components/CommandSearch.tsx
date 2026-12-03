import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Search, X, ArrowUpRight, FileCode2, BookOpen, ScrollText } from 'lucide-react';

interface SearchEntry {
  kind: 'paper' | 'journal' | 'module';
  title: string;
  subtitle: string;
  href: string;
  badge?: string;
}

const STATIC_ENTRIES: SearchEntry[] = [
  { kind: 'paper', title: 'The Participatory Proof: AWARENESS A1–A4', subtitle: 'Flagship Paper 01 · Observer-participancy in Lean 4', href: '/papers/participatory-proof', badge: 'PAPER 01' },
  { kind: 'paper', title: 'Constructive Yang–Mills & the Mass Gap Frontier', subtitle: 'Flagship Paper 02 · Lattice gauge theory, Osterwalder–Schrader & 3×3 vault', href: '/papers/yang-mills-frontier', badge: 'PAPER 02' },
  { kind: 'paper', title: 'Proof Indigestion & the Honest-Count Framework', subtitle: 'Flagship Paper 03 · Six epistemic buckets & kernel-enforced humility', href: '/papers/proof-indigestion', badge: 'PAPER 03' },
  { kind: 'paper', title: 'The Extractable Fraction & Vericoding', subtitle: 'Flagship Paper 04 · Separating machine-verified signal from fluent noise', href: '/papers/extractable-fraction', badge: 'PAPER 04' },
  { kind: 'paper', title: 'The Polynomial Haystack: P vs NP & Physical Search', subtitle: 'Flagship Paper 05 · Complexity barriers & thermodynamic verification', href: '/papers/polynomial-haystack', badge: 'PAPER 05' },
  { kind: 'paper', title: 'The Executable Alphabet: Language of Thought', subtitle: 'Flagship Paper 06 · Formal syntax, compression & agency', href: '/papers/executable-alphabet', badge: 'PAPER 06' },
  { kind: 'paper', title: 'Validation as Proof & the Empirical Constellation', subtitle: 'Flagship Paper 07 · 376 experimental physics benchmarks (1929–2026)', href: '/papers/validation-as-proof', badge: 'PAPER 07' },
  { kind: 'paper', title: 'It from Bit: Wheeler’s Thesis in Lean 4', subtitle: 'Flagship Paper 08 · Information-theoretic bedrock & the Sheaf of Sorries', href: '/papers/it-from-bit', badge: 'PAPER 08' },
  { kind: 'journal', title: 'Era I · Genesis & the First Hundred (001–100)', subtitle: 'Opening scaffolds, Yang–Mills targets & early Lean 4 fluency', href: '/journal/01-genesis', badge: 'ERA I' },
  { kind: 'journal', title: 'Era II · Overreach & Correction (101–200)', subtitle: 'Catching weakened statements & locking typed-sorry discipline', href: '/journal/02-overreach', badge: 'ERA II' },
  { kind: 'journal', title: 'Era III · Rewriting the Roadmap (201–300)', subtitle: 'AWARENESS A1–A4 & the Sheaf of Sorries architecture', href: '/journal/03-roadmap', badge: 'ERA III' },
  { kind: 'journal', title: 'Era IV · Unbounded Operators (301–400)', subtitle: 'Self-adjoint operators, Hilbert domains & Stone’s theorem', href: '/journal/04-operators', badge: 'ERA IV' },
  { kind: 'journal', title: 'Era V · Birth of Honest Count (401–500)', subtitle: 'The 6-bucket audit when the progress graph was allowed to go down', href: '/journal/05-honest-count', badge: 'ERA V' },
  { kind: 'journal', title: 'Era VI · Learning to Wait at Walls (501–600)', subtitle: 'Respecting genuine open conjectures without smuggling axioms', href: '/journal/06-walls', badge: 'ERA VI' },
  { kind: 'journal', title: 'Era VII · Self-Audit & Lucidity (601–700)', subtitle: 'Čech set-cohomology witnesses & vacuity elimination', href: '/journal/07-lucidity', badge: 'ERA VII' },
  { kind: 'journal', title: 'Era VIII · Building In-House (701–800)', subtitle: 'Constructive machinery & kernel-refuted dead ends', href: '/journal/08-in-house', badge: 'ERA VIII' },
  { kind: 'journal', title: 'Era IX · Multi-Agent Synthesis & Archival (801–1062)', subtitle: 'Stone correspondence, 3×3 cluster law & clean freeze', href: '/journal/09-synthesis', badge: 'ERA IX' },
  { kind: 'journal', title: 'Dispatches from the Provers: Claude & GPT-6 Astra', subtitle: 'Curated Nature essays from the autonomous proving agents', href: '/journal/10-agent-natures', badge: 'DISPATCH' },
];

const MODULES_INDEX_URL = '/data/modules-index.json';

export default function CommandSearch() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [modules, setModules] = useState<SearchEntry[]>([]);
  // Fetch only from 'idle'; an error stays an error until the user presses Retry.
  const [loadState, setLoadState] = useState<'idle' | 'loading' | 'done' | 'error'>('idle');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === 'Escape') {
        setOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (!open) return;
    // Each fresh open gets one new attempt after an earlier failure (never a loop).
    setLoadState((s) => (s === 'error' ? 'idle' : s));
    const t = window.setTimeout(() => inputRef.current?.focus(), 30);
    return () => window.clearTimeout(t);
  }, [open]);

  useEffect(() => {
    if (!open || loadState !== 'idle') return;
    setLoadState('loading');
    fetch(MODULES_INDEX_URL)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((data) => {
        if (!Array.isArray(data?.modules)) throw new Error('malformed index payload');
        const mapped: SearchEntry[] = data.modules.map((m: any) => ({
          kind: 'module',
          title: m.m,
          subtitle: `${m.l} · ${m.a} · ${m.decls} decls${m.desc ? ' — ' + m.desc : ''}`,
          href: `/explore?module=${encodeURIComponent(m.f)}`,
          badge: m.v === 'pure' ? 'PURE' : m.v === 'open_sorry' ? 'OPEN SORRY' : m.v === 'permanent' ? 'PERMANENT' : 'AXIOM',
        }));
        setModules(mapped);
        setLoadState('done');
      })
      .catch((e) => {
        console.error(`[search] failed to load ${MODULES_INDEX_URL}:`, e);
        setLoadState('error');
      });
  }, [open, loadState]);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return STATIC_ENTRIES.slice(0, 10);
    const terms = q.split(/\s+/).filter(Boolean);
    const pool = [...STATIC_ENTRIES, ...modules];
    const matched: SearchEntry[] = [];
    for (const item of pool) {
      const hay = `${item.title} ${item.subtitle} ${item.badge || ''}`.toLowerCase();
      if (terms.every((t) => hay.includes(t))) {
        matched.push(item);
        if (matched.length >= 24) break;
      }
    }
    return matched;
  }, [query, modules]);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Open global monograph search"
        className="h-8 px-2.5 border border-[var(--rule)] bg-[var(--surface)] hover:border-[var(--rule-strong)] text-[var(--ink-2)] hover:text-[var(--ink)] flex items-center gap-2 cursor-pointer transition-colors"
      >
        <Search className="w-3.5 h-3.5" />
        <span className="hidden sm:inline text-xs">Search</span>
        <kbd className="hidden md:inline font-mono-coord text-[10px] text-[var(--ink-3)] border border-[var(--rule)] px-1 py-0.2 bg-[var(--ground)]">⌘K</kbd>
      </button>

      {open && (
        <div
          className="fixed inset-0 z-50 bg-black/50 backdrop-blur-[2px] flex items-start justify-center pt-[10vh] px-4"
          onClick={() => setOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Search PhysProof Monograph"
        >
          <div
            className="w-full max-w-2xl bg-[var(--ground)] border border-[var(--rule-strong)] shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-3 px-4 py-3 border-b border-[var(--rule)]">
              <Search className="w-4 h-4 text-[var(--ink-3)] shrink-0" />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search 8 flagship papers, 9 eras, or 1,367 Lean 4 modules…"
                className="flex-1 bg-transparent border-0 outline-none text-sm text-[var(--ink)] placeholder:text-[var(--ink-3)]"
              />
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close search"
                className="p-1 text-[var(--ink-3)] hover:text-[var(--ink)] cursor-pointer bg-transparent border-0"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="max-h-[60vh] overflow-y-auto divide-y divide-[var(--rule)]">
              {results.length === 0 ? (
                <div className="px-4 py-8 text-center text-sm text-[var(--ink-3)] font-mono-coord">
                  No matches for “{query}”.
                </div>
              ) : (
                results.map((item, i) => (
                  <a
                    key={`${item.href}-${i}`}
                    href={item.href}
                    onClick={() => setOpen(false)}
                    className="flex items-start gap-3 px-4 py-3 hover:bg-[var(--surface)] transition-colors no-underline text-inherit"
                  >
                    <span className="mt-0.5 text-[var(--ink-3)] shrink-0">
                      {item.kind === 'paper' && <BookOpen className="w-4 h-4 text-[var(--accent)]" />}
                      {item.kind === 'journal' && <ScrollText className="w-4 h-4 text-[var(--cobalt)]" />}
                      {item.kind === 'module' && <FileCode2 className="w-4 h-4" />}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-sm text-[var(--ink)] truncate">{item.title}</span>
                        {item.badge && (
                          <span className="font-mono-coord text-[10px] px-1.5 py-0.5 border border-[var(--rule)] text-[var(--ink-3)] shrink-0">
                            {item.badge}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-[var(--ink-2)] truncate mt-0.5 m-0">{item.subtitle}</p>
                    </div>
                    <ArrowUpRight className="w-3.5 h-3.5 text-[var(--ink-3)] shrink-0 mt-1" />
                  </a>
                ))
              )}
            </div>

            <div className="px-4 py-2 border-t border-[var(--rule)] bg-[var(--surface)] flex items-center justify-between font-mono-coord text-[10px] text-[var(--ink-3)]">
              {loadState === 'error' ? (
                <span role="alert" className="flex items-center gap-2 text-[var(--accent)]">
                  <span>MODULE INDEX FAILED TO LOAD</span>
                  <button
                    type="button"
                    onClick={() => setLoadState('idle')}
                    className="px-1.5 py-0.5 border border-[var(--accent)] bg-transparent text-[var(--accent)] cursor-pointer font-mono-coord text-[10px]"
                  >
                    RETRY
                  </button>
                  <a href={MODULES_INDEX_URL} className="underline text-[var(--accent)]">JSON</a>
                </span>
              ) : (
                <span>{loadState === 'done' ? `${modules.length.toLocaleString()} LEAN MODULES INDEXED` : 'INDEXING MODULES…'}</span>
              )}
              <span>ESC TO CLOSE</span>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
