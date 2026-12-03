// Citation strings for the "Cite this paper" box on each Flagship Paper.
//
// BibTeX passes field text straight to LaTeX, so characters that are special
// in LaTeX (a bare '&' is an alignment tab) must be escaped, and the title gets
// an extra brace pair so bibliography styles keep its capitalisation
// ("Yang–Mills", "PNAS"). The url field is left raw: the url/hyperref packages
// read it verbatim.

export interface CitationInput {
  slug: string;
  number: string;
  title: string;
  subtitle: string;
  sessions: string;
  url: string;
  note: string;
}

const LATEX_SPECIALS: Record<string, string> = {
  '\\': '\\textbackslash{}',
  '{': '\\{',
  '}': '\\}',
  '&': '\\&',
  '%': '\\%',
  $: '\\$',
  '#': '\\#',
  _: '\\_',
  '~': '\\textasciitilde{}',
  '^': '\\textasciicircum{}',
};

/** Escape the ten LaTeX special characters in one pass (so inserted backslashes are not re-escaped). */
export function escapeLatex(text: string): string {
  return text.replace(/[\\{}&%$#_~^]/g, (ch) => LATEX_SPECIALS[ch]);
}

export function citeKey(slug: string): string {
  return `mischa2026physproof_${slug.replace(/[^a-z0-9]/gi, '_')}`;
}

export function buildBibtex({ slug, number, title, subtitle, sessions, url, note }: CitationInput): string {
  const e = escapeLatex;
  return `@misc{${citeKey(slug)},
  author       = {Mischa and {PhysProof Autonomous Contributors}},
  title        = {{${e(title)}: ${e(subtitle)}}},
  howpublished = {PhysProof Exhibition Monograph, Paper ${e(number)} (Sessions ${e(sessions)})},
  year         = {2026},
  month        = nov,
  url          = {${url}},
  note         = {${e(note)}}
}`;
}

export function buildPlainCitation({ number, title, subtitle, sessions, url }: CitationInput): string {
  return `Mischa & PhysProof Contributors (2026). "${title}: ${subtitle}." PhysProof Exhibition Monograph, Paper ${number} (Sessions ${sessions}). ${url}`;
}
