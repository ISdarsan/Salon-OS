import { describe, expect, it } from 'vitest'
import { fromPaise, rupees, sumPaise, toPaise } from './decimal'

describe('exact money helpers', () => {
  it('parses amounts into whole paise without floating point', () => {
    expect(toPaise('1500')).toBe(150000)
    expect(toPaise('1500.5')).toBe(150050)
    expect(toPaise('0.07')).toBe(7)
    expect(toPaise('19.99')).toBe(1999)
    expect(toPaise('0.10')).toBe(10)
  })

  it('rejects anything that is not a plain amount with at most two decimals', () => {
    for (const bad of ['', ' ', 'abc', '-5', '1.234', '1,500', '1e3', '.5', null, undefined]) {
      expect(toPaise(bad as string)).toBeNull()
    }
  })

  it('formats paise back to a two-decimal string', () => {
    expect(fromPaise(150050)).toBe('1500.50')
    expect(fromPaise(5)).toBe('0.05')
    expect(fromPaise(0)).toBe('0.00')
  })

  it('adds amounts exactly (0.1 + 0.2 is 0.30)', () => {
    expect(sumPaise(['0.10', '0.20'])).toBe(30)
    expect(fromPaise(sumPaise(['0.10', '0.20', '', 'x', null]))).toBe('0.30')
    expect(fromPaise(sumPaise(['500.00', '700.00', '300.00']))).toBe('1500.00')
  })

  it('shows rupees with two decimals and a dash for missing values', () => {
    expect(rupees('1500.00', 'en')).toBe('₹1,500.00')
    expect(rupees('12.5', 'en')).toBe('₹12.50')
    expect(rupees('-40.00', 'en')).toBe('-₹40.00')
    expect(rupees(null, 'en')).toBe('—')
  })
})
