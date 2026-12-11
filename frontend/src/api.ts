export async function checkHealth(fetcher: typeof fetch = fetch): Promise<string> {
  const response = await fetcher('/api/health')
  if (!response.ok) throw new Error('后端连接失败')
  const result = await response.json()
  if (result.status !== 'ok') throw new Error('后端尚未就绪')
  return '后端已连接'
}
