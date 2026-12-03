import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Play, Pause, RotateCcw, SkipForward, ArrowRight } from 'lucide-react';
import type { EraLink } from '../lib/site-index';

interface EraDef {
  lo: number;
  hi: number;
  slug: string;
  title: string;
}

interface Milestone {
  n: number;
  label: string;
  tag: string;
  note: string;
}

interface CurvePoint {
  n: number;
  done: number;
  open: number;
  nodes: number;
  ts: number | null;
  commit: string;
}

interface SessionItem {
  n: number;
  d: string;
  t: string;
  s: string;
  era: string;
}

interface FeedEvent {
  ts: string;
  type: string;
  target: string;
  msg: string;
  session: number | null;
}

interface TimelineData {
  maxSession: number;
  eras: EraDef[];
  milestones: Milestone[];
  curve: CurvePoint[];
  sessions: SessionItem[];
  events: FeedEvent[];
}

interface Props {
  /** Journal chapters with an eraSlug (built from the collection in live.astro). */
  eras: EraLink[];
}

const SPEEDS = [1, 4, 12, 30] as const;
const TIMELINE_URL = '/data/timeline-1062.json';

// Chart geometry (SVG viewBox units; module constants, so hooks need not list them)
const W = 960;
const H = 230;
const PAD = { t: 18, r: 20, b: 26, l: 46 };
const plotW = W - PAD.l - PAD.r;
const plotH = H - PAD.t - PAD.b;

export default function LiveReplayApp({ eras }: Props) {
  const [data, setData] = useState<TimelineData | null>(null);
  const [session, setSession] = useState<number>(1062);
  const [playing, setPlaying] = useState<boolean>(false);
  const [speed, setSpeed] = useState<number>(12);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const svgRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    let alive = true;
    setLoadError(null);
    fetch(TIMELINE_URL)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((d: TimelineData) => {
        if (!d || !Array.isArray(d.curve) || !Array.isArray(d.sessions)) {
          throw new Error('malformed timeline payload');
        }
        if (alive) setData(d);
      })
      .catch((e) => {
        console.error(`[live] failed to load ${TIMELINE_URL}:`, e);
        if (alive) setLoadError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      alive = false;
    };
  }, [loadAttempt]);

  useEffect(() => {
    if (!playing || !data) return;
    const ms = Math.max(25, Math.round(600 / speed));
    const step = speed >= 30 ? 4 : speed >= 12 ? 2 : 1;
    const timer = window.setInterval(() => {
      setSession((prev) => Math.min(data.maxSession, prev + step));
    }, ms);
    return () => window.clearInterval(timer);
  }, [playing, speed, data]);

  // Stop at the end of the archive (kept out of the setSession updater, which must be pure).
  useEffect(() => {
    if (playing && data && session >= data.maxSession) setPlaying(false);
  }, [playing, data, session]);

  const eraChapter = useMemo(() => new Map(eras.map((e) => [e.eraSlug, e.journalSlug])), [eras]);

  const currentEra = useMemo(() => {
    if (!data) return null;
    return data.eras.find((e) => session >= e.lo && session <= e.hi) || data.eras[data.eras.length - 1];
  }, [data, session]);

  const activeMilestone = useMemo(() => {
    if (!data) return null;
    let best = data.milestones[0];
    for (const m of data.milestones) {
      if (m.n <= session) best = m;
    }
    return best;
  }, [data, session]);

  // Interpolate metrics between the sampled commits, which the extractor places on sessions by
  // commit date (several can share a session; the latest one at or before the playhead wins).
  const metrics = useMemo(() => {
    if (!data || data.curve.length === 0) {
      return { done: 0, open: 0, nodes: 0, commit: '' };
    }
    const pts = data.curve;
    if (session < pts[0].n) return pts[0];
    let i = 0;
    while (i + 1 < pts.length && pts[i + 1].n <= session) i++;
    const a = pts[i];
    const b = pts[i + 1];
    if (!b || a.n === session) return a;
    const t = (session - a.n) / Math.max(1, b.n - a.n);
    return {
      done: Math.round(a.done + (b.done - a.done) * t),
      open: Math.round(a.open + (b.open - a.open) * t),
      nodes: Math.round(a.nodes + (b.nodes - a.nodes) * t),
      commit: t < 0.5 ? a.commit : b.commit,
    };
  }, [data, session]);

  // Session of the last sampled commit; readouts past it hold that checkpoint's values.
  const lastSampled = data && data.curve.length ? data.curve[data.curve.length - 1].n : 0;

  // Surrounding logged sessions up to current playhead
  const visibleSessions = useMemo(() => {
    if (!data) return [];
    const upTo = data.sessions.filter((s) => s.n <= session);
    return upTo.slice(-14).reverse();
  }, [data, session]);

  const chartPaths = useMemo(() => {
    if (!data || data.curve.length < 2) return null;
    const maxN = data.maxSession;
    const maxDone = Math.max(700, ...data.curve.map((c) => Math.max(c.done, c.nodes)));
    const maxOpen = Math.max(120, ...data.curve.map((c) => c.open));

    const xOf = (n: number) => PAD.l + ((n - 1) / Math.max(1, maxN - 1)) * plotW;
    const yDone = (v: number) => PAD.t + plotH - (v / maxDone) * plotH;
    const yOpen = (v: number) => PAD.t + plotH - (v / maxOpen) * plotH;

    const poly = (fn: (c: CurvePoint) => number) =>
      data.curve.map((c, idx) => `${idx === 0 ? 'M' : 'L'}${xOf(c.n).toFixed(1)},${fn(c).toFixed(1)}`).join(' ');

    return {
      donePath: poly((c) => yDone(c.done)),
      nodesPath: poly((c) => yDone(c.nodes)),
      openPath: poly((c) => yOpen(c.open)),
      xOf,
      maxDone,
    };
  }, [data]);

  const handleChartClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!svgRef.current || !data) return;
    const rect = svgRef.current.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(PAD.l, Math.min(W - PAD.r, relX));
    const frac = (clamped - PAD.l) / plotW;
    const target = Math.max(1, Math.min(data.maxSession, Math.round(1 + frac * (data.maxSession - 1))));
    setPlaying(false);
    setSession(target);
  };

  const togglePlay = () => {
    if (!data) return;
    if (!playing && session >= data.maxSession) {
      setSession(1);
    }
    setPlaying((p) => !p);
  };

  const jumpNextMilestone = () => {
    if (!data) return;
    setPlaying(false);
    const next = data.milestones.find((m) => m.n > session) || data.milestones[0];
    setSession(next.n);
  };

  if (!data && loadError) {
    return (
      <div role="alert" className="border border-[var(--accent)] p-12 text-center font-mono-coord text-xs space-y-3">
        <p className="m-0 text-[var(--accent)]">
          Could not load the static playback archive ({loadError}).{' '}
          <a href={TIMELINE_URL} className="underline text-[var(--accent)]">Open the JSON</a>
        </p>
        <button
          type="button"
          onClick={() => setLoadAttempt((n) => n + 1)}
          className="px-3 py-1 border border-[var(--rule-strong)] bg-[var(--ground)] text-[var(--ink)] cursor-pointer"
        >
          Retry
        </button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="border border-[var(--rule)] p-12 text-center font-mono-coord text-xs text-[var(--ink-3)]">
        Loading 1,062-session static playback archive…
      </div>
    );
  }

  const playheadX = chartPaths ? chartPaths.xOf(session) : PAD.l;

  return (
    <div className="space-y-8">
      {/* Live Synchronized Readout Strip */}
      <div className="grid grid-cols-2 md:grid-cols-5 border-t border-l border-[var(--rule)]">
        <div className="p-4 border-r border-b border-[var(--rule)] bg-[var(--surface-elevated)]">
          <div className="swiss-kicker">PLAYHEAD SESSION</div>
          <div className="font-mono-coord text-3xl font-bold text-[var(--accent)] mt-1">
            {String(session).padStart(4, '0')}
            <span className="text-xs font-normal text-[var(--ink-3)]"> / {data.maxSession}</span>
          </div>
        </div>
        <div className="p-4 border-r border-b border-[var(--rule)] bg-[var(--surface-elevated)]">
          <div className="swiss-kicker">CLOSED PROOFS</div>
          <div className="font-mono-coord text-3xl font-bold text-[var(--emerald)] mt-1">
            {metrics.done.toLocaleString()}
          </div>
        </div>
        <div className="p-4 border-r border-b border-[var(--rule)] bg-[var(--surface-elevated)]">
          <div className="swiss-kicker">OPEN SORRYS</div>
          <div className="font-mono-coord text-3xl font-bold text-[var(--ink)] mt-1">
            {metrics.open.toLocaleString()}
          </div>
        </div>
        <div className="p-4 border-r border-b border-[var(--rule)] bg-[var(--surface-elevated)]">
          <div className="swiss-kicker">GRAPH NODES</div>
          <div className="font-mono-coord text-3xl font-bold text-[var(--cobalt)] mt-1">
            {metrics.nodes.toLocaleString()}
          </div>
        </div>
        <div className="p-4 border-r border-b border-[var(--rule)] bg-[var(--surface-elevated)] col-span-2 md:col-span-1">
          <div className="swiss-kicker">NEAREST COMMIT</div>
          <div className="font-mono-coord text-lg font-bold text-[var(--ink-2)] mt-2">
            {metrics.commit || 'snapshot'}
          </div>
          {lastSampled > 0 && session > lastSampled && (
            <div className="font-mono-coord text-[10px] text-[var(--ink-3)] mt-1">
              last sampled commit (s{lastSampled})
            </div>
          )}
        </div>
      </div>

      {/* Transport & Scrubber Deck */}
      <div className="border border-[var(--rule)] bg-[var(--surface-elevated)] p-5 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={togglePlay}
              className="h-9 px-4 bg-[var(--ink)] text-[var(--ground)] hover:bg-[var(--accent)] hover:text-white border-0 font-mono-coord text-xs uppercase tracking-wider flex items-center gap-2 cursor-pointer transition-colors"
            >
              {playing ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              <span>{playing ? 'Pause' : session >= data.maxSession ? 'Replay 001→1062' : 'Play'}</span>
            </button>

            <button
              type="button"
              onClick={() => {
                setPlaying(false);
                setSession(1);
              }}
              title="Reset to Session 1"
              className="h-9 px-3 border border-[var(--rule)] bg-[var(--ground)] hover:border-[var(--rule-strong)] text-[var(--ink-2)] font-mono-coord text-xs flex items-center gap-1.5 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">001</span>
            </button>

            <button
              type="button"
              onClick={jumpNextMilestone}
              className="h-9 px-3 border border-[var(--rule)] bg-[var(--ground)] hover:border-[var(--rule-strong)] text-[var(--ink-2)] font-mono-coord text-xs flex items-center gap-1.5 cursor-pointer"
            >
              <SkipForward className="w-3.5 h-3.5" />
              <span>Next Milestone</span>
            </button>
          </div>

          <div className="flex items-center gap-1.5 font-mono-coord text-xs">
            <span className="text-[var(--ink-3)] mr-1">SPEED</span>
            {SPEEDS.map((sp) => (
              <button
                key={sp}
                type="button"
                onClick={() => setSpeed(sp)}
                className={`h-8 px-2.5 border cursor-pointer ${
                  speed === sp
                    ? 'bg-[var(--ink)] text-[var(--ground)] border-[var(--ink)]'
                    : 'bg-[var(--ground)] text-[var(--ink-2)] border-[var(--rule)]'
                }`}
              >
                {sp}×
              </button>
            ))}
          </div>
        </div>

        {/* Hairline Range Scrubber */}
        <div className="space-y-2">
          <input
            type="range"
            min={1}
            max={data.maxSession}
            value={session}
            onChange={(e) => {
              setPlaying(false);
              setSession(Number(e.target.value));
            }}
            aria-label="Scrub through sessions 1 to 1062"
            className="w-full accent-[var(--accent)] cursor-pointer"
          />
          <div className="flex flex-wrap gap-1.5">
            {data.eras.map((era) => {
              const isCur = currentEra?.slug === era.slug;
              return (
                <button
                  key={era.slug}
                  type="button"
                  onClick={() => {
                    setPlaying(false);
                    setSession(era.lo);
                  }}
                  className={`px-2 py-1 font-mono-coord text-[10px] border cursor-pointer transition-colors ${
                    isCur
                      ? 'border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] font-semibold'
                      : 'border-[var(--rule)] bg-[var(--ground)] text-[var(--ink-3)] hover:text-[var(--ink)]'
                  }`}
                >
                  {era.title.split('·')[0].trim()} ({era.lo}–{era.hi})
                </button>
              );
            })}
          </div>
        </div>

        {/* Interactive Swiss Hairline Growth Trajectory SVG */}
        {chartPaths && (
          <div className="border-t border-[var(--rule)] pt-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 font-mono-coord text-[10px] text-[var(--ink-3)]">
              <span>
                {`CLICK CHART TO SCRUB · ${data.curve.length} COMMIT CHECKPOINTS PLACED BY DATE ON SESSIONS ${data.curve[0].n}–${lastSampled}`}
              </span>
              <div className="flex items-center gap-4">
                <span className="flex items-center gap-1.5"><i className="inline-block w-3 h-0.5 bg-[var(--emerald)]"></i>Closed Proofs</span>
                <span className="flex items-center gap-1.5"><i className="inline-block w-3 h-0.5 bg-[var(--cobalt)]"></i>Graph Nodes</span>
                <span className="flex items-center gap-1.5"><i className="inline-block w-3 h-0.5 bg-[var(--accent)]"></i>Open Sorrys (rescaled)</span>
              </div>
            </div>

            <svg
              ref={svgRef}
              viewBox={`0 0 ${W} ${H}`}
              onClick={handleChartClick}
              className="w-full h-auto block cursor-crosshair select-none bg-[var(--ground)] border border-[var(--rule)]"
            >
              {/* Horizontal grid lines */}
              {[0, 0.25, 0.5, 0.75, 1].map((f) => {
                const y = PAD.t + plotH * (1 - f);
                const val = Math.round(chartPaths.maxDone * f);
                return (
                  <g key={f}>
                    <line x1={PAD.l} y1={y} x2={W - PAD.r} y2={y} stroke="var(--rule)" strokeWidth="1" />
                    <text x={PAD.l - 6} y={y + 3} textAnchor="end" fill="var(--ink-3)" fontSize="9.5" fontFamily="var(--font-mono)">
                      {val}
                    </text>
                  </g>
                );
              })}

              {/* Era vertical guides */}
              {data.eras.map((e) => {
                const x = chartPaths.xOf(e.lo);
                return (
                  <g key={e.slug}>
                    <line x1={x} y1={PAD.t} x2={x} y2={H - PAD.b} stroke="var(--rule)" strokeDasharray="2 3" />
                    <text x={x + 3} y={H - 8} fill="var(--ink-3)" fontSize="9" fontFamily="var(--font-mono)">
                      s{e.lo}
                    </text>
                  </g>
                );
              })}

              {/* Curves */}
              <path d={chartPaths.nodesPath} fill="none" stroke="var(--cobalt)" strokeWidth="1.5" strokeOpacity="0.8" />
              <path d={chartPaths.donePath} fill="none" stroke="var(--emerald)" strokeWidth="2" />
              <path d={chartPaths.openPath} fill="none" stroke="var(--accent)" strokeWidth="1.25" strokeDasharray="4 2" />

              {/* Milestone pins */}
              {data.milestones.map((m) => {
                const mx = chartPaths.xOf(m.n);
                const active = m.n <= session;
                return (
                  <circle
                    key={m.n}
                    cx={mx}
                    cy={PAD.t + 6}
                    r={active ? 3.5 : 2.5}
                    fill={active ? 'var(--accent)' : 'var(--rule-strong)'}
                  />
                );
              })}

              {/* Live Playhead */}
              <line x1={playheadX} y1={PAD.t} x2={playheadX} y2={H - PAD.b} stroke="var(--accent)" strokeWidth="1.5" />
              <rect x={Math.min(W - 64, Math.max(PAD.l, playheadX - 24))} y={2} width="48" height="14" fill="var(--accent)" />
              <text
                x={Math.min(W - 40, Math.max(PAD.l + 24, playheadX))}
                y={12}
                textAnchor="middle"
                fill="#fff"
                fontSize="9"
                fontFamily="var(--font-mono)"
                fontWeight="700"
              >
                s{session}
              </text>
            </svg>
          </div>
        )}
      </div>

      {/* Active Milestone + Era Callout */}
      {activeMilestone && currentEra && (
        <div className="border border-[var(--rule-strong)] bg-[var(--surface)]/70 p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 font-mono-coord text-[11px] text-[var(--accent)] uppercase tracking-wider">
              <span>{currentEra.title}</span>
              <span>·</span>
              <span>{activeMilestone.label}</span>
            </div>
            <p className="font-serif-editorial text-lg text-[var(--ink)] m-0">{activeMilestone.note}</p>
          </div>
          <a
            href={eraChapter.has(currentEra.slug) ? `/journal/${eraChapter.get(currentEra.slug)}` : '/journal'}
            className="shrink-0 px-4 py-2 border border-[var(--ink)] text-xs font-mono-coord uppercase tracking-wider text-[var(--ink)] hover:bg-[var(--ink)] hover:text-[var(--ground)] no-underline flex items-center gap-2 transition-colors"
          >
            <span>Read Era Chapter</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </a>
        </div>
      )}

      {/* Lower Split: Synchronized Session Chronicle + Archived Telemetry Feed */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Session Chronicle up to Playhead */}
        <div className="lg:col-span-7 border border-[var(--rule)] bg-[var(--surface-elevated)]">
          <div className="px-4 py-3 border-b border-[var(--rule)] flex items-center justify-between">
            <span className="swiss-kicker">SESSION LOG AT PLAYHEAD (≤ s{session})</span>
            <span className="font-mono-coord text-[11px] text-[var(--ink-3)]">{data.sessions.length} ARCHIVED LOGS</span>
          </div>
          <div className="divide-y divide-[var(--rule)] max-h-[460px] overflow-y-auto">
            {visibleSessions.map((item) => (
              <div key={item.n} className="p-3.5 space-y-1">
                <div className="flex items-baseline justify-between gap-2">
                  <div className="flex items-baseline gap-2.5 min-w-0">
                    <span className="font-mono-coord text-xs font-bold text-[var(--accent)] shrink-0">
                      s{String(item.n).padStart(4, '0')}
                    </span>
                    <span className="font-medium text-sm text-[var(--ink)] truncate">{item.t}</span>
                  </div>
                  {item.d && <span className="font-mono-coord text-[10px] text-[var(--ink-3)] shrink-0">{item.d}</span>}
                </div>
                {item.s && <p className="text-xs text-[var(--ink-2)] m-0 leading-relaxed">{item.s}</p>}
              </div>
            ))}
          </div>
        </div>

        {/* Final-Era Cognitive Activity Feed */}
        <div className="lg:col-span-5 border border-[var(--rule)] bg-[var(--surface-elevated)]">
          <div className="px-4 py-3 border-b border-[var(--rule)] flex items-center justify-between">
            <span className="swiss-kicker">ARCHIVED FINAL-ERA TELEMETRY</span>
            <span className="font-mono-coord text-[10px] text-[var(--ink-3)]">STATIC SNAPSHOT</span>
          </div>
          <div className="divide-y divide-[var(--rule)] max-h-[460px] overflow-y-auto">
            {data.events.slice(-40).reverse().map((ev, idx) => (
              <div key={idx} className="p-3 space-y-1">
                <div className="flex items-center justify-between gap-2 font-mono-coord text-[10px]">
                  <span className="uppercase px-1.5 py-0.5 border border-[var(--rule)] text-[var(--cobalt)]">
                    {ev.type}
                  </span>
                  <span className="text-[var(--ink-3)] truncate">{ev.target || (ev.session ? `s${ev.session}` : '')}</span>
                </div>
                <p className="text-xs text-[var(--ink-2)] m-0 leading-relaxed">{ev.msg}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
