/** A citation's label without the "(page N)" that upload labels carry: the page is shown apart. */
export const exhibitTitle = (label: string, page: number | null | undefined) =>
  page ? label.replace(` (page ${page})`, '') : label
