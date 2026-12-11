import { Alert, Card, ConfigProvider, Typography } from 'antd'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'
import { checkHealth } from './api'
import 'antd/dist/reset.css'

const client = new QueryClient()

function App() {
  const health = useQuery({ queryKey: ['health'], queryFn: () => checkHealth(), retry: false })
  return (
    <main style={{ maxWidth: 760, margin: 'clamp(48px, 12vh, 120px) auto', padding: '0 24px' }}>
      <Typography.Title>TutleTrade</Typography.Title>
      <Typography.Paragraph type="secondary">A 股趋势交易研究 · Phase 01</Typography.Paragraph>
      <Card title="开发环境">
        <Alert
          type={health.isError ? 'error' : health.isSuccess ? 'success' : 'info'}
          title={health.error?.message ?? health.data ?? '正在检查后端'}
          showIcon
        />
      </Card>
    </main>
  )
}

createRoot(document.getElementById('root')!).render(
  <ConfigProvider theme={{ token: { colorPrimary: '#176654' } }}>
    <QueryClientProvider client={client}><App /></QueryClientProvider>
  </ConfigProvider>,
)
