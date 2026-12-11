import { expect, test } from 'vitest'
import { fixed, marketTone, money, pct, shares, time } from './format'

test('formats monetary and share quantities consistently', () => {
  expect(money('60000')).toBe('¥60,000.00')
  expect(fixed('18.8')).toBe('18.80')
  expect(shares(1200)).toBe('1,200')
  expect(money(null)).toBe('—')
})

test('separates price direction from risk semantics', () => {
  expect(marketTone('0.01')).toBe('rise')
  expect(marketTone('-0.01')).toBe('fall')
  expect(pct('0.005', true)).toBe('+0.50%')
  expect(time('2026-12-11T02:00:00Z')).toContain('10:00')
})
