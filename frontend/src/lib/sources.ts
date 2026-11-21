export interface Source {
  label: string;
  url: string | null;
  page: number | null;
}

/** Only http(s) links are ever rendered as links; anything else stays plain text. */
export function isSafeHttpUrl(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  try {
    const { protocol } = new URL(value);
    return protocol === 'http:' || protocol === 'https:';
  } catch {
    return false;
  }
}

/** Accepts the current `{label, url, page}` shape and v1's `{name}` shape. */
export function normalizeSources(raw: unknown): Source[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((item): Source[] => {
    if (!item || typeof item !== 'object') return [];
    const record = item as Record<string, unknown>;
    const label = typeof record.label === 'string' ? record.label : record.name;
    if (typeof label !== 'string' || !label) return [];
    const url = isSafeHttpUrl(record.url) ? record.url : isSafeHttpUrl(label) ? label : null;
    const page = typeof record.page === 'number' ? record.page : null;
    return [{ label, url, page }];
  });
}
