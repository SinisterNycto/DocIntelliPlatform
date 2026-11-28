// What the API takes: UPLOAD_EXT_BY_SUFFIX in backend/app/core/files.py, and
// MAX_UPLOAD_MB / MAX_TEXT_UPLOAD_MB in backend/app/core/config.py.
const EXTENSIONS = ['.pdf', '.md', '.markdown', '.mdx', '.rst', '.txt']
const PDF_MB = 25
const TEXT_MB = 5

export const UPLOAD_ACCEPT = EXTENSIONS.join(',')

/** Why the file would be refused, so it is not sent for nothing. */
export function uploadProblem(file: File): string | undefined {
  const dot = file.name.lastIndexOf('.')
  const extension = dot > 0 ? file.name.slice(dot).toLowerCase() : ''
  if (!EXTENSIONS.includes(extension)) {
    return `Choose a PDF, Markdown, reStructuredText or text file (${EXTENSIONS.join(' ')}).`
  }
  const pdf = extension === '.pdf'
  const limit = pdf ? PDF_MB : TEXT_MB
  if (file.size > limit * 1024 * 1024) {
    return `${pdf ? 'PDF' : 'Text'} files can be at most ${limit} MB.`
  }
  return undefined
}
