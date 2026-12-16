import { useRef, type CSSProperties, type KeyboardEvent, type ReactNode, type RefObject } from 'react'

export interface SegmentedOption<T extends string> {
  value: T
  label: ReactNode
  id?: string
  controlsId?: string
  disabled?: boolean
  title?: string
}

interface SegmentedControlProps<T extends string> {
  options: readonly SegmentedOption<T>[]
  value: T
  onChange: (next: T) => void
  ariaLabel: string
  variant?: 'group' | 'tablist'
  className?: string
  containerRef?: RefObject<HTMLDivElement | null>
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  variant = 'group',
  className = '',
  containerRef,
}: SegmentedControlProps<T>) {
  const btnRefs = useRef<(HTMLButtonElement | null)[]>([])
  const activeIndex = Math.max(0, options.findIndex((opt) => opt.value === value))

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
    const delta = event.key === 'ArrowRight' ? 1 : -1
    let nextIndex = activeIndex
    for (let step = 0; step < options.length; step += 1) {
      nextIndex = (nextIndex + delta + options.length) % options.length
      if (!options[nextIndex]?.disabled) break
    }
    const nextOption = options[nextIndex]
    if (!nextOption || nextOption.disabled || nextOption.value === value) return
    event.preventDefault()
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
            disabled={option.disabled}
            title={option.title}
            role={variant === 'tablist' ? 'tab' : undefined}
            aria-selected={variant === 'tablist' ? active : undefined}
            aria-pressed={variant === 'group' ? active : undefined}
            aria-controls={option.controlsId}
            className={`segmented-btn${active ? ' active' : ''}`}
            onClick={() => !option.disabled && onChange(option.value)}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
