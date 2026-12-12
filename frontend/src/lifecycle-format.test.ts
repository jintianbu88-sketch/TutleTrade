import { expect, test } from 'vitest'
import { shanghaiDay, shanghaiExecutionTime, shanghaiInput } from './lifecycle-format'

test('uses Beijing trade dates and sends an explicit offset', () => {
  const value = '2026-12-13T16:30:00Z'
  expect(shanghaiDay(value)).toBe('2026-12-14')
  expect(shanghaiInput(new Date(value))).toBe('2026-12-14T00:30')
  expect(shanghaiExecutionTime('2026-12-14T09:35')).toBe('2026-12-14T09:35:00+08:00')
})
