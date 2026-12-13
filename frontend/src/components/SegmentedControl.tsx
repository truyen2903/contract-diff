import { useRef, type CSSProperties, type KeyboardEvent, type ReactNode, type RefObject } from 'react'

export interface SegmentedOption<T extends string> {
  value: T
  label: ReactNode
  id?: string
  controlsId?: string
}

interface SegmentedControlProps<T extends string> {
  options: readonly SegmentedOption<T>[]
  value: T
  onChange: (next: T) => void
  ariaLabel: string
  variant?: 'group' | 'tablist'
  rovingFocus?: boolean
  className?: string
  containerRef?: RefObject<HTMLDivElement | null>
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  variant = 'group',
  rovingFocus = false,
  className = '',
  containerRef,
}: SegmentedControlProps<T>) {
  const btnRefs = useRef<(HTMLButtonElement | null)[]>([])
  const activeIndex = Math.max(0, options.findIndex((opt) => opt.value === value))

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    let nextIndex: number
    if (rovingFocus && event.key === 'Home') nextIndex = 0
    else if (rovingFocus && event.key === 'End') nextIndex = options.length - 1
    else if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      const delta = event.key === 'ArrowRight' ? 1 : -1
      nextIndex = (activeIndex + delta + options.length) % options.length
    } else return
    event.preventDefault()
    const nextOption = options[nextIndex]
    if (!nextOption) return
    onChange(nextOption.value)
    btnRefs.current[nextIndex]?.focus()
  }

  const style = {
    '--seg-count': options.length,
    '--seg-index': activeIndex,
  } as CSSProperties

  return (
    <div
      ref={containerRef}
      className={`segmented-control ${className}`.trim()}
      role={variant}
      aria-label={ariaLabel}
      style={style}
      onKeyDown={handleKeyDown}
    >
      <span className="segmented-thumb" aria-hidden="true" />
      {options.map((option, index) => {
        const active = option.value === value
        return (
          <button
            key={option.value}
            ref={(el) => {
              btnRefs.current[index] = el
            }}
            id={option.id}
            type="button"
            role={variant === 'tablist' ? 'tab' : undefined}
            aria-selected={variant === 'tablist' ? active : undefined}
            aria-pressed={variant === 'group' ? active : undefined}
            aria-controls={option.controlsId}
            tabIndex={rovingFocus ? (active ? 0 : -1) : undefined}
            className={`segmented-btn${active ? ' active' : ''}`}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
