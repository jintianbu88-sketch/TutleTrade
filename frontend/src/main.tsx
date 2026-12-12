import { lazy, Suspense } from 'react'
import { Alert, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'
import { create } from 'zustand'
import { checkHealth } from './api'
import { Executions } from './executions'
import { Positions, Trades } from './positions'
import { RiskEvents } from './risk-events'
import { Market } from './market'
import { AccountPicker, Diagnostics, ReplayWorkspace } from './operations'
import { Overview } from './overview'
import { Plans } from './plans'
import { Settings } from './settings'
import { Icon, Loading, Logo } from './ui'
import 'antd/dist/reset.css'
import './styles.css'

const Research = lazy(() => import('./research').then(module => ({ default: module.Research })))

const navigation = [
  { id: 'overview', name: '账户总览' }, { id: 'market', name: '行情与观察池' },
  { id: 'plans', name: '交易计划' }, { id: 'positions', name: '持仓管理' },
  { id: 'executions', name: '成交录入' }, { id: 'trades', name: '交易日志' },
  { id: 'events', name: '风险事件' }, { id: 'settings', name: '风控设置' },
  { id: 'research', name: '研究中心' }, { id: 'replay', name: '历史回放' }, { id: 'diagnostics', name: '系统诊断' },
] as const

type View = typeof navigation[number]['id']

function readView(): View {
  return navigation.find(item => location.hash === '#' + item.id)?.id ?? 'overview'
}

const useWorkspace = create<{ view: View; symbol: string; open: (view: View, symbol?: string) => void }>(set => ({
  view: readView(), symbol: '',
  open: (view, symbol = '') => {
    if (location.hash !== '#' + view) history.pushState(null, '', '#' + view)
    set({ view, symbol })
  },
}))

window.addEventListener('popstate', () => useWorkspace.setState({ view: readView(), symbol: '' }))
const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 15000 } } })

function App() {
  const { view, symbol, open } = useWorkspace()
  const health = useQuery({ queryKey: ['health'], queryFn: () => checkHealth(), refetchInterval: 30000 })
  const current = navigation.find(item => item.id === view)
  return <div className="workspace">
    <aside className="sidebar">
      <a className="brand" href="#overview" onClick={event => { event.preventDefault(); open('overview') }}>
        <Logo /><span><strong>TutleTrade</strong><small>A 股趋势研究</small></span>
      </a>
      <nav aria-label="工作区导航">
        <p className="nav-label">工作区</p>
        {navigation.map(item => <a href={'#' + item.id} key={item.id} aria-current={view === item.id ? 'page' : undefined}
          onClick={event => { event.preventDefault(); open(item.id) }}><Icon name={item.id} />{item.name}</a>)}
      </nav>
      <div className="sidebar-footer"><span className="account-mark">研</span><span><strong>本地研究账户</strong><small>仅做多 · 日线</small></span></div>
    </aside>
    <div className="shell">
      <div className="topbar"><div className="breadcrumb">工作区 <span>/</span> <strong>{current?.name}</strong></div>
        <div className="topbar-tools"><AccountPicker/><div className="topbar-status"><span className={'dot ' + (health.isSuccess ? 'connected' : health.isError ? 'offline' : '')} />
          <span role="status">{health.data ?? (health.isError ? '后端连接失败' : '正在连接')}</span></div></div></div>
      <main>
        {import.meta.env.MODE === 'synthetic' && <Alert className="test-banner" showIcon type="warning" title="合成测试环境 · 行情与交易计划仅供验收" />}
        {view === 'overview' && <Overview go={open} />}
        {view === 'market' && <Market onPlan={code => open('plans', code)} />}
        {view === 'plans' && <Plans key={symbol} initialSymbol={symbol} />}
        {view === 'positions' && <Positions onExecution={() => open('executions')} />}
        {view === 'executions' && <Executions />}
        {view === 'trades' && <Trades />}
        {view === 'events' && <RiskEvents />}
        {view === 'settings' && <Settings />}
        {view === 'replay' && <ReplayWorkspace />}
        {view === 'diagnostics' && <Diagnostics />}
        {view === 'research' && <Suspense fallback={<Loading />}><Research /></Suspense>}
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(
  <ConfigProvider locale={zhCN} button={{ autoInsertSpace: false }} theme={{ token: { colorPrimary: '#1658d4', borderRadius: 7, fontSize: 13,
    colorText: '#17283e', fontFamily: 'Inter, system-ui, "PingFang SC", "Microsoft YaHei", sans-serif' } }}>
    <QueryClientProvider client={client}><App /></QueryClientProvider>
  </ConfigProvider>,
)
