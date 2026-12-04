import { describe, expect, it } from 'vitest';
import { interpolateMetrics, type CurvePoint } from '../src/lib/live-replay';

const pt = (n: number, done: number, open: number, nodes: number, commit: string): CurvePoint => ({
  n,
  done,
  open,
  nodes,
  ts: null,
  commit,
});

const curve = [
  pt(4, 0, 300, 0, 'aaaa'),
  pt(10, 60, 240, 30, 'bbbb'),
  pt(10, 70, 230, 35, 'cccc'),
  pt(20, 170, 130, 85, 'dddd'),
];

describe('interpolateMetrics', () => {
  it('is empty without samples', () => {
    expect(interpolateMetrics([], 5)).toEqual({ done: 0, open: 0, nodes: 0, commit: '' });
  });

  it('shows the first sample before the curve starts', () => {
    expect(interpolateMetrics(curve, 1)).toBe(curve[0]);
  });

  it('interpolates linearly between samples and picks the nearer commit', () => {
    expect(interpolateMetrics(curve, 6)).toEqual({ done: 20, open: 280, nodes: 10, commit: 'aaaa' });
    expect(interpolateMetrics(curve, 15)).toEqual({ done: 120, open: 180, nodes: 60, commit: 'dddd' });
  });

  it('uses the latest of several samples on the same session', () => {
    expect(interpolateMetrics(curve, 10)).toBe(curve[2]);
  });

  it('holds the last sample past the end (no extrapolation)', () => {
    expect(interpolateMetrics(curve, 1062)).toBe(curve[3]);
  });
});
