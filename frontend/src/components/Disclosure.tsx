import type { PropsWithChildren } from 'react'

interface DisclosureProps {
  id?: string
  open: boolean
  className?: string
}

export function Disclosure({ id, open, className = '', children }: PropsWithChildren<DisclosureProps>) {
  return (
    <div
      id={id}
      className={`disclosure-panel ${className}`.trim()}
      data-open={open ? 'true' : 'false'}
    >
      <div className="disclosure-inner">
        {open ? children : null}
      </div>
    </div>
  )
}
