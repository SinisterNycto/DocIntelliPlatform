import { ExternalLink, FileText } from 'lucide-react';
import type { Source } from '../lib/sources';

export default function SourceList({ sources }: { sources: Source[] }) {
  if (sources.length === 0) return null;
  return (
    <ul className="mt-2 space-y-1 text-xs font-mono text-text-data/70">
      {sources.map((source) => (
        <li key={source.label} className="flex items-center gap-2 break-all">
          {source.url ? (
            <>
              <ExternalLink className="w-3 h-3 shrink-0 text-primary" />
              <a href={source.url} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                {source.label}
              </a>
            </>
          ) : (
            <>
              <FileText className="w-3 h-3 shrink-0" />
              <span>{source.label}</span>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}
