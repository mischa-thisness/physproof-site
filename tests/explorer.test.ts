import { describe, expect, it } from 'vitest';
import { defaultSourceWindow, parseLineParam, resolveModuleParam, sourceLines } from '../src/lib/explorer';

const mods = [
  { f: 'PhysProof/Targets/YangMillsMassGap.lean', m: 'PhysProof.Targets.YangMillsMassGap' },
  {
    f: 'PhysProof/Analysis/UnboundedOperator/StonesTheorem.lean',
    m: 'PhysProof.Analysis.UnboundedOperator.StonesTheorem',
  },
  { f: 'PhysProof/Physics/Gauge/Basic.lean', m: 'PhysProof.Physics.Gauge.Basic' },
  { f: 'PhysProof/Algebra/Basic.lean', m: 'PhysProof.Algebra.Basic' },
];

describe('resolveModuleParam', () => {
  it('matches an exact file path or module name', () => {
    expect(resolveModuleParam(mods, 'PhysProof/Targets/YangMillsMassGap.lean').hit).toBe(mods[0]);
    expect(resolveModuleParam(mods, 'PhysProof.Analysis.UnboundedOperator.StonesTheorem').hit).toBe(mods[1]);
  });

  it('accepts a unique suffix on a path or module boundary', () => {
    expect(resolveModuleParam(mods, 'StonesTheorem.lean').hit).toBe(mods[1]);
    expect(resolveModuleParam(mods, '/Targets/YangMillsMassGap.lean').hit).toBe(mods[0]);
    expect(resolveModuleParam(mods, 'UnboundedOperator.StonesTheorem').hit).toBe(mods[1]);
  });

  it('does not match inside a path segment', () => {
    expect(resolveModuleParam(mods, 'MassGap.lean')).toEqual({ hit: null, ambiguous: false });
  });

  it('reports an ambiguous suffix instead of guessing', () => {
    expect(resolveModuleParam(mods, 'Basic.lean')).toEqual({ hit: null, ambiguous: true });
  });

  it('ignores an empty query', () => {
    expect(resolveModuleParam(mods, '///')).toEqual({ hit: null, ambiguous: false });
  });
});

describe('parseLineParam', () => {
  it('accepts positive integers only', () => {
    expect(parseLineParam('4848')).toBe(4848);
    for (const bad of [null, '', '0', 'x', '12abc', '-3', '1.5']) expect(parseLineParam(bad)).toBeNull();
  });
});

describe('defaultSourceWindow', () => {
  it('starts at line 1 without a target', () => {
    expect(defaultSourceWindow(5000, null)).toEqual({ start: 1, end: 360 });
    expect(defaultSourceWindow(40, null)).toEqual({ start: 1, end: 40 });
  });

  it('always contains a deep-linked line, near the start, middle or end of a file', () => {
    for (const target of [1, 200, 535, 4848, 5000]) {
      const w = defaultSourceWindow(5000, target);
      expect(w.start).toBeLessThanOrEqual(target);
      expect(w.end).toBeGreaterThanOrEqual(target);
    }
    expect(defaultSourceWindow(5000, 4848)).toEqual({ start: 4708, end: 5000 });
  });

  it('clamps a target past the end of the file', () => {
    expect(defaultSourceWindow(100, 9999)).toEqual({ start: 1, end: 100 });
  });
});

describe('sourceLines', () => {
  it('drops exactly one trailing newline (LF or CRLF)', () => {
    expect(sourceLines('a\nb\n')).toEqual(['a', 'b']);
    expect(sourceLines('a\nb\r\n')).toEqual(['a', 'b']);
    expect(sourceLines('a\n\n')).toEqual(['a', '']);
    expect(sourceLines(null)).toEqual([]);
  });
});
