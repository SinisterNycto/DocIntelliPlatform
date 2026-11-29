import { shortLabel, wholeLabel } from '@/ui/shortLabel'

// Upload labels carry "(page N)": the page is shown apart.
const withoutPage = (label: string, page: number | null | undefined) =>
  page ? label.replace(` (page ${page})`, '') : label

/** A citation's label as lists and headings show it. */
export const exhibitTitle = (label: string, page: number | null | undefined) =>
  shortLabel(withoutPage(label, page))

/** For the `title` attribute beside `exhibitTitle`: the whole address of a shortened one. */
export const exhibitAddress = (label: string, page: number | null | undefined) =>
  wholeLabel(withoutPage(label, page))
