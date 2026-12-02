import { useQueryClient } from '@tanstack/react-query'
import { Check, Copy } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { API_URL, useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { useTokens } from '@/api/queries'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { AppShell } from '@/ui/AppShell'
import { Button } from '@/ui/Button'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { EmptyState } from '@/ui/EmptyState'
import { Field } from '@/ui/Field'
import { formatDate, formatDateTime } from '@/ui/formatDate'
import { LoadFailure, LoadingRows, StaleNote } from '@/ui/ListState'
import { Notice } from '@/ui/Notice'
import { PageHeader } from '@/ui/PageHeader'
import { useConfirmDelete } from '@/ui/useConfirmDelete'
import { useTitle } from '@/ui/useTitle'

type Token = Schema['TokenOut']
type Expiry = Schema['TokenCreate']['expires_in_days']

const EXPIRY: { days: Expiry; label: string }[] = [
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 365, label: '1 year' },
]

// The MCP endpoint is on the API's own address.
const connectCommand = (token: string) =>
  `claude mcp add --transport http docintelli ${API_URL.replace(/\/+$/, '')}/mcp --header "Authorization: Bearer ${token}"`

/** Copies `text` and says so. The text is only ever passed in: nothing here stores it. */
function CopyButton({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const timer = useRef<number>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setState('copied')
    } catch {
      setState('failed')
    }
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setState('idle'), 3000)
  }

  const Icon = state === 'copied' ? Check : Copy
  return (
    <div className="flex items-center gap-2.5">
      <Button type="button" variant="secondary" onClick={() => void copy()}>
        <Icon aria-hidden="true" className="size-4" />
        {label}
      </Button>
      <span role="status" className="text-[0.78rem] font-bold">
        {state === 'copied' && <span className="text-ok">Copied</span>}
        {state === 'failed' && <span className="text-danger">Couldn't copy. Select it and copy by hand.</span>}
      </span>
    </div>
  )
}

const codeBox =
  'block rounded-[10px] bg-tint px-3.5 py-2.5 font-mono text-[0.8125rem] leading-relaxed break-all select-all'

/** The one place a token is shown. It lives in this component's state only: not in the query
 * cache, storage or the address, and it is gone when the page is left or "Done" is pressed. */
function NewToken({ created, onDone }: { created: Schema['TokenCreated']; onDone: () => void }) {
  const headingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => headingRef.current?.focus(), [])
  return (
    <section aria-labelledby="new-token" className="card border-2 border-blue p-5">
      <h2 id="new-token" ref={headingRef} tabIndex={-1} className="text-base font-extrabold">
        Your new token
      </h2>
      <p className="mt-0.5 text-muted">
        <strong className="text-ink">Copy it now.</strong> It is shown only once. If you lose it,
        revoke it and make another.
      </p>

      <div className="mt-4 flex flex-col gap-2.5">
        <p className="font-bold">{created.name}</p>
        <code aria-label="Token" className={codeBox}>
          {created.token}
        </code>
        <CopyButton text={created.token} label="Copy token" />
      </div>

      <div className="mt-5 flex flex-col gap-2.5 border-t border-faint pt-4">
        <p className="font-bold">To connect Claude Code, run this in a terminal</p>
        <code className={codeBox}>{connectCommand(created.token)}</code>
        <CopyButton text={connectCommand(created.token)} label="Copy command" />
        <p className="text-[0.78rem] text-muted">
          Other tools that accept a custom header work the same way: use the address above ending in{' '}
          <code>/mcp</code> and send the token as a bearer token.
        </p>
      </div>

      <div className="mt-5 flex justify-end">
        <Button type="button" onClick={onDone}>
          Done
        </Button>
      </div>
    </section>
  )
}

function CreateToken({ onCreated }: { onCreated: (created: Schema['TokenCreated']) => void }) {
  const api = useApi()
  const client = useQueryClient()
  const nameRef = useRef<HTMLInputElement>(null)
  const [name, setName] = useState('')
  const [days, setDays] = useState<Expiry>(90)
  const [nameError, setNameError] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<Message | null>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    if (!name.trim()) {
      setNameError('Give the token a name.')
      nameRef.current?.focus()
      return
    }
    setBusy(true)
    setMessage(null)
    try {
      // Not a mutation: those keep their result in the query client's cache.
      const created = await unwrap(
        api.POST('/api/tokens', { body: { name: name.trim(), expires_in_days: days } }),
      )
      setName('')
      onCreated(created)
      void client.invalidateQueries({ queryKey: ['tokens'] })
      void client.invalidateQueries({ queryKey: ['audit'] })
    } catch (error) {
      setMessage(errorMessage(error, "Couldn't create the token"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="create-token" className="card p-5">
      <h2 id="create-token" className="text-base font-extrabold">
        Create a token
      </h2>
      <p className="text-muted">A token lets one tool read your projects, and nothing else.</p>
      <form noValidate onSubmit={(event) => void submit(event)} className="mt-4 flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_12rem]">
          <Field label="Name" hint="Which tool or computer it is for." error={nameError}>
            <input
              ref={nameRef}
              required
              maxLength={100}
              autoComplete="off"
              value={name}
              onChange={(event) => {
                setName(event.target.value)
                setNameError('')
              }}
            />
          </Field>
          <Field label="Expires" hint="Then it stops working.">
            <select
              value={days}
              onChange={(event) => setDays(Number(event.target.value) as Expiry)}
            >
              {EXPIRY.map(({ days: value, label }) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <div>
          <Button type="submit" busy={busy}>
            Create token
          </Button>
          <Announcement message={message} />
        </div>
      </form>
    </section>
  )
}

function TokenRow({ token, onRevoke }: { token: Token; onRevoke: () => void }) {
  const expired = Date.parse(token.expires_at) <= Date.now()
  return (
    <li className="flex flex-col gap-3 border-t border-faint px-4 py-4 first:border-t-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:px-4.5">
      <div className="min-w-0 flex-1">
        <p className="font-bold wrap-anywhere">
          {token.name}{' '}
          <code className="ml-1 rounded-md bg-tint px-1.5 py-0.5 text-[0.75rem] font-normal text-muted">
            {token.prefix}
          </code>
        </p>
        {/* Each fact stays whole, so a narrow screen breaks between them, not inside a date. */}
        <p className="flex flex-wrap gap-x-3 text-[0.78rem] text-muted">
          <span>Created {formatDate(token.created_at)}</span>
          <span className={expired ? 'font-bold text-danger' : undefined}>
            {expired ? 'Expired' : 'Expires'} {formatDate(token.expires_at)}
          </span>
          <span>
            {token.last_used_at ? `Last used ${formatDateTime(token.last_used_at)}` : 'Never used'}
          </span>
        </p>
      </div>
      <Button
        type="button"
        variant="secondary"
        aria-label={`Revoke ${token.name}`}
        onClick={onRevoke}
        className="self-start sm:self-center"
      >
        Revoke
      </Button>
    </li>
  )
}

function TokenList({ onRevoked }: { onRevoked: (token: Token) => void }) {
  const api = useApi()
  const client = useQueryClient()
  const tokens = useTokens()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [message, setMessage] = useState<Message | null>(null)

  const removal = useConfirmDelete<Token>({
    remove: async (token) => {
      setMessage(null)
      await unwrap(
        api.DELETE('/api/tokens/{token_id}', { params: { path: { token_id: token.id } } }),
      )
    },
    onDeleted: (token) => {
      client.setQueryData<Token[]>(['tokens'], (list) => list?.filter((item) => item.id !== token.id))
      void client.invalidateQueries({ queryKey: ['tokens'] })
      void client.invalidateQueries({ queryKey: ['audit'] })
      onRevoked(token)
      setMessage({ tone: 'info', title: `Revoked ${token.name}` })
    },
    onLateError: (token, error) => setMessage(errorMessage(error, `Couldn't revoke ${token.name}`)),
    returnFocus: headingRef,
  })
  const target = removal.target

  return (
    <section aria-labelledby="your-tokens">
      <h2 id="your-tokens" ref={headingRef} tabIndex={-1} className="mb-2 text-base font-extrabold">
        Your tokens
      </h2>
      <Announcement message={message} />
      <StaleNote stale={tokens.isError && tokens.data !== undefined} />
      {tokens.isPending ? (
        <LoadingRows label="Loading tokens" />
      ) : !tokens.data ? (
        <LoadFailure
          error={tokens.error}
          retrying={tokens.isFetching}
          onRetry={() => void tokens.refetch()}
        />
      ) : tokens.data.length ? (
        <ul aria-label="Your tokens" className="card">
          {tokens.data.map((token) => (
            <TokenRow key={token.id} token={token} onRevoke={() => removal.ask(token)} />
          ))}
        </ul>
      ) : (
        <EmptyState title="No tokens yet">
          Create one above to connect a tool such as Claude Code.
        </EmptyState>
      )}

      <ConfirmDialog
        open={target !== null}
        title={`Revoke ${target?.name ?? ''}?`}
        confirmLabel="Revoke token"
        busy={removal.busy}
        error={removal.error}
        onConfirm={() => void removal.confirm()}
        onClose={removal.close}
      >
        <p>The tool using this token stops working right away. This cannot be undone.</p>
      </ConfirmDialog>
    </section>
  )
}

export default function ConnectTools() {
  useTitle('Connect tools')
  // The token is held here, in this page's state, and nowhere else.
  const [created, setCreated] = useState<Schema['TokenCreated'] | null>(null)

  return (
    <AppShell current="tools">
      <main className="px-4 py-5 sm:px-9 sm:py-6">
        <PageHeader
          title="Connect tools"
          subtitle="Let a tool you use, such as Claude Code, read your projects."
        />
        <div className="mt-6 flex max-w-[65.5rem] flex-col gap-5">
          <Notice tone="info" silent title="Anything a connected tool reads is sent to that tool and the model it uses.">
            A tool can only read. It cannot change or delete anything.
          </Notice>
          {/* One token at a time: the form comes back when "Done" lets go of this one. */}
          {created ? (
            <NewToken created={created} onDone={() => setCreated(null)} />
          ) : (
            <CreateToken onCreated={setCreated} />
          )}
          <TokenList onRevoked={(token) => setCreated((now) => (now?.id === token.id ? null : now))} />
        </div>
      </main>
    </AppShell>
  )
}
