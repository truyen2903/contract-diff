import { useId, useState, type PropsWithChildren } from 'react'

interface TooltipProps {
  content: string
}

export function Tooltip({ content, children }: PropsWithChildren<TooltipProps>) {
  const id = useId()
  const [active, setActive] = useState(false)

  return (
    <span
      className="tooltip-wrap"
      onMouseEnter={() => setActive(true)}
      onMouseLeave={() => setActive(false)}
      onFocus={() => setActive(true)}
      onBlur={() => setActive(false)}
    >
      {children}
      {active && content ? (
        <span id={id} role="tooltip" className="tooltip-bubble">
          {content}
        </span>
      ) : null}
    </span>
  )
}
