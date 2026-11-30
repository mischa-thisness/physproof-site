import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';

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
      anchors: z.number(),
      closure: z.number(),
      axioms: z.number(),
      sorrys: z.number(),
    }),
    tags: z.array(z.string()),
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
  }),
});

export const collections = { papers, journal };
