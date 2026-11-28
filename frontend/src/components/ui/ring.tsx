import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/**
 * A progress ring. `progress` is geometry only (0 to 1): the figure inside is the real, exact value. With no
 * progress to draw (`null`) the ring is a dashed outline, so absence looks like absence and never like zero.
 */
export function Ring({
  progress,
  size = 96,
  stroke = 7,
  tone = 'primary',
  label,
  children,
  className,
}: {
  progress: number | null
  size?: number
  stroke?: number
  tone?: 'primary' | 'copper'
  label: string
  children: ReactNode
  className?: string
}) {
  const radius = (size - stroke) / 2
  const circumference = 2 * Math.PI * radius
  const clamped = progress === null ? 0 : Math.max(0, Math.min(1, progress))
  return (
    <div
      role="img"
      aria-label={label}
      className={cn('relative grid shrink-0 place-items-center', className)}
      style={{ width: size, height: size }}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="absolute inset-0 -rotate-90" aria-hidden="true">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="currentColor"
          strokeOpacity={progress === null ? 0.35 : 0.14}
          strokeWidth={progress === null ? 1.5 : stroke}
          strokeDasharray={progress === null ? '3 5' : undefined}
        />
        {progress !== null && clamped > 0 ? (
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={tone === 'copper' ? 'var(--sidebar-primary)' : 'var(--chart-3)'}
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={circumference * (1 - clamped)}
            className="ring-draw"
            style={{ ['--ring-length' as string]: circumference }}
          />
        ) : null}
      </svg>
      <div className="relative text-center">{children}</div>
    </div>
  )
}
