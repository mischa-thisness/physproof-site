// Build-time lists derived from the content collections, so the home page, header search,
// /live and the chronicle never keep their own copies of paper or chapter titles.
import { getCollection, type CollectionEntry } from 'astro:content';

export type Paper = CollectionEntry<'papers'>;
export type Chapter = CollectionEntry<'journal'>;

export interface SearchEntry {
  kind: 'paper' | 'journal' | 'module';
  title: string;
  subtitle: string;
  href: string;
  badge?: string;
  /** Extra search terms that are matched but not displayed (tags, summaries). */
  keywords?: string;
}

/** Era entry passed to client islands: a timeline-1062.json era slug and the chapter that covers it. */
export interface EraLink {
  eraSlug: string;
  journalSlug: string;
  numeral: string;
  title: string;
  sessions: string;
}

export async function getPapers(): Promise<Paper[]> {
  return (await getCollection('papers')).sort((a, b) => a.data.order - b.data.order);
}

export async function getChapters(): Promise<Chapter[]> {
  return (await getCollection('journal')).sort((a, b) => a.data.order - b.data.order);
}

/** Chapters that cover a timeline era, in chapter order. */
export function eraLinks(chapters: Chapter[]): EraLink[] {
  return chapters
    .filter((c) => c.data.eraSlug)
    .map((c) => ({
      eraSlug: c.data.eraSlug as string,
      journalSlug: c.id,
      numeral: c.data.numeral,
      title: c.data.title,
      sessions: c.data.sessions,
    }));
}

/** Short label for a chapter: 'ERA IV' for era chapters, 'CHAPTER X' for the rest. */
export function chapterLabel(c: Chapter): string {
  return c.data.eraSlug ? `ERA ${c.data.numeral}` : `CHAPTER ${c.data.numeral}`;
}

export function searchEntries(papers: Paper[], chapters: Chapter[]): SearchEntry[] {
  return [
    ...papers.map((p) => ({
      kind: 'paper' as const,
      title: p.data.title,
      subtitle: `Flagship Paper ${p.data.number} · ${p.data.subtitle}`,
      href: `/papers/${p.id}`,
      badge: `PAPER ${p.data.number}`,
      keywords: [...p.data.tags, p.data.shelfTopic ?? '', p.data.verdictLabel].join(' '),
    })),
    ...chapters.map((c) => ({
      kind: 'journal' as const,
      title: c.data.eraSlug
        ? `Era ${c.data.numeral} · ${c.data.title} (${c.data.sessions})`
        : c.data.title,
      subtitle: c.data.summary,
      href: `/journal/${c.id}`,
      badge: chapterLabel(c),
      keywords: c.data.keyMilestone,
    })),
  ];
}

/** Map a paper's epistemicVerdict onto the global.css verdict-chip modifier. */
export function verdictChipClass(verdict: Paper['data']['epistemicVerdict']): string {
  switch (verdict) {
    case 'pure':
      return 'verdict-pure';
    case 'axiom_backed':
      return 'verdict-axiom';
    case 'open_sorry':
      return 'verdict-open';
    case 'permanent':
      return 'verdict-perm';
  }
}

const NUMBER_WORDS = ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve'];

/** 'Eight' for 8; digits beyond twelve. */
export function numberWord(n: number): string {
  return NUMBER_WORDS[n] ?? String(n);
}
