import { Alert, Button, Spin } from 'antd'
import type { ReactNode } from 'react'

export function Header({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <header className="page-heading"><div>
    <h1>{title}</h1><p>{description}</p></div>{action}</header>
}

export function Panel({ title, children, extra, className = '' }: { title: string; children: ReactNode; extra?: ReactNode; className?: string }) {
  return <section className={'panel ' + className}><div className="panel-header"><h2>{title}</h2>{extra}</div>{children}</section>
}

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  return <Alert showIcon type="error" title="请求失败" description={error instanceof Error ? error.message : String(error)}
    action={retry && <Button size="small" onClick={retry}>重试</Button>} />
}

export function Loading() {
  return <div className="empty-state"><Spin /> 正在读取数据</div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty-state">{children}</div>
}

const paths: Record<string, ReactNode> = {
  overview: <><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></>,
  market: <><path d="M3 19h18M6 4v14M12 3v14M18 6v12"/><path strokeWidth="3" d="M6 8v4M12 6v4M18 10v4"/></>,
  plans: <><rect x="4" y="4" width="16" height="17" rx="2"/><path d="M9 4V2h6v2m-7 6h8m-8 4h8m-8 4h5"/></>,
  settings: <><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2" fill="white"/><circle cx="16" cy="12" r="2" fill="white"/><circle cx="8" cy="18" r="2" fill="white"/></>,
  book: <><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16m-9 0v10"/></>,
  replay: <><path d="M6 4v5h5M6 9a8 8 0 1 1-1 8m8-9v5l3 2"/></>,
  diagnostics: <><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M7 13h3l2-5 2 8 2-3h2"/></>,
  research: <><path d="M4 4v16h16M7 15l4-4 3 2 5-6"/></>,
  positions: <><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18m-11 0v9"/></>,
  executions: <><path d="M4 7h14m-4-4 4 4-4 4m6 6H6m4-4-4 4 4 4"/></>,
  trades: <><path d="M5 3h14v18H5zM8 8h8m-8 4h8m-8 4h6"/></>,
  events: <><path d="m12 4 9 16H3zM12 10v4m0 3h.01"/></>,
  plus: <path d="M12 5v14M5 12h14"/>,
  arrow: <path d="M4 12h15m-6-6 6 6-6 6"/>,
  wallet: <><rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3 9V6l13-3v3m1 7h4"/></>,
  shield: <><path d="M12 3 20 6v5c0 5-4 8-8 10-4-2-8-5-8-10V6z"/><path d="m9 12 2 2 4-4"/></>,
}

export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

export function Logo() {
  return <span className="logo"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M4 16h16M6 12h9l3-3M8 8h4l2-2" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/>
  </svg></span>
}
