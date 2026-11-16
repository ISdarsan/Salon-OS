import { describe, expect, it } from 'vitest'
import {
  addDays,
  addMonths,
  dateKey,
  dayStart,
  isoWeekday,
  startOfMonth,
  startOfWeek,
  toLocalInput,
  zonedLocalToInstant,
} from '@/lib/datetime'

const IST = 'Asia/Kolkata' // a real zone used purely as test input

describe('time zone conversion', () => {
  it('turns branch wall-clock text into the right instant and back', () => {
    const instant = zonedLocalToInstant('2031-03-03T11:00', IST)
    expect(instant.toISOString()).toBe('2031-03-03T05:30:00.000Z')
    expect(toLocalInput(instant, IST)).toBe('2031-03-03T11:00')
  })

  it('keeps the calendar day of an instant in the branch zone, not the device zone', () => {
    // 20:00 UTC is already the next morning in India
    expect(dateKey('2031-03-03T20:00:00Z', IST)).toBe('2031-03-04')
    expect(dateKey('2031-03-03T20:00:00Z', 'UTC')).toBe('2031-03-03')
  })

  it('finds the start of a local day', () => {
    expect(dayStart('2031-03-03', IST).toISOString()).toBe('2031-03-02T18:30:00.000Z')
  })

  it('handles zones that observe daylight saving', () => {
    expect(zonedLocalToInstant('2031-07-01T12:00', 'Europe/London').toISOString()).toBe('2031-07-01T11:00:00.000Z')
    expect(zonedLocalToInstant('2031-01-15T12:00', 'Europe/London').toISOString()).toBe('2031-01-15T12:00:00.000Z')
  })
})

describe('calendar arithmetic', () => {
  it('computes ISO weekdays and week starts (Monday first)', () => {
    expect(isoWeekday('2031-03-03')).toBe(1)
    expect(isoWeekday('2031-03-09')).toBe(7)
    expect(startOfWeek('2031-03-06')).toBe('2031-03-03')
    expect(startOfWeek('2031-03-09')).toBe('2031-03-03')
  })

  it('adds days and months across boundaries', () => {
    expect(addDays('2031-02-28', 1)).toBe('2031-03-01')
    expect(addDays('2031-03-01', -1)).toBe('2031-02-28')
    expect(addMonths('2031-12-15', 1)).toBe('2032-01-01')
    expect(startOfMonth('2031-03-17')).toBe('2031-03-01')
  })
})
