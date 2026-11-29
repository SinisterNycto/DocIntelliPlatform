import { ArrowUp } from 'lucide-react'
import {
  useId,
  useImperativeHandle,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type Ref,
} from 'react'
import { Button } from '@/ui/Button'

// MessageCreate in the API.
const MAX_CHARS = 4000

export type ComposerProps = {
  /** Resolves true once the question was taken; until then it stays in the box. */
  onSend: (content: string) => Promise<boolean>
  /** A reply is being written. */
  running: boolean
  /** The question box, for the page to give it focus. */
  inputRef?: Ref<HTMLTextAreaElement>
}

export function Composer({ onSend, running, inputRef }: ComposerProps) {
  const [draft, setDraft] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const id = useId()
  useImperativeHandle(inputRef, () => input.current!, [])
  const blocked = running || !draft.trim()

  const submit = async (event?: FormEvent) => {
    event?.preventDefault()
    if (blocked) return
    const sent = draft
    // The button is about to be disabled, which would drop focus.
    input.current?.focus()
    // Whatever was typed meanwhile is not thrown away.
    if (await onSend(sent.trim())) setDraft((now) => (now === sent ? '' : now))
  }

  const onKeyDown = (event: KeyboardEvent) => {
    // Enter that confirms an input method's composition is not "send".
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    void submit()
  }

  return (
    <form onSubmit={submit}>
      {/* A pill while it is one line; the corners stay when the question grows. */}
      <div className="flex items-end gap-2 rounded-[1.75rem] border border-muted/75 bg-white py-1.5 pr-1.5 pl-3 shadow-float has-[textarea:focus]:outline-2 has-[textarea:focus]:outline-offset-2 has-[textarea:focus]:outline-blue">
        <label htmlFor={id} className="sr-only">
          Your question
        </label>
        <textarea
          ref={input}
          id={id}
          rows={1}
          maxLength={MAX_CHARS}
          placeholder="Ask about your documents"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          className="field-sizing-content max-h-40 min-h-9 min-w-0 flex-1 resize-none px-2 py-2 leading-normal focus-visible:outline-none pointer-coarse:min-h-11 pointer-coarse:text-base"
        />
        <Button
          type="submit"
          aria-label="Send"
          disabled={blocked}
          className="size-9 min-h-9 shrink-0 rounded-full p-0 pointer-coarse:size-11"
        >
          <ArrowUp aria-hidden="true" className="size-[1.125rem]" />
        </Button>
      </div>
      {draft.length >= MAX_CHARS * 0.9 && (
        <p className="mt-1.5 pr-3 text-right text-xs text-muted">
          {draft.length} of {MAX_CHARS} characters
        </p>
      )}
    </form>
  )
}
