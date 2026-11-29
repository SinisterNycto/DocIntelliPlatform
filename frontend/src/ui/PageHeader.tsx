import type { ReactNode, Ref } from 'react'

export type PageHeaderProps = {
  title: string
  subtitle: string
  action?: ReactNode
  /** For a page that puts focus back on its heading. */
  headingRef?: Ref<HTMLHeadingElement>
}

export function PageHeader({ title, subtitle, action, headingRef }: PageHeaderProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1
          ref={headingRef}
          tabIndex={-1}
          className="text-[1.625rem] leading-[1.15] font-extrabold tracking-[-0.025em]"
        >
          {title}
        </h1>
        <p className="text-muted">{subtitle}</p>
      </div>
      {action}
    </div>
  )
}
