// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import CommandSearch from '../src/components/CommandSearch';

const entries = [
  {
    kind: 'paper' as const,
    title: 'Yang-Mills Frontier',
    subtitle: 'Paper 02',
    href: '/papers/yang-mills-frontier',
    badge: 'PAPER',
  },
];

describe('CommandSearch module index loading', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn(async () => {
      throw new TypeError('network down');
    });
    vi.stubGlobal('fetch', fetchMock);
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('makes exactly one request when the index fetch fails, until Retry', async () => {
    render(<CommandSearch entries={entries} moduleCount={1367} />);
    fireEvent.click(screen.getByRole('button', { name: 'Open global monograph search' }));

    await screen.findByRole('alert');
    // Let any (buggy) effect loop run: the failure must not trigger a refetch.
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'RETRY' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    await screen.findByRole('alert');
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('loads the index once and lists modules on success', async () => {
    fetchMock.mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            modules: [
              {
                m: 'PhysProof.Targets.YangMillsMassGap',
                f: 'PhysProof/Targets/YangMillsMassGap.lean',
                a: 'Targets',
                l: 'Mass Gap',
                decls: 3,
                v: 'pure',
              },
            ],
          }),
          { status: 200 },
        ),
    );
    render(<CommandSearch entries={entries} moduleCount={1} />);
    fireEvent.click(screen.getByRole('button', { name: 'Open global monograph search' }));
    await screen.findByText('1 LEAN MODULES INDEXED');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
