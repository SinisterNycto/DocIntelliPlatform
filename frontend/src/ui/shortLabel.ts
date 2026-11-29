// A web page's label is its whole address, too long for lists and titles. Pure: public pages
// use it too.

const WEB_ADDRESS = /^https?:\/\/\S+$/i
// A file name that does not say which page it is.
const INDEX = /^(index|readme)(\.\w+)?$/i

function decoded(part: string): string {
  try {
    return decodeURIComponent(part)
  } catch {
    return part
  }
}

/**
 * A web address by the last part of its path, or by its host when it has none. Anything that
 * is not an http(s) address is returned as it is.
 */
export function shortLabel(label: string): string {
  if (!WEB_ADDRESS.test(label) || !URL.canParse(label)) return label
  const { hostname, pathname } = new URL(label)
  const host = hostname.replace(/^www\./, '')
  const parts = pathname.split('/').filter(Boolean).map(decoded)
  const last = parts.at(-1)
  if (!last) return host
  if (!INDEX.test(last)) return last
  const parent = parts.at(-2)
  return parent ? `${parent}/${last}` : host
}

/** For a `title` attribute: the whole label, when `shortLabel` shows less of it. */
export const wholeLabel = (label: string) => (shortLabel(label) === label ? undefined : label)
