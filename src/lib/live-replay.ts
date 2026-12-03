// Pure helpers for the /live island (LiveReplayApp.tsx), kept here so they can be unit-tested.

/** One growth-history sample, placed on a session by scripts/extract-early.py (place_curve). */
export interface CurvePoint {
  n: number;
  done: number;
  open: number;
  nodes: number;
  ts: number | null;
  commit: string;
}

export interface Metrics {
  done: number;
  open: number;
  nodes: number;
  commit: string;
}

/**
 * Metrics at `session`, interpolated linearly between the sampled commits around it.
 *
 * `curve` is sorted by session; several samples can share a session, and then the latest
 * one at or before the playhead wins. Before the first sample the first sample is shown;
 * past the last one its values are held (no extrapolation).
 */
export function interpolateMetrics(curve: readonly CurvePoint[], session: number): Metrics {
  if (curve.length === 0) return { done: 0, open: 0, nodes: 0, commit: '' };
  if (session < curve[0].n) return curve[0];
  let i = 0;
  while (i + 1 < curve.length && curve[i + 1].n <= session) i++;
  const a = curve[i];
  const b = curve[i + 1];
  if (!b || a.n === session) return a;
  const t = (session - a.n) / Math.max(1, b.n - a.n);
  return {
    done: Math.round(a.done + (b.done - a.done) * t),
    open: Math.round(a.open + (b.open - a.open) * t),
    nodes: Math.round(a.nodes + (b.nodes - a.nodes) * t),
    commit: t < 0.5 ? a.commit : b.commit,
  };
}
