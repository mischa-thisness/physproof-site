// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import ExplorerApp from '../src/components/ExplorerApp';

const FILE = 'PhysProof/Analysis/UnboundedOperator/StonesTheorem.lean';
const TOTAL_LINES = 5000;

const moduleEntry = {
  m: 'PhysProof.Analysis.UnboundedOperator.StonesTheorem',
  f: FILE,
  s: '07',
  a: 'Analysis',
  sa: 'UnboundedOperator',
  d: 'analysis',
  l: "Stone's Theorem",
  desc: 'Self-adjoint generators and unitary groups',
  p: 3,
  v: 'pure',
  loc: TOTAL_LINES,
  decls: 120,
  impure: 0,
  openS: 0,
  permS: 0,
  int: 100,
  out: [],
  in: [],
  inC: 0,
  outC: 0,
  syms: ['stones_theorem_unconditional'],
};

const source = Array.from({ length: TOTAL_LINES }, (_, i) => `-- line ${i + 1}`).join('\n') + '\n';

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
}

describe('ExplorerApp deep links', () => {
  let scrollSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    // jsdom has no layout: scrollIntoView is missing and every rect is zero.
    scrollSpy = vi.fn();
    Element.prototype.scrollIntoView = scrollSpy as unknown as Element['scrollIntoView'];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url === '/data/modules-index.json')
          return jsonResponse({ total: 1, areas: { Analysis: 1 }, modules: [moduleEntry] });
        if (url === '/data/lean-chunks/chunk-07.json') return jsonResponse({ [FILE]: source });
        return new Response('not found', { status: 404 });
      }),
    );
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    window.history.replaceState({}, '', '/');
  });

  it('renders, highlights and scrolls to a line far below the first window (line 4848)', async () => {
    window.history.replaceState({}, '', `/explore?module=${encodeURIComponent(FILE)}&line=4848`);
    render(<ExplorerApp />);

    await waitFor(() => expect(document.getElementById('lean-line-4848')).not.toBeNull());
    const row = document.getElementById('lean-line-4848') as HTMLElement;
    expect(row.className).toContain('accent-soft');
    // The window moved to the target: the top of the file is not rendered.
    expect(document.getElementById('lean-line-1')).toBeNull();
    await waitFor(() => expect(scrollSpy.mock.contexts).toContain(row));
  });

  it('opens at the top of the file without a line', async () => {
    window.history.replaceState({}, '', `/explore?module=${encodeURIComponent(FILE)}`);
    render(<ExplorerApp />);

    await waitFor(() => expect(document.getElementById('lean-line-1')).not.toBeNull());
    expect(document.getElementById('lean-line-4848')).toBeNull();
    expect(screen.getAllByText(/StonesTheorem/).length).toBeGreaterThan(0);
  });
});
