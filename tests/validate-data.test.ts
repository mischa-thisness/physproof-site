import { describe, expect, it } from 'vitest';
import { invariantProblems, validateDataDir } from '../scripts/validate-data.mjs';

const base = () => ({
  ledger: {
    corpus: { final_session: 3 },
    headline: {
      modules: 2,
      declarations_scanned: 10,
      declarations_pure: 9,
      declarations_impure: 1,
      sessions: 3,
      papers_legacy: 1,
    },
    epistemic: { done_total: 6, genuine: 3, axiom_discharged: 2, specified: 1 },
    empirical: { total_experiments: 376, pass_count: 368, fail_count: 7, unscored_count: 1 },
    landmarks: [{ id: 'l', label: 'L', declaration: { name: 'X.y', file: 'PhysProof/A.lean', line: 1 } }],
  },
  modulesIndex: {
    total: 2,
    areas: { A: 1, B: 1 },
    modules: [
      { f: 'PhysProof/A.lean', s: '00' },
      { f: 'PhysProof/B.lean', s: '01' },
    ],
  },
  shards: { 'PhysProof/A.lean': '00', 'PhysProof/B.lean': '01' },
  timeline: {
    maxSession: 3,
    eras: [{ slug: 'era-1' }],
    curve: [{ n: 1 }, { n: 3 }],
    sessions: [
      { n: 1, era: 'era-1' },
      { n: 2, era: 'era-1' },
    ],
  },
  archive: { total: 1, papers: [{ slug: 'p' }] },
  chunkIds: new Set(['00', '01']),
});

describe('public/data contract', () => {
  it('passes on the committed data', () => {
    expect(validateDataDir()).toEqual([]);
  });

  it('accepts consistent data', () => {
    expect(invariantProblems(base())).toEqual([]);
  });

  it('catches benchmark totals that do not add up (368 + 7 != 376 without the unscored run)', () => {
    const d = base();
    d.ledger.empirical.unscored_count = 0;
    expect(invariantProblems(d).join('\n')).toMatch(/empirical pass 368 \+ fail 7 \+ unscored 0 != total 376/);
  });

  it('catches a done_total that is not the sum of its parts', () => {
    const d = base();
    d.ledger.epistemic.done_total = 7;
    expect(invariantProblems(d).join('\n')).toMatch(/done_total 7/);
  });

  it('catches module counts that disagree across files', () => {
    const d = base();
    d.shards = { 'PhysProof/A.lean': '00' } as typeof d.shards;
    const problems = invariantProblems(d).join('\n');
    expect(problems).toMatch(/lean-path-shards.json maps 1 files/);
    expect(problems).toMatch(/shard disagrees/);
  });

  it('catches a missing Lean chunk and an out-of-order curve', () => {
    const d = base();
    d.chunkIds = new Set(['00']);
    d.timeline.curve = [{ n: 3 }, { n: 1 }];
    const problems = invariantProblems(d).join('\n');
    expect(problems).toMatch(/chunk-\{01\}/);
    expect(problems).toMatch(/not in session order/);
  });
});
