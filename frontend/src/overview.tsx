import { useQuery } from '@tanstack/react-query'
import { Button, Progress } from 'antd'
import { request } from './api'
import { fixed, money, pct, time } from './format'
import type { Account, Ledger, Plan, Portfolio } from './types'
import { Empty, ErrorNote, Header, Icon, Loading, Panel } from './ui'

export const planStatus = { DRAFT: '草稿', VALIDATED: '已校验', PARTIALLY_FILLED: '部分成交', FILLED: '已成交', CANCELLED: '已取消', EXPIRED: '已过期' }

export function Overview({ go }: { go: (view: 'plans' | 'market') => void }) {
  const account = useQuery({ refetchInterval: 30000, queryKey: ['account'], queryFn: () => request<Account>('/account/summary') })
  const portfolio = useQuery({ refetchInterval: 30000, queryKey: ['portfolio'], queryFn: () => request<Portfolio>('/risk/portfolio') })
  const flows = useQuery({ queryKey: ['ledger'], queryFn: () => request<Ledger[]>('/account/ledger') })
  const plans = useQuery({ queryKey: ['plans'], queryFn: () => request<Plan[]>('/plans') })
  const data = account.data
  const exposure = portfolio.data
  const ratio = exposure?.portfolio_utilization
  return <>
    <Header title="账户总览" description="查看实验账户资金、计划预占和组合风险。"
      action={<Button type="primary" icon={<Icon name="plus" />} onClick={() => go('plans')}>新建交易计划</Button>} />
    {account.error && <ErrorNote error={account.error} retry={() => void account.refetch()} />}
    {account.isPending && <Loading />}
    <div className="summary-grid">
      <article className="summary-card equity"><span className="summary-icon"><Icon name="wallet" /></span><div>账户权益</div>
        <strong>{money(data?.equity)}</strong><small>{data && !data.complete ? '最近可用权益 · 风险待核对' : '人民币 · 实验账户'}</small></article>
      <article className="summary-card"><span className="summary-icon"><Icon name="overview" /></span><div>可用资金</div>
        <strong>{money(data?.available)}</strong><small>冻结资金 {money(data?.frozen)}</small></article>
      <article className="summary-card"><span className="summary-icon"><Icon name="plans" /></span><div>计划预占</div>
        <strong>{money(data?.reserved)}</strong><small>账户现金 {money(data?.cash)}</small></article>
      <article className="summary-card"><span className="summary-icon"><Icon name="shield" /></span><div>首次建仓风险预算</div>
        <strong>{money(data?.risk_budget)}</strong><small>账户回撤 {pct(data?.drawdown)}</small></article>
    </div>
    {data && !data.complete && <ErrorNote error="账户或持仓数据不完整，暂停新增风险。" />}
    <div className="overview-grid">
      <Panel title="组合风险" extra={<span className="chip">配置 v{data?.profile_id ?? '—'}</span>}>
        {portfolio.error ? <ErrorNote error={portfolio.error} /> : <>
          <div className="progress-label"><span>组合开放风险占用</span><strong>{pct(ratio)}</strong></div>
          <Progress percent={Math.min(100, Number(ratio ?? 0) * 100)} showInfo={false} strokeColor="#1458d6" />
          <dl className="details columns">
            <div><dt>实际持仓风险</dt><dd>{data?.complete ? money(exposure?.position_risk) : '待核对'}</dd></div>
            <div><dt>计划开放风险</dt><dd>{money(exposure?.planned_risk)}</dd></div>
            <div><dt>组合上限</dt><dd>{money(exposure?.portfolio_limit)}</dd></div>
            <div><dt>剩余额度</dt><dd>{money(data?.remaining_portfolio_risk)}</dd></div>
          </dl>
          {Object.entries(exposure?.industry_risk ?? {}).length > 0 && <div className="industry-list">
            {Object.entries(exposure?.industry_risk ?? {}).map(([name, value]) => <span key={name} className="chip">{name} {money(value)}</span>)}
          </div>}
        </>}
      </Panel>
      <Panel title="最近交易计划" extra={<Button type="link" onClick={() => go('plans')}>查看计划 <Icon name="arrow" size={14} /></Button>}>
        {plans.error ? <ErrorNote error={plans.error} /> : plans.isPending ? <Loading /> :
          plans.data.length === 0 ? <Empty>暂无交易计划</Empty> : <div className="compact-list">
            {plans.data.slice(0, 4).map(plan => <div key={plan.id}><strong>{plan.symbol}</strong><span>{fixed(plan.spec.entry)} 元</span>
              <span className={'state ' + plan.status.toLowerCase()}>{planStatus[plan.status]}</span></div>)}
          </div>}
      </Panel>
      <Panel title="资金流水" className="wide" extra={<span className="muted">北京时间</span>}>
        {flows.error ? <ErrorNote error={flows.error} /> : flows.isPending ? <Loading /> : <div className="table-wrap"><table>
          <thead><tr><th>时间</th><th>类型</th><th>发生金额</th></tr></thead>
          <tbody>{flows.data.map(item => <tr key={item.id}><td>{time(item.created_at)}</td>
            <td>{item.kind === 'EXPERIMENT_INITIALIZATION' ? '实验账户初始化' : item.kind}</td><td>{money(item.amount)}</td></tr>)}</tbody>
        </table></div>}
      </Panel>
    </div>
  </>
}
