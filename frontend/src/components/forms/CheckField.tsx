import { useId, type ComponentProps } from 'react'

interface CheckFieldProps extends Omit<ComponentProps<'input'>, 'id' | 'type'> {
  label: string
}

export function CheckField({ label, ...props }: CheckFieldProps) {
  const id = useId()
  return (
    <div className="flex items-center gap-2">
      <input id={id} type="checkbox" className="size-4 rounded border-input accent-primary" {...props} />
      <label htmlFor={id} className="text-sm">
        {label}
      </label>
    </div>
  )
}
