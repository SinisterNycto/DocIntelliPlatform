import { Link } from 'react-router-dom'
import { describeError } from '@/api/errors'
import { Notice } from './Notice'

/**
 * A project that could not be found. It may be in another workspace (a link from a teammate
 * opens in whichever workspace is active), so the notice says where to look.
 */
export function MissingProject({ error }: { error: unknown }) {
  const { title, detail } = describeError(error)
  return (
    <Notice
      tone="error"
      title={title}
      action={
        <Link to="/app" className="font-bold text-blue underline">
          Back to projects
        </Link>
      }
    >
      <p>{detail}</p>
      <p>If it belongs to another workspace, switch workspace and open it again.</p>
    </Notice>
  )
}
