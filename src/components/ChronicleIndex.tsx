import React, { useEffect, useMemo, useState } from 'react';
import { Search } from 'lucide-react';

interface SessionItem {
  n: number;
  d: string;
  t: string;
  s: string;
  era: string;
}

export default function ChronicleIndex() {
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [query, setQuery] = useState('');
  const [era, setEra] = useState('ALL');
  const [limit, setLimit] = useState(40);

  useEffect(() => {
    fetch('/data/timeline-1062.json')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.sessions) setSessions([...d.sessions].reverse());
      })
      .catch(() => {});
  }, []);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sessions.filter((s) => {
      if (era !== 'ALL' && s.era !== era) return false;
      if (!q) return true;
      return `${s.n} ${s.d} ${s.t} ${s.s}`.toLowerCase().includes(q);
    });
  }, [sessions, query, era]);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
        <div className="md:col-span-8 relative">
          <Search className="w-4 h-4 text-[var(--ink-3)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setLimit(40);
            }}
            placeholder="Search 987 archived session logs by session number, theorem, date, or keyword…"
            className="w-full h-9 pl-9 pr-3 bg-[var(--ground)] border border-[var(--rule)] text-sm text-[var(--ink)] placeholder:text-[var(--ink-3)] outline-none focus:border-[var(--accent)]"
          />
        </div>
        <div className="md:col-span-4">
          <select
            value={era}
            onChange={(e) => setEra(e.target.value)}
            aria-label="Filter sessions by era"
            className="w-full h-9 px-2.5 bg-[var(--ground)] border border-[var(--rule)] text-xs font-mono-coord text-[var(--ink)] outline-none"
          >
            <option value="ALL">All Eras ({sessions.length} logged sessions)</option>
            <option value="era-1-genesis">Era I · 001–100</option>
            <option value="era-2-overreach">Era II · 101–200</option>
            <option value="era-3-roadmap">Era III · 201–300</option>
            <option value="era-4-operators">Era IV · 301–400</option>
            <option value="era-5-honest-count">Era V · 401–500</option>
            <option value="era-6-walls">Era VI · 501–600</option>
            <option value="era-7-lucidity">Era VII · 601–700</option>
            <option value="era-8-in-house">Era VIII · 701–800</option>
            <option value="era-9-synthesis">Era IX · 801–1062</option>
          </select>
        </div>
      </div>

      <div className="border border-[var(--rule)] bg-[var(--surface-elevated)] divide-y divide-[var(--rule)]">
        {filtered.slice(0, limit).map((s) => (
          <div key={s.n} className="p-3.5 grid grid-cols-1 md:grid-cols-12 gap-2 items-baseline">
            <div className="md:col-span-2 font-mono-coord text-xs flex items-center gap-2">
              <span className="font-bold text-[var(--accent)]">s{String(s.n).padStart(4, '0')}</span>
              {s.d && <span className="text-[var(--ink-3)] text-[10px]">{s.d}</span>}
            </div>
            <div className="md:col-span-4 font-medium text-sm text-[var(--ink)]">{s.t}</div>
            <div className="md:col-span-6 text-xs text-[var(--ink-2)] leading-relaxed">{s.s}</div>
          </div>
        ))}
        {filtered.length === 0 && (
          <div className="p-8 text-center font-mono-coord text-xs text-[var(--ink-3)]">
            No archived sessions match “{query}”.
          </div>
        )}
      </div>

      {filtered.length > limit && (
        <div className="text-center">
          <button
            type="button"
            onClick={() => setLimit((n) => n + 80)}
            className="px-4 py-2 border border-[var(--rule-strong)] bg-[var(--surface-elevated)] font-mono-coord text-xs text-[var(--ink)] cursor-pointer hover:border-[var(--accent)]"
          >
            Load more sessions ({filtered.length - limit} remaining)
          </button>
        </div>
      )}
    </div>
  );
}
