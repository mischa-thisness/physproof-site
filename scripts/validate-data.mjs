#!/usr/bin/env node
// Data contract for the committed static corpus in public/data/.
//
//   node scripts/validate-data.mjs        (npm run check:data)
//
// The site, the islands and the MCP server read these files without
// validating them, and scripts/extract-early.py only regenerates them when the
// external corpus is present. This parses each file against the shape its
// readers rely on (Zod, the same library as src/content.config.ts) and checks
// the cross-file invariants that the published numbers depend on, so a
// hand-edit or a partial re-extraction that breaks them fails CI.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { z } from 'astro/zod';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DATA = path.join(ROOT, 'public', 'data');

const count = z.number().int().nonnegative();
const verdict = z.enum(['pure', 'axiom_backed', 'open_sorry', 'permanent']);
const declRef = z
  .object({ name: z.string().min(1), file: z.string().min(1), line: z.number().int().positive() })
  .passthrough();

export const schemas = {
  'ledger.json': z
    .object({
      corpus: z.object({ final_session: count, public_lean_repo: z.string().url() }).passthrough(),
      headline: z
        .object({
          modules: count,
          declarations_scanned: count,
          declarations_pure: count,
          declarations_impure: count,
          purity_pct: z.number().min(0).max(100),
          sessions: count,
          papers_legacy: count,
          papers_flagship: count,
        })
        .passthrough(),
      epistemic: z
        .object({
          done_total: count,
          genuine: count,
          axiom_discharged: count,
          specified: count,
          open_sorrys: count,
          permanent_admissions: count,
        })
        .passthrough(),
      empirical: z
        .object({
          total_experiments: count,
          pass_count: count,
          fail_count: count,
          unscored_count: count,
          pass_rate_pct: z.number().min(0).max(100),
        })
        .passthrough(),
      phases: z.record(z.object({ open: count, done: count }).passthrough()),
      subareas: z.record(count),
      landmarks: z
        .array(z.object({ id: z.string().min(1), label: z.string().min(1), declaration: declRef }).passthrough())
        .min(1),
      dead_ends: z.array(z.object({ id: z.string().min(1), label: z.string().min(1) }).passthrough()),
    })
    .passthrough(),
  'modules-index.json': z.object({
    total: count,
    areas: z.record(count),
    modules: z.array(
      z
        .object({
          m: z.string().min(1),
          f: z.string().regex(/^PhysProof\/.+\.lean$/),
          s: z.string().regex(/^\d{2}$/),
          a: z.string().min(1),
          l: z.string(),
          v: verdict,
          loc: count,
          decls: count,
          inC: count,
          outC: count,
          in: z.array(z.string()),
          out: z.array(z.string()),
        })
        .passthrough(),
    ),
  }),
  'lean-path-shards.json': z.record(z.string().regex(/^\d{2}$/)),
  'timeline-1062.json': z
    .object({
      maxSession: count,
      eras: z
        .array(z.object({ lo: count, hi: count, slug: z.string().min(1), title: z.string().min(1) }).passthrough())
        .min(1),
      curve: z.array(z.object({ n: count, done: count, open: count, nodes: count }).passthrough()).min(2),
      sessions: z.array(z.object({ n: count, d: z.string(), t: z.string(), era: z.string() }).passthrough()).min(1),
    })
    .passthrough(),
  'papers-archive.json': z.object({
    total: count,
    papers: z.array(
      z
        .object({
          slug: z.string().min(1),
          title: z.string().min(1),
          excerpt: z.string(),
          flagshipSlug: z.string().nullable(),
          axioms: count.nullable(),
          sorrys: count.nullable(),
          formats: z.array(z.string()),
        })
        .passthrough(),
    ),
  }),
};

/** Cross-file invariants over parsed data; returns human-readable problems (empty = OK). */
export function invariantProblems({ ledger, modulesIndex, shards, timeline, archive, chunkIds }) {
  const problems = [];
  const expect = (cond, msg) => {
    if (!cond) problems.push(msg);
  };
  const { headline: h, epistemic: e, empirical: x } = ledger;

  // Module counts agree across the ledger, the index and the shard map.
  const shardPaths = Object.keys(shards);
  expect(
    modulesIndex.total === modulesIndex.modules.length,
    `modules-index.json total ${modulesIndex.total} != ${modulesIndex.modules.length} modules`,
  );
  expect(
    h.modules === modulesIndex.total,
    `ledger headline.modules ${h.modules} != modules-index.json total ${modulesIndex.total}`,
  );
  expect(
    shardPaths.length === modulesIndex.total,
    `lean-path-shards.json maps ${shardPaths.length} files, modules-index.json has ${modulesIndex.total}`,
  );
  const areaSum = Object.values(modulesIndex.areas).reduce((a, b) => a + b, 0);
  expect(areaSum === modulesIndex.total, `modules-index.json areas sum to ${areaSum}, total is ${modulesIndex.total}`);
  const unsharded = modulesIndex.modules.filter((m) => shards[m.f] !== m.s).map((m) => m.f);
  expect(
    unsharded.length === 0,
    `${unsharded.length} module(s) whose shard disagrees with lean-path-shards.json, e.g. ${unsharded.slice(0, 3).join(', ')}`,
  );
  const missingChunks = [...new Set(Object.values(shards))].filter((id) => !chunkIds.has(id));
  expect(missingChunks.length === 0, `lean-chunks/chunk-{${missingChunks.join(',')}}.json missing`);

  // Ledger arithmetic.
  expect(
    e.done_total === e.genuine + e.axiom_discharged + e.specified,
    `epistemic done_total ${e.done_total} != genuine ${e.genuine} + axiom_discharged ${e.axiom_discharged} + specified ${e.specified}`,
  );
  expect(
    x.pass_count + x.fail_count + x.unscored_count === x.total_experiments,
    `empirical pass ${x.pass_count} + fail ${x.fail_count} + unscored ${x.unscored_count} != total ${x.total_experiments}`,
  );
  expect(
    h.declarations_pure + h.declarations_impure === h.declarations_scanned,
    `headline declarations_pure + declarations_impure != declarations_scanned (${h.declarations_scanned})`,
  );

  // Session axis.
  expect(
    h.sessions === timeline.maxSession,
    `ledger headline.sessions ${h.sessions} != timeline maxSession ${timeline.maxSession}`,
  );
  expect(
    ledger.corpus.final_session === timeline.maxSession,
    `ledger corpus.final_session ${ledger.corpus.final_session} != timeline maxSession ${timeline.maxSession}`,
  );
  const curveNs = timeline.curve.map((c) => c.n);
  expect(
    curveNs.every((n, i) => i === 0 || curveNs[i - 1] <= n),
    'timeline curve is not in session order',
  );
  expect(
    curveNs.every((n) => n >= 1 && n <= timeline.maxSession),
    'timeline curve has a session outside 1..maxSession',
  );
  const sessionNs = timeline.sessions.map((s) => s.n);
  expect(new Set(sessionNs).size === sessionNs.length, 'timeline sessions repeat a session number');
  expect(
    sessionNs.every((n) => n >= 1 && n <= timeline.maxSession),
    'timeline has a session log outside 1..maxSession',
  );
  const eraSlugs = new Set(timeline.eras.map((er) => er.slug));
  const strayEra = timeline.sessions.find((s) => !eraSlugs.has(s.era));
  expect(!strayEra, `timeline session ${strayEra?.n} names unknown era ${JSON.stringify(strayEra?.era)}`);

  // Legacy paper archive.
  expect(
    archive.total === archive.papers.length,
    `papers-archive.json total ${archive.total} != ${archive.papers.length} papers`,
  );
  expect(
    h.papers_legacy === archive.total,
    `ledger headline.papers_legacy ${h.papers_legacy} != papers-archive.json total ${archive.total}`,
  );
  const slugs = archive.papers.map((p) => p.slug);
  expect(new Set(slugs).size === slugs.length, 'papers-archive.json repeats a slug');

  // Landmark declarations point into the static Lean snapshot.
  const strayLandmark = ledger.landmarks.find((l) => !(l.declaration.file in shards));
  expect(
    !strayLandmark,
    `ledger landmark ${strayLandmark?.id} names ${strayLandmark?.declaration.file}, which is not in lean-path-shards.json`,
  );
  return problems;
}

function readJson(name) {
  return JSON.parse(fs.readFileSync(path.join(DATA, name), 'utf8'));
}

export function validateDataDir() {
  const problems = [];
  const parsed = {};
  for (const [name, schema] of Object.entries(schemas)) {
    let raw;
    try {
      raw = readJson(name);
    } catch (err) {
      problems.push(`${name}: unreadable: ${err.message}`);
      continue;
    }
    const res = schema.safeParse(raw);
    if (res.success) {
      parsed[name] = res.data;
    } else {
      for (const issue of res.error.issues.slice(0, 10)) {
        problems.push(`${name}: ${issue.path.join('.') || '(root)'}: ${issue.message}`);
      }
    }
  }
  if (problems.length) return problems;
  const chunkIds = new Set(
    fs
      .readdirSync(path.join(DATA, 'lean-chunks'))
      .map((f) => /^chunk-(\d{2})\.json$/.exec(f)?.[1])
      .filter(Boolean),
  );
  return invariantProblems({
    ledger: parsed['ledger.json'],
    modulesIndex: parsed['modules-index.json'],
    shards: parsed['lean-path-shards.json'],
    timeline: parsed['timeline-1062.json'],
    archive: parsed['papers-archive.json'],
    chunkIds,
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const problems = validateDataDir();
  if (problems.length) {
    console.error(`public/data contract FAILED (${problems.length} problem(s)):`);
    for (const p of problems) console.error(`  - ${p}`);
    process.exit(1);
  }
  console.log(`public/data contract PASSED (${Object.keys(schemas).length} files, cross-file invariants).`);
}
