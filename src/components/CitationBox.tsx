import React, { useState } from 'react';
import { Copy, Check, Quote } from 'lucide-react';

interface Props {
  slug: string;
  number: string;
  title: string;
  subtitle: string;
  sessions: string;
  /** Canonical paper URL (built from the configured site in the page). */
  url: string;
  /** Toolchain and snapshot line from ledger.json corpus. */
  note: string;
}

export default function CitationBox({ slug, number, title, subtitle, sessions, url, note }: Props) {
  const [mode, setMode] = useState<'bibtex' | 'text'>('bibtex');
  const [copied, setCopied] = useState(false);

  const citeKey = `mischa2026physproof_${slug.replace(/[^a-z0-9]/gi, '_')}`;

  const bibtex = `@misc{${citeKey},
  author       = {Mischa and {PhysProof Autonomous Contributors}},
  title        = {${title}: ${subtitle}},
  howpublished = {PhysProof Exhibition Monograph, Paper ${number} (Sessions ${sessions})},
  year         = {2026},
  month        = nov,
  url          = {${url}},
  note         = {${note}}
}`;

  const plain = `Mischa & PhysProof Contributors (2026). "${title}: ${subtitle}." PhysProof Exhibition Monograph, Paper ${number} (Sessions ${sessions}). ${url}`;

  const content = mode === 'bibtex' ? bibtex : plain;

  const copy = () => {
    navigator.clipboard?.writeText(content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    });
  };

  return (
    <div className="border border-[var(--rule)] bg-[var(--surface-elevated)] p-5 space-y-3">
      <div className="flex items-center justify-between border-b border-[var(--rule)] pb-2.5">
        <span className="swiss-kicker flex items-center gap-1.5">
          <Quote className="w-3 h-3 text-[var(--accent)]" />
          <span>CITE THIS PAPER</span>
        </span>
        <div className="flex gap-1 font-mono-coord text-[10px]">
          <button
            type="button"
            onClick={() => setMode('bibtex')}
            className={`px-2 py-0.5 border cursor-pointer ${
              mode === 'bibtex'
                ? 'bg-[var(--ink)] text-[var(--ground)] border-[var(--ink)]'
                : 'bg-[var(--ground)] text-[var(--ink-3)] border-[var(--rule)]'
            }`}
          >
            BibTeX
          </button>
          <button
            type="button"
            onClick={() => setMode('text')}
            className={`px-2 py-0.5 border cursor-pointer ${
              mode === 'text'
                ? 'bg-[var(--ink)] text-[var(--ground)] border-[var(--ink)]'
                : 'bg-[var(--ground)] text-[var(--ink-3)] border-[var(--rule)]'
            }`}
          >
            Text
          </button>
        </div>
      </div>

      <pre className="m-0 p-2.5 bg-[var(--surface)] border border-[var(--rule)] font-mono-coord text-[10.5px] leading-relaxed text-[var(--ink-2)] overflow-x-auto whitespace-pre-wrap break-words">
        {content}
      </pre>

      <button
        type="button"
        onClick={copy}
        className="w-full h-8 border border-[var(--rule-strong)] bg-[var(--ground)] hover:border-[var(--accent)] hover:text-[var(--accent)] text-[var(--ink)] font-mono-coord text-[11px] uppercase tracking-wider flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
      >
        {copied ? <Check className="w-3.5 h-3.5 text-[var(--emerald)]" /> : <Copy className="w-3.5 h-3.5" />}
        <span>{copied ? 'Copied to Clipboard' : `Copy ${mode === 'bibtex' ? 'BibTeX' : 'Citation'}`}</span>
      </button>
    </div>
  );
}
