import { useEffect, useMemo, useRef, useState } from 'react';
import { Search, X, ArrowUpRight, FileCode2, BookOpen, ScrollText } from 'lucide-react';
import type { SearchEntry } from '../lib/site-index';

interface Props {
  /** Paper and journal entries built from the content collections in Header.astro. */
  entries: SearchEntry[];
  /** Module count shown in the placeholder (ledger headline.modules). */
  moduleCount: number;
}

const MODULES_INDEX_URL = '/data/modules-index.json';

/** The fields of a /data/modules-index.json module record that the palette reads. */
interface IndexModule {
  m: string;
  f: string;
  a: string;
  l: string;
  desc?: string;
  decls: number;
  v: string;
}

export default function CommandSearch({ entries, moduleCount }: Props) {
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

  // Other page code (the 404 search box) opens the palette with a query by dispatching
  // `pp:search` with { query }. A request made before this island hydrated is parked on
  // window.__ppPendingSearch and picked up here.
  useEffect(() => {
    const openWith = (q: unknown) => {
      setQuery(typeof q === 'string' ? q : '');
      setOpen(true);
    };
    const onSearch = (e: Event) => openWith((e as CustomEvent<{ query?: string }>).detail?.query);
    window.addEventListener('pp:search', onSearch);
    const w = window as typeof window & { __ppPendingSearch?: string; __ppSearchReady?: boolean };
    w.__ppSearchReady = true;
    if (typeof w.__ppPendingSearch === 'string') {
      openWith(w.__ppPendingSearch);
      delete w.__ppPendingSearch;
    }
    return () => {
      window.removeEventListener('pp:search', onSearch);
      w.__ppSearchReady = false;
    };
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
        const mapped: SearchEntry[] = (data.modules as IndexModule[]).map((m) => ({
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
    if (!q) return entries.slice(0, 10);
    const terms = q.split(/\s+/).filter(Boolean);
    const pool = [...entries, ...modules];
    const matched: SearchEntry[] = [];
    for (const item of pool) {
      const hay = `${item.title} ${item.subtitle} ${item.badge || ''} ${item.keywords || ''}`.toLowerCase();
      if (terms.every((t) => hay.includes(t))) {
        matched.push(item);
        if (matched.length >= 24) break;
      }
    }
    return matched;
  }, [query, modules, entries]);

  const placeholder = useMemo(() => {
    const papers = entries.filter((e) => e.kind === 'paper').length;
    const chapters = entries.filter((e) => e.kind === 'journal').length;
    return `Search ${papers} flagship papers, ${chapters} journal chapters, or ${moduleCount.toLocaleString('en-US')} Lean 4 modules…`;
  }, [entries, moduleCount]);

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
                placeholder={placeholder}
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
