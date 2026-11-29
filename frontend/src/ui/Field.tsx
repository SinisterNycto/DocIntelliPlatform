import { CircleAlert } from 'lucide-react'
import { cloneElement, useId, type AriaAttributes, type ReactElement, type ReactNode } from 'react'
import { cn } from './cn'

type ControlProps = Pick<AriaAttributes, 'aria-describedby' | 'aria-invalid'> & {
  id?: string
  className?: string
}

export type FieldProps = {
  label: ReactNode
  hint?: ReactNode
  error?: ReactNode
  /** The control stands first: the label is only read out, and the hint goes under it. For a
   * control that says what it is for, with a placeholder or its own button. */
  bare?: boolean
  /** A button on the control's own line. */
  action?: ReactNode
  /** One input, select or textarea. */
  children: ReactElement<ControlProps>
}

export function Field({ label, hint, error, bare = false, action, children }: FieldProps) {
  const generatedId = useId()
  const id = children.props.id ?? generatedId
  const hintId = hint ? `${generatedId}-hint` : undefined
  const errorId = error ? `${generatedId}-error` : undefined
  const describedBy = [children.props['aria-describedby'], hintId, errorId].filter(Boolean).join(' ')

  const hintLine = hint && (
    <p id={hintId} className="text-[0.78rem] text-muted">
      {hint}
    </p>
  )

  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className={bare ? 'sr-only' : 'font-bold'}>
        {label}
      </label>
      {!bare && hintLine}
      <div className="flex items-start gap-2.5">
        {cloneElement(children, {
          id,
          className: cn('control min-w-0 flex-1', children.props.className),
          'aria-describedby': describedBy || undefined,
          'aria-invalid': error ? true : children.props['aria-invalid'],
        })}
        {action}
      </div>
      {bare && hintLine}
      {error && (
        <p id={errorId} role="alert" className="flex items-start gap-1.5 text-sm text-danger">
          <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          {error}
        </p>
      )}
    </div>
  )
}
