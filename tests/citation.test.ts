import { describe, expect, it } from 'vitest';
import { buildBibtex, buildPlainCitation, escapeLatex, type CitationInput } from '../src/lib/citation';

const input: CitationInput = {
  slug: 'yang-mills-frontier',
  number: '02',
  title: 'Constructive Yang–Mills & the Mass Gap Frontier',
  subtitle: 'Taxonomy & Three Permanent Gaps',
  sessions: '001–1062',
  url: 'https://example.org/papers/yang-mills-frontier#cite_100%',
  note: 'Verdict: 50% axiom_backed',
};

describe('escapeLatex', () => {
  it('escapes all ten LaTeX specials in one pass', () => {
    expect(escapeLatex('a & b % c $ d # e _ f { g } h ~ i ^ j \\ k')).toBe(
      'a \\& b \\% c \\$ d \\# e \\_ f \\{ g \\} h \\textasciitilde{} i \\textasciicircum{} j \\textbackslash{} k',
    );
  });

  it('leaves ordinary text (including Unicode dashes) unchanged', () => {
    expect(escapeLatex('Yang–Mills: 3×3 Lattice')).toBe('Yang–Mills: 3×3 Lattice');
  });
});

describe('buildBibtex', () => {
  const bib = buildBibtex(input);

  it('has no bare & in the title and brace-protects it', () => {
    expect(bib).toContain(
      'title        = {{Constructive Yang–Mills \\& the Mass Gap Frontier: Taxonomy \\& Three Permanent Gaps}},',
    );
    // Every '&' in the entry is escaped.
    expect(bib).not.toMatch(/(^|[^\\])&/);
  });

  it('escapes the note but keeps the url verbatim', () => {
    expect(bib).toContain('note         = {Verdict: 50\\% axiom\\_backed}');
    expect(bib).toContain(`url          = {${input.url}},`);
  });

  it('uses a cite key made only of safe characters', () => {
    expect(bib.startsWith('@misc{mischa2026physproof_yang_mills_frontier,')).toBe(true);
  });
});

describe('buildPlainCitation', () => {
  it('keeps the plain-text citation unescaped', () => {
    expect(buildPlainCitation(input)).toContain(
      '"Constructive Yang–Mills & the Mass Gap Frontier: Taxonomy & Three Permanent Gaps."',
    );
  });
});
