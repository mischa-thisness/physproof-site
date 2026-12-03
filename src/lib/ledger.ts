import fs from 'node:fs';
import path from 'node:path';

export interface LedgerLandmark {
  id: string;
  label: string;
  session?: number;
  declaration: { name: string; file: string; line: number };
  summary: string;
  assumption_categories: Record<string, string>;
  limits: string;
}

export interface LedgerDeadEnd {
  id: string;
  label: string;
  status: string;
  session?: number;
  witness: { name: string; file: string; line: number };
  retired_target: string;
  lesson: string;
  limits: string;
}

export interface LedgerData {
  corpus: {
    name: string;
    status: string;
    lean_toolchain: string;
    public_lean_repo: string;
    final_session: number;
    snapshot_date: string;
  };
  headline: {
    modules: number;
    import_edges: number;
    declarations_scanned: number;
    declarations_pure: number;
    declarations_impure: number;
    purity_pct: number;
    sessions: number;
    papers_legacy: number;
    papers_flagship: number;
    atlas_nodes: number;
    atlas_edges: number;
  };
  epistemic: {
    done_total: number;
    genuine: number;
    axiom_discharged: number;
    specified: number;
    open_sorrys: number;
    permanent_admissions: number;
    vacuous: number;
    inhabitation_only: number;
    sorry_transitive: number;
    axiom_carriers: number;
    files_audited: number;
    files_clean: number;
    integrity_avg: number;
  };
  empirical: {
    total_experiments: number;
    pass_count: number;
    fail_count: number;
    pass_rate_pct: number;
    unique_labs: number;
    year_span: string;
    omnibus_predictions: number;
    omnibus_refutations: number;
  };
  subareas: Record<string, number>;
  landmarks: LedgerLandmark[];
  dead_ends: LedgerDeadEnd[];
  honest_note: string;
}

export interface ArchivePaper {
  slug: string;
  title: string;
  excerpt: string;
  flagshipSlug: string | null;
  anchors: number;
  closure: number;
  axioms: number | null;
  sorrys: number | null;
  formats: string[];
}

// Corpus URLs are rendered as hrefs; only absolute https URLs are allowed, so a poisoned
// ledger.json cannot inject a javascript:/data: link. Fails the build instead of rendering it.
function requireHttpsUrl(value: unknown, field: string): string {
  let url: URL | null = null;
  try {
    url = typeof value === 'string' ? new URL(value) : null;
  } catch {
    url = null;
  }
  if (!url || url.protocol !== 'https:') {
    throw new Error(`public/data/ledger.json: ${field} must be an absolute https:// URL, got ${JSON.stringify(value)}`);
  }
  return url.href;
}

export function getLedger(): LedgerData {
  const p = path.resolve(process.cwd(), 'public/data/ledger.json');
  const ledger = JSON.parse(fs.readFileSync(p, 'utf8')) as LedgerData;
  requireHttpsUrl(ledger.corpus?.public_lean_repo, 'corpus.public_lean_repo');
  return ledger;
}

export function getPapersArchive(): { total: number; papers: ArchivePaper[] } {
  const p = path.resolve(process.cwd(), 'public/data/papers-archive.json');
  return JSON.parse(fs.readFileSync(p, 'utf8'));
}
