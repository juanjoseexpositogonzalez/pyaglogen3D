import * as React from 'react'
import { cn } from '@/lib/utils'
import { ChevronDown } from 'lucide-react'

type SelectSize = 'default' | 'sm'

interface SelectProps extends Omit<React.SelectHTMLAttributes<HTMLSelectElement>, 'size'> {
  options: { value: string; label: string }[]
  placeholder?: string
  /**
   * `sm` is the compact toolbar variant (#498): its height, padding and font
   * size are chosen together so the value is not clipped, and it sizes to its
   * longest option instead of a fixed width.
   */
  size?: SelectSize
}

const sizeClasses: Record<SelectSize, { select: string; chevron: string }> = {
  default: { select: 'h-10 w-full px-3 py-2 pr-10 text-sm', chevron: 'right-3 h-4 w-4' },
  sm: { select: 'h-8 w-auto pl-2 py-1 pr-7 text-xs', chevron: 'right-2 h-3.5 w-3.5' },
}

const Select = React.forwardRef<HTMLSelectElement, SelectProps>(
  ({ className, options, placeholder, size = 'default', ...props }, ref) => {
    const classes = sizeClasses[size]
    return (
      <div className="relative">
        <select
          ref={ref}
          className={cn(
            'flex appearance-none rounded-md border border-input bg-background ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50',
            classes.select,
            className
          )}
          {...props}
        >
          {placeholder && (
            <option value="" disabled>
              {placeholder}
            </option>
          )}
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <ChevronDown
          className={cn(
            'absolute top-1/2 -translate-y-1/2 opacity-50 pointer-events-none',
            classes.chevron
          )}
        />
      </div>
    )
  }
)
Select.displayName = 'Select'

export { Select }
