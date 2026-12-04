import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';
import { debtCountIssues, debtDataIssues, loadDebtReferenceData } from './lib/debt-rules';

const papers = defineCollection({
  loader: glob({ pattern: '**/*.mdx', base: './src/content/papers' }),
  schema: z.object({
    order: z.number(),
    number: z.string(),
    title: z.string(),
    subtitle: z.string(),
    abstract: z.string(),
    sessions: z.string(),
    legacySlug: z.string(),
    epistemicVerdict: z.enum(['pure', 'axiom_backed', 'open_sorry', 'permanent']),
    verdictLabel: z.string(),
    anchorModules: z.array(
      z.object({
        module: z.string(),
        file: z.string(),
        line: z.number().optional(),
        note: z.string(),
      })
    ),
    debtSummary: z.object({
      anchors: z.number().int().nonnegative(),
      closure: z.number().int().nonnegative(),
      axioms: z.number().int().nonnegative(),
      sorrys: z.number().int().nonnegative(),
    }),
    tags: z.array(z.string()),
    // Optional home-page shelf overrides; the shelf falls back to the first two tags and verdictLabel.
    shelfTopic: z.string().min(1).optional(),
    shelfTag: z.string().min(1).optional(),
  }).superRefine((paper, ctx) => {
    // Honest-debt consistency: the verdict, its label and the debt counts must agree with
    // each other and with public/data (mirrored in mcp/physproof_site_mcp.py).
    const issues = [...debtCountIssues(paper), ...debtDataIssues(paper, loadDebtReferenceData())];
    for (const issue of issues) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: issue.path, message: issue.message });
    }
  }),
});

const journal = defineCollection({
  loader: glob({ pattern: '**/*.mdx', base: './src/content/journal' }),
  schema: z.object({
    order: z.number(),
    numeral: z.string(),
    title: z.string(),
    sessions: z.string(),
    sessionStart: z.number(),
    sessionEnd: z.number(),
    epigraph: z.string(),
    summary: z.string(),
    keyMilestone: z.string(),
    anchorFile: z.string().optional(),
    // Era slug in public/data/timeline-1062.json (e.g. 'era-1-genesis'); omitted for non-era chapters.
    eraSlug: z.string().regex(/^[a-z0-9][a-z0-9-]{0,80}$/).optional(),
  }),
});

export const collections = { papers, journal };
