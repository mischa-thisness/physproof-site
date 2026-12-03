// Pure helpers for the /explore island (ExplorerApp.tsx), kept here so they can be unit-tested.

/** The two module-index fields a deep link is matched against. */
export interface ModuleRef {
  /** Repository-relative Lean file path, e.g. PhysProof/Targets/YangMillsMassGap.lean */
  f: string;
  /** Dotted module name, e.g. PhysProof.Targets.YangMillsMassGap */
  m: string;
}

/**
 * Resolve a `?module=` deep link: an exact file path or module name wins; otherwise a
 * suffix match on a path ('/') or module ('.') boundary is accepted only when unique.
 */
export function resolveModuleParam<T extends ModuleRef>(
  modules: T[],
  q: string,
): { hit: T | null; ambiguous: boolean } {
  const exact = modules.find((x) => x.f === q || x.m === q);
  if (exact) return { hit: exact, ambiguous: false };
  const trimmed = q.replace(/^\/+/, '');
  if (!trimmed) return { hit: null, ambiguous: false };
  const suffix = modules.filter((x) => x.f.endsWith('/' + trimmed) || x.m.endsWith('.' + trimmed));
  if (suffix.length === 1) return { hit: suffix[0], ambiguous: false };
  return { hit: null, ambiguous: suffix.length > 1 };
}

/** `?line=` as a positive integer, or null for anything else (absent, "x", "0", "12abc"). */
export function parseLineParam(raw: string | null): number | null {
  if (!raw || !/^\d+$/.test(raw)) return null;
  const n = Number(raw);
  return n > 0 ? n : null;
}

/** Lines rendered before and after a deep-linked line, and without one. */
export const WINDOW_BEFORE = 140;
export const WINDOW_AFTER = 220;
export const WINDOW_DEFAULT = 360;

/**
 * The 1-based, inclusive line window the source drawer renders for a file of `total` lines.
 * A target line (clamped to the file) is always inside the window, wherever it is in the file.
 */
export function defaultSourceWindow(total: number, targetLine: number | null): { start: number; end: number } {
  if (total === 0) return { start: 1, end: WINDOW_DEFAULT };
  if (targetLine && targetLine > 0) {
    const t = Math.min(targetLine, total);
    return { start: Math.max(1, t - WINDOW_BEFORE), end: Math.min(total, t + WINDOW_AFTER) };
  }
  return { start: 1, end: Math.min(total, WINDOW_DEFAULT) };
}

/** Source text as display lines; one trailing newline is dropped to match the extractor's `loc`. */
export function sourceLines(sourceText: string | null): string[] {
  return sourceText ? sourceText.replace(/\r?\n$/, '').split('\n') : [];
}
