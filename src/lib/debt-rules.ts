// Honest-debt consistency rules for Flagship Papers.
//
// A paper's epistemicVerdict, verdictLabel and debtSummary must tell the same
// story, and that story must agree with the site's own published data
// (public/data/modules-index.json and public/data/papers-archive.json).
//
// These rules are enforced at build time by src/content.config.ts and are
// mirrored one-to-one in mcp/physproof_site_mcp.py (paper_debt_count_errors and
// paper_debt_data_errors). Keep the two in step when a rule changes.
// Imported (bundled by Vite) rather than read via process.cwd(), so content validation
// works from any working directory and with `astro build --root`.
import modulesIndexJson from '../../public/data/modules-index.json';
import papersArchiveJson from '../../public/data/papers-archive.json';

export type EpistemicVerdict = 'pure' | 'axiom_backed' | 'open_sorry' | 'permanent';

// Worst debt wins, in the same precedence scripts/extract-early.py uses to
// classify a module: open sorry > permanent sorry > project axiom > pure.
export const VERDICT_RANK: Record<EpistemicVerdict, number> = {
  pure: 0,
  axiom_backed: 1,
  permanent: 2,
  open_sorry: 3,
};

export const VERDICT_TEXT: Record<EpistemicVerdict, string> = {
  pure: 'pure',
  axiom_backed: 'axiom-backed',
  permanent: 'permanent sorry',
  open_sorry: 'open sorry',
};

export interface DebtSummary {
  anchors: number;
  closure: number;
  axioms: number;
  sorrys: number;
}

export interface PaperDebtFields {
  legacySlug: string;
  epistemicVerdict: EpistemicVerdict;
  verdictLabel: string;
  anchorModules: { module: string; file: string; line?: number; note: string }[];
  debtSummary: DebtSummary;
}

export interface DebtIssue {
  path: (string | number)[];
  message: string;
}

const LABEL_AXIOMS_RE = /(\d+)\s+axioms?\b/i;
const LABEL_SORRYS_RE = /(\d+)\s+(?:(?:permanent\/open|open\/permanent|permanent|open)\s+)?sorrys?\b/i;

/** Rules that need only the frontmatter itself. */
export function debtCountIssues(p: Pick<PaperDebtFields, 'epistemicVerdict' | 'verdictLabel' | 'debtSummary'>): DebtIssue[] {
  const issues: DebtIssue[] = [];
  const { axioms, sorrys } = p.debtSummary;
  const verdict = p.epistemicVerdict;

  if (verdict === 'pure' && (axioms !== 0 || sorrys !== 0)) {
    issues.push({
      path: ['epistemicVerdict'],
      message: `epistemicVerdict 'pure' requires debtSummary.axioms == 0 and debtSummary.sorrys == 0 (got axioms=${axioms}, sorrys=${sorrys}).`,
    });
  }
  if (verdict === 'axiom_backed' && axioms === 0) {
    issues.push({
      path: ['epistemicVerdict'],
      message: "epistemicVerdict 'axiom_backed' requires debtSummary.axioms > 0.",
    });
  }
  if (verdict === 'axiom_backed' && sorrys > 0) {
    issues.push({
      path: ['epistemicVerdict'],
      message: `debtSummary.sorrys > 0 requires epistemicVerdict 'open_sorry' or 'permanent' (worst debt wins; got 'axiom_backed' with sorrys=${sorrys}).`,
    });
  }
  if ((verdict === 'open_sorry' || verdict === 'permanent') && sorrys === 0) {
    issues.push({
      path: ['epistemicVerdict'],
      message: `epistemicVerdict '${verdict}' requires debtSummary.sorrys > 0.`,
    });
  }

  const la = LABEL_AXIOMS_RE.exec(p.verdictLabel);
  if (la && Number(la[1]) !== axioms) {
    issues.push({
      path: ['verdictLabel'],
      message: `verdictLabel says ${la[1]} axioms but debtSummary.axioms is ${axioms}.`,
    });
  }
  const ls = LABEL_SORRYS_RE.exec(p.verdictLabel);
  if (ls && Number(ls[1]) !== sorrys) {
    issues.push({
      path: ['verdictLabel'],
      message: `verdictLabel says ${ls[1]} sorrys but debtSummary.sorrys is ${sorrys}.`,
    });
  }
  return issues;
}

export interface ArchiveManifest extends DebtSummary {
  slug: string;
}

export interface DebtReferenceData {
  /** Lean file path -> module verdict from modules-index.json. */
  moduleVerdicts: Map<string, EpistemicVerdict>;
  /** Legacy Papers/<slug> -> dependency manifest figures, only where the archive has one. */
  manifests: Map<string, ArchiveManifest>;
}

/** Rules that compare the frontmatter with the published site data. */
export function debtDataIssues(p: PaperDebtFields, ref: DebtReferenceData): DebtIssue[] {
  const issues: DebtIssue[] = [];
  const paperRank = VERDICT_RANK[p.epistemicVerdict];

  p.anchorModules.forEach((am, idx) => {
    const mv = ref.moduleVerdicts.get(am.file);
    if (mv && VERDICT_RANK[mv] > paperRank) {
      issues.push({
        path: ['anchorModules', idx, 'file'],
        message: `anchor ${am.file} is '${mv}' in modules-index.json, which is worse than the paper's epistemicVerdict '${p.epistemicVerdict}'.`,
      });
    }
  });

  const manifest = ref.manifests.get(p.legacySlug);
  if (manifest) {
    (['anchors', 'closure', 'axioms', 'sorrys'] as const).forEach((k) => {
      if (p.debtSummary[k] !== manifest[k]) {
        issues.push({
          path: ['debtSummary', k],
          message: `debtSummary.${k} is ${p.debtSummary[k]} but the Papers/${p.legacySlug} manifest in papers-archive.json says ${manifest[k]}.`,
        });
      }
    });
  } else if (p.debtSummary.anchors !== p.anchorModules.length) {
    issues.push({
      path: ['debtSummary', 'anchors'],
      message: `papers-archive.json has no manifest for Papers/${p.legacySlug}, so debtSummary.anchors (${p.debtSummary.anchors}) must equal the number of listed anchorModules (${p.anchorModules.length}).`,
    });
  }
  return issues;
}

let cachedReference: DebtReferenceData | null = null;

/** Indexes the two committed data files once per process (build time only). */
export function loadDebtReferenceData(): DebtReferenceData {
  if (cachedReference) return cachedReference;
  const index = modulesIndexJson as unknown as {
    modules: { f: string; v: EpistemicVerdict }[];
  };
  const moduleVerdicts = new Map<string, EpistemicVerdict>();
  for (const m of index.modules) {
    if (m.v in VERDICT_RANK) moduleVerdicts.set(m.f, m.v);
  }

  const archive = papersArchiveJson as unknown as {
    papers: { slug: string; anchors: number; closure: number; axioms: number | null; sorrys: number | null }[];
  };
  const manifests = new Map<string, ArchiveManifest>();
  for (const a of archive.papers) {
    if (typeof a.axioms === 'number' && typeof a.sorrys === 'number') {
      manifests.set(a.slug, { slug: a.slug, anchors: a.anchors, closure: a.closure, axioms: a.axioms, sorrys: a.sorrys });
    }
  }

  cachedReference = { moduleVerdicts, manifests };
  return cachedReference;
}
