import { expect, test, vi } from 'vitest'
import { checkHealth } from './api'

test('reads a healthy API response', async () => {
  const request = vi.fn(async () => Response.json({ status: 'ok' }))
  await expect(checkHealth(request)).resolves.toBe('后端已连接')
  expect(request).toHaveBeenCalledWith('/api/health')
})

test('reports an API failure', async () => {
  const request = vi.fn(async () => new Response(null, { status: 503 }))
  await expect(checkHealth(request)).rejects.toThrow('后端连接失败')
})
