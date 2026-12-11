import type { QueryClient } from '@tanstack/react-query'

export class ApiError extends Error {
  constructor(message: string, readonly detail?: unknown) {
    super(message)
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, init)
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    const message = typeof detail === 'string' ? detail : detail?.message
      ?? (Array.isArray(detail) ? detail.map(item => item.msg).join(' · ') : '请求失败，请稍后重试')
    throw new ApiError(message, detail)
  }
  return data as T
}

export function send<T>(path: string, method: string, value?: unknown) {
  return request<T>(path, {
    method,
    ...(value === undefined ? {} : { body: JSON.stringify(value), headers: { 'Content-Type': 'application/json' } }),
  })
}

export async function checkHealth(fetcher: typeof fetch = fetch): Promise<string> {
  const response = await fetcher('/api/health')
  if (!response.ok) throw new Error('后端连接失败')
  const result = await response.json()
  if (result.status !== 'ok') throw new Error('后端尚未就绪')
  return '后端已连接'
}


export function refreshResearch(client: QueryClient) {
  void client.invalidateQueries({ predicate: query => String(query.queryKey[0]).startsWith('research') })
}
