import { describe, expect, it } from 'vitest'
import { formatCurrency } from '@/lib/format'
import { formatQuantity, isIncomplete, priceRange, toNumber, trimDecimal } from '@/lib/money'

const rupees = (amount: number) => formatCurrency(amount, 'en')

describe('money and quantity presentation', () => {
  it('converts decimal strings safely', () => {
    expect(toNumber('1500.00')).toBe(1500)
    expect(toNumber(null)).toBeNull()
    expect(toNumber('')).toBeNull()
    expect(toNumber('abc')).toBeNull()
    expect(trimDecimal('20.000')).toBe('20')
    expect(trimDecimal('12.500')).toBe('12.5')
    expect(trimDecimal(null)).toBe('')
  })

  it('formats whole rupees without decimals and keeps paise when present', () => {
    expect(rupees(1500)).toBe('₹1,500')
    expect(rupees(1250.5)).toBe('₹1,250.50')
    expect(formatCurrency(1234567, 'en')).toBe('₹12,34,567') // Indian grouping
  })

  it('summarises a price range and ignores archived and unpriced options', () => {
    const v = (price: string | null, status = 'active') => ({ regular_price: price, status }) as never
    expect(priceRange([v('1500'), v('2500')], rupees)).toBe('₹1,500 – ₹2,500')
    expect(priceRange([v('600')], rupees)).toBe('₹600')
    expect(priceRange([v(null), v('900')], rupees)).toBe('₹900')
    expect(priceRange([v('100', 'archived'), v('900')], rupees)).toBe('₹900')
    expect(priceRange([v(null)], rupees)).toBeNull() // unknown prices are never shown as 0
    expect(priceRange([], rupees)).toBeNull()
  })

  it('describes each quantity mode without inventing a default', () => {
    expect(formatQuantity('fixed', '20.000', null, null, 'g')).toEqual({ kind: 'fixed', text: '20 g' })
    expect(formatQuantity('range', null, '15.000', '20.000', 'g')).toEqual({ kind: 'range', text: '15–20 g' })
    expect(formatQuantity('actual', null, null, null, 'g')).toEqual({ kind: 'actual', text: '' })
    expect(formatQuantity('excluded', null, null, null, null)).toEqual({ kind: 'excluded', text: '' })
    expect(formatQuantity('fixed', '1.000', null, null, 'kit').text).toBe('1 kit')
  })

  it('flags incomplete catalogue entries', () => {
    expect(isIncomplete({ missing_price: false, missing_duration: false })).toBe(false)
    expect(isIncomplete({ missing_price: true, missing_duration: false })).toBe(true)
    expect(isIncomplete({ missing_price: false, missing_duration: true })).toBe(true)
  })
})
