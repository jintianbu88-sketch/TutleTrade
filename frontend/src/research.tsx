import { lazy, Suspense, useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Select, Tabs } from 'antd'
import { useMutation, useQuery } from '@tanstack/react-query'
import { downloadScoped, request, send } from './api'
import { fixed, money, pct, shares, time } from './format'
import { Empty, ErrorNote, Header, Loading, Panel } from './ui'
import type { Series } from './research-chart'

const ResearchChart = lazy(() => import('./research-chart'))
const TABS = [
  ['summary', '绩效总览'], ['equity', '资金曲线'], ['distribution', 'R 倍数'], ['pyramiding', '加仓研究'],
  ['attribution', '策略归因'], ['execution-quality', '执行质量'], ['sample-quality', '样本可靠性'], ['report', '研究报告'],
] as const
type Tab = typeof TABS[number][0]
type DataRow = Record<string, unknown>
type Ratio = { value: string | null; status: string }
type Envelope<T = DataRow> = {
  calculation_version: string; data_revision: string; as_of: string | null; sample_count: number; excluded_count: number
  excluded_reasons: Record<string, number>; warnings: string[]; metric_definition: string; filter_conditions: Record<string, unknown>
  data_completeness: { scope: string; money_valid: number; r_valid: number }; data: T
}
type Summary = {
  net_pnl: string | null; completed: number; winners: number; losers: number; ties: number; win_rate: string | null
  mean_r: string | null; cumulative_r: string | null; amount_pf: Ratio; r_pf: Ratio; amount_payoff: Ratio; r_payoff: Ratio
  break_even_win_rate: string | null; gross_profit: string; gross_loss: string; median_r: string | null; std_r: string | null
}
type EquityRow = { day: string; equity: string | null; nav: string | null; cumulative_pnl: string | null; daily_return: string | null;
  realized_pnl: string | null; unrealized_pnl: string | null; open_risk: string | null; cost_risk: string | null; capital: string | null }
type Group = Summary & { label: string; trade_ids: number[]; reliability_warning: boolean }
const scopes: Record<string, string> = { test: '合成测试数据', real: '真实账户', simulation: '模拟实验账户', backtest: '历史回测账户' }
const dimensions: Record<string, string> = {
  entry_strategy: '入场策略', exit_strategy: '退出策略', strategy_version: '策略版本', risk_profile_version: '风控版本',
  industry: '行业', board: '板块', atr_range: 'ATR 波动率', holding_period: '持仓周期', add_count: '加仓次数',
  market_regime: '入场市场环境', entry_month: '入场月份', exit_month: '退出月份', tags: '用户标签', rule_compliance: '规则执行',
}
const ratioFormat = (x?: Ratio) => x?.status === 'positive_infinity' ? '+∞' : fixed(x?.value)
const numberOrNull = (value: unknown) => value == null ? null : Number(value)
const raw = (value: unknown) => JSON.stringify(value, null, 2)

function Metric({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return <article className="summary-card"><div>{label}</div><strong>{value}</strong>{detail && <small>{detail}</small>}</article>
}

function table<T>({ rows, columns }: { rows: T[]; columns: { label: string; cell: (row: T) => React.ReactNode }[] }) {
  return <div className="table-wrap"><table><thead><tr>{columns.map(col => <th key={col.label}>{col.label}</th>)}</tr></thead>
    <tbody>{rows.map((row,i) => <tr key={i}>{columns.map(col => <td key={col.label}>{col.cell(row)}</td>)}</tr>)}</tbody></table></div>
}

function ChartPanel({ title, dates, series }: { title: string; dates: string[]; series: Series[] }) {
  return <Panel title={title}><Suspense fallback={<Loading />}><ResearchChart title={title} dates={dates} series={series} /></Suspense>
    <details><summary>查看图表数值</summary><pre className="research-raw">{raw({ dates, series })}</pre></details></Panel>
}

function SummaryPanel({ summary, path }: { summary: Summary; path: string }) {
  const drawdown = useQuery({ queryKey: ['research-drawdown', path], queryFn: () => request<Envelope<{ maximum: string | null; period_return: string | null }>>('/statistics/drawdown'+path) })
  return <>
    <div className="summary-grid research-totals">
      <Metric label="已实现净盈亏" value={money(summary.net_pnl)} detail={`盈 ${summary.winners} · 亏 ${summary.losers} · 平 ${summary.ties}`}/>
      <Metric label="账户区间收益率" value={pct(drawdown.data?.data.period_return)} detail="基于收盘份额净值"/>
      <Metric label="完成交易胜率" value={pct(summary.win_rate)} detail="含盈亏平衡交易"/>
      <Metric label="平均 R / 数学期望" value={fixed(summary.mean_r)} detail={`累计 R ${fixed(summary.cumulative_r)}`}/>
    </div>
    {drawdown.error && <ErrorNote error={drawdown.error} />}
    <div className="summary-grid research-totals">
      <Metric label="金额盈利因子" value={ratioFormat(summary.amount_pf)} detail={`金额盈亏比 ${ratioFormat(summary.amount_payoff)}`}/>
      <Metric label="R 盈利因子" value={ratioFormat(summary.r_pf)} detail={`R 盈亏比 ${ratioFormat(summary.r_payoff)}`}/>
      <Metric label="最大回撤" value={pct(drawdown.data?.data.maximum)} detail="外部现金流调整后"/>
      <Metric label="盈亏平衡胜率" value={pct(summary.break_even_win_rate)} detail="非平局条件下"/>
    </div>
  </>
}

function EquityPanel({ data, path }: { data: DataRow; path: string }) {
  const [annual, setAnnual] = useState(252)
  const [riskFree, setRiskFree] = useState('0')
  const points = data.points as EquityRow[]
  const drawdowns=useQuery({ queryKey:['research-drawdown',path,annual,riskFree],queryFn:()=>request<Envelope>('/statistics/drawdown'+path+'&annual='+annual+'&risk_free='+encodeURIComponent(riskFree)) })
  if (!points.length) return <Empty>暂无收盘账户快照</Empty>
  const dates=points.map(row=>row.day)
  const series=(name:string,key:keyof EquityRow):Series=>({ name,values:points.map(p=>numberOrNull(p[key])) })
  const dd=drawdowns.data?.data
  const downs=(dd?.series ?? []) as {day:string;drawdown:string|null}[]
  return <div className="overview-grid">
    <ChartPanel title="账户权益与资金占用" dates={dates} series={[series('账户权益','equity'),series('持仓占用','capital')]}/>
    <ChartPanel title="资金流调整后净值" dates={dates} series={[series('份额净值','nav')]}/>
    <ChartPanel title="累计、已实现与未实现盈亏" dates={dates} series={[series('累计','cumulative_pnl'),series('已实现','realized_pnl'),series('未实现','unrealized_pnl')]}/>
    <ChartPanel title="成本与开放风险" dates={dates} series={[series('成本风险','cost_risk'),series('开放风险','open_risk')]}/>
    {drawdowns.error && <ErrorNote error={drawdowns.error}/>}
    {downs.length>0 && <ChartPanel title="回撤路径（%）" dates={downs.map(d=>d.day)} series={[{name:'回撤',values:downs.map(d=>d.drawdown==null?null:Number(d.drawdown)*100)}]}/>}
    <Panel title="日度风险调整收益">
      <div className="inline-actions">
        <label>年化交易日 <InputNumber aria-label="年化交易日" value={annual} min={1} max={366} onChange={value=>{ if (value) setAnnual(value) }}/></label>
        <label>年无风险利率 <InputNumber aria-label="年无风险利率" value={riskFree} stringMode min="-.99" max="1" step=".001" onChange={value=>{ if (value!==null) setRiskFree(value) }}/></label>
      </div>
      <dl className="details columns">{[['当前回撤',pct(dd?.current as string)],['最大回撤',pct(dd?.maximum as string)],
        ['Sharpe',ratioFormat(dd?.sharpe as Ratio)],['Sortino',ratioFormat(dd?.sortino as Ratio)],
        ['Calmar',ratioFormat(dd?.calmar as Ratio)],['年化收益',pct(dd?.annual_return as string)],
        ['最长回撤（日）',shares(dd?.max_duration_days as number)],['水下交易日',shares(dd?.underwater_sessions as number)]]
        .map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      {dd?.annual_hidden === true && <p className="field-help">有效日度估值不足一个完整年度或存在缺口，年化收益与 Calmar 暂不展示。</p>}
    </Panel>
  </div>
}

function DistributionPanel({ data, path }: { data: DataRow; path: string }) {
  const [width, setWidth] = useState('20')
  const rolling=useQuery({queryKey:['research-rolling',path],queryFn:()=>request<Envelope>('/statistics/rolling'+path)})
  const tail=useQuery({queryKey:['research-tail',path],queryFn:()=>request<Envelope>('/statistics/tail-contribution'+path)})
  const counts=data.bins as {label:string;count:number}[]
  const curve=data.cumulative as {exit_time:string;cumulative_r:string}[]
  const quantiles=data.quantiles as Record<string,string>
  const tailData=tail.data?.data
  const windows=(rolling.data?.data[width]??[]) as { exit_time:string;mean_r:string }[]
  return <div className="overview-grid">
    <ChartPanel title="R 倍数直方图" dates={counts.map(x=>x.label)} series={[{name:'交易数',kind:'bar',values:counts.map(x=>x.count)}]}/>
    <ChartPanel title="累计 R" dates={curve.map(x=>x.exit_time.slice(0,10))} series={[{name:'累计 R',values:curve.map(x=>Number(x.cumulative_r))}]}/>
    <ChartPanel title="R 分位箱线图" dates={['R 倍数']} series={[{name:'最小 / Q1 / 中位 / Q3 / 最大',kind:'boxplot',
      values:curve.length ? [['0','0.25','0.5','0.75','1'].map(key=>Number(quantiles[key]))] : []}]}/>
    <div className="lifecycle-stack">
      <Select aria-label="滚动交易窗口" className="group-select" value={width} onChange={setWidth}
        options={[{value:'20',label:'滚动 20 笔'},{value:'50',label:'滚动 50 笔'}]}/>
      <ChartPanel title={`滚动 ${width} 笔 R 期望`} dates={windows.map(x=>x.exit_time.slice(0,10))} series={[{name:'平均 R',values:windows.map(x=>Number(x.mean_r))}]}/>
    </div>
    {tailData && <Panel title="长尾盈利贡献">
      {table({rows:['top_one','top_five','top_tenth','above_5r','above_10r'] as const,columns:[
        {label:'区间',cell:k=>({top_one:'首笔盈利',top_five:'前五笔',top_tenth:'前10%',above_5r:'≥5R',above_10r:'≥10R'}[k])},
        {label:'金额',cell:k=>money((tailData[k] as {amount:string}).amount)},
        {label:'占总正盈利',cell:k=>pct((tailData[k] as {gross_share:string}).gross_share)},
        {label:'占净盈亏',cell:k=>pct((tailData[k] as {net_share:string}).net_share)},
      ]})}</Panel>}
    <Panel title="分布与稳健性">
      <dl className="details columns">{[['偏度',fixed(data.skewness as string)],['超额峰度',fixed(data.excess_kurtosis as string)],
        ['去最大赢家后期望',fixed(tailData?.expectancy_without_max as string)],['去最大输家后期望',fixed(tailData?.expectancy_without_min as string)]]
        .map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    </Panel>
  </div>
}

function GroupTable({ groups, drill }: { groups: Group[]; drill: (id:number)=>void }) {
  return table({rows:groups,columns:[
    {label:'分组',cell:g=><>{g.label}{g.reliability_warning && <small>小样本</small>}</>},{label:'样本',cell:g=>g.completed},
    {label:'净盈亏',cell:g=>money(g.net_pnl)},{label:'胜率',cell:g=>pct(g.win_rate)},{label:'平均 R',cell:g=>fixed(g.mean_r)},
    {label:'金额 / R 盈亏比',cell:g=>`${ratioFormat(g.amount_payoff)} / ${ratioFormat(g.r_payoff)}`},
    {label:'金额 / R 盈利因子',cell:g=>`${ratioFormat(g.amount_pf)} / ${ratioFormat(g.r_pf)}`},
    {label:'原始交易',cell:g=><Select className="group-select" aria-label={g.label+' 原始交易'} placeholder="查看交易" value={undefined}
      onChange={drill} options={g.trade_ids.map(id=>({value:id,label:`交易 #${id}`}))}/>},
  ]})
}

function SamplePanel({ data, path }: { data:DataRow;path:string }) {
  const resample=useMutation({mutationFn:(values:DataRow)=>send<Envelope>('/research/bootstrap'+path,'POST',values)})
  const result=resample.data?.data
  return <div className="overview-grid">
    <Panel title="样本可靠性" extra={<span className="chip">{String(data.stage)}</span>}>
      <dl className="details columns">
        <div><dt>有效 R 样本</dt><dd>{String(data.r_count)}</dd></div><div><dt>R 均值标准误</dt><dd>{fixed(data.standard_error as number)}</dd></div>
        <div><dt>均值近似区间</dt><dd>{(data.approximate_ci as number[]|null)?.map(fixed).join(' – ')??'样本不足'}</dd></div>
        <div><dt>Wilson 胜率区间</dt><dd>{(data.wilson_95 as number[]|null)?.map(x=>pct(x)).join(' – ')??'样本不足'}</dd></div>
      </dl><ul>{(data.assumptions as string[]).map(x=><li key={x}>{x}</li>)}</ul>
    </Panel>
    <Panel title="Bootstrap 95% 均值区间">
      {resample.error && <ErrorNote error={resample.error}/>}
      {result && <Alert showIcon type={result.status==='defined'?'success':'warning'}
        title={result.status==='defined' ? (result.interval as number[]).map(value=>fixed(value)).join(' – ') : '样本不足，无法报告区间'}/>}
      <Form layout="vertical" initialValues={{ iterations:10000,seed:42,block:5,method:'iid',series:'trade_r' }} onFinish={resample.mutate}>
        <div className="form-grid">
          <Form.Item label="样本序列" name="series"><Select options={[{value:'trade_r',label:'交易 R'},{value:'daily_return',label:'日度收益'}]}/></Form.Item>
          <Form.Item label="重采样方式" name="method"><Select options={[{value:'iid',label:'有放回抽样'},{value:'block',label:'时间分块'}]}/></Form.Item>
          <Form.Item label="重采样次数" name="iterations"><InputNumber min={100} max={20000}/></Form.Item>
          <Form.Item label="随机种子" name="seed"><InputNumber precision={0}/></Form.Item>
          <Form.Item label="块长度" name="block"><InputNumber min={2} max={60}/></Form.Item>
        </div><Button type="primary" htmlType="submit" loading={resample.isPending}>计算区间</Button>
      </Form>
    </Panel>
  </div>
}

export function Research() {
  const [tab,setTab]=useState<Tab>('summary')
  const [filters,setFilters]=useState<Record<string,string>>({})
  const [dimension,setDimension]=useState('entry_strategy')
  const [period,setPeriod]=useState('cumulative')
  const [tradeId,setTradeId]=useState<number>()
  const exportReport=useMutation({mutationFn:(format:string)=>downloadScoped('/export'+path+'&metric=report&period='+period+'&format='+format,'tutle-research.'+format)})
  const params=new URLSearchParams(Object.entries(filters).filter(([,value])=>value))
  const path='?'+params.toString()
  const endpoint=tab==='sample-quality'?'/research/sample-quality':tab==='report'?'/reports/'+period:'/statistics/'+tab
  const query=useQuery({queryKey:['research',endpoint,path,dimension],queryFn:({signal})=>request<Envelope>(endpoint+path+(tab==='attribution'?'&dimension='+dimension:''),{signal})})
  const drill=useQuery({queryKey:['research-trade',tradeId],queryFn:()=>request<DataRow>('/trades/'+tradeId),enabled:!!tradeId})
  const response=query.data
  const data=response?.data
  return <>
    <Header title="研究中心" description="检验交易优势、资金路径和样本可靠性。" action={response && <span className="chip research-scope">{scopes[response.data_completeness.scope]}</span>}/>
    <div className="lifecycle-stack research-workspace">
      <Panel title="研究范围" extra={<span className="muted">交易按退出日 · 权益按估值日</span>}>
        <Form layout="vertical" onFinish={setFilters}>
          <div className="form-grid dense-grid">
            <Form.Item name="start" label="起始日期"><Input type="date"/></Form.Item>
            <Form.Item name="end" label="结束日期"><Input type="date"/></Form.Item>
            <Form.Item name="strategy_version" label="策略版本"><Input placeholder="如 turtle/v1"/></Form.Item>
            <Form.Item name="risk_profile_version" label="风控配置版本"><Input inputMode="numeric"/></Form.Item>
            <Form.Item name="industry" label="行业"><Input/></Form.Item>
            <Form.Item name="tag" label="用户标签"><Input/></Form.Item>
          </div><Button htmlType="submit" type="primary">应用筛选</Button>
        </Form>
      </Panel>
      <Tabs activeKey={tab} onChange={key=>{setTab(key as Tab);setTradeId(undefined)}}
        items={TABS.map(([key,label])=>({key,label}))}/>
      {tab==='attribution' && <Select className="group-select" aria-label="归因维度" value={dimension} onChange={setDimension}
        options={Object.entries(dimensions).map(([value,label])=>({value,label}))}/>}
      {tab==='report' && <div className="inline-actions"><Select aria-label="报告周期" value={period} onChange={setPeriod}
        options={[{value:'weekly',label:'周度'},{value:'monthly',label:'月度'},{value:'cumulative',label:'累计'}]}/>
        {['csv','json','html'].map(format=><Button key={format} loading={exportReport.isPending} onClick={()=>exportReport.mutate(format)}>{format.toUpperCase()} 导出</Button>)}
        {exportReport.error && <ErrorNote error={exportReport.error}/>}</div>}
      {query.isPending && <Loading/>}
      {query.error && <ErrorNote error={query.error} retry={()=>void query.refetch()}/>}
      {response && <Panel title="样本与数据质量" extra={<span className="muted">修订 {response.data_revision.slice(0,10)}</span>}>
        <div className="research-evidence"><span>本指标 {response.sample_count} 笔／日</span><span>金额有效 {response.data_completeness.money_valid}</span>
          <span>R 有效 {response.data_completeness.r_valid}</span><span>排除 {response.excluded_count}</span>
          <span>截至 {time(response.as_of)}</span></div>
        <p>{response.metric_definition}</p>
        {Object.entries(response.excluded_reasons).map(([key,value])=><span className="chip" key={key}>{key} {value}</span>)}
        {response.warnings.length>0 && <p className="field-help">{response.warnings.join('。')}</p>}
      </Panel>}
      {response && data && <>
        {response.sample_count===0 && <Panel title="当前筛选"><Empty>暂无符合条件的有效研究样本</Empty></Panel>}
        {tab==='summary' && <SummaryPanel summary={data as unknown as Summary} path={path}/>}
        {tab==='equity' && <EquityPanel data={data} path={path}/>}
        {tab==='distribution' && <DistributionPanel data={data} path={path}/>}
        {tab==='sample-quality' && <SamplePanel data={data} path={path}/>}
        {(tab==='attribution' || tab==='pyramiding') && <Panel title={tab==='attribution'?'分组绩效':'加仓次数分组'}>
          {Boolean(data.overlapping_groups) && <Alert type="info" title="标签分组可重叠，分组样本数不可相加"/>}
          {tab==='pyramiding' && <Alert type="info" title={String(data.warning)}/>}
          <GroupTable groups={data.groups as Group[]} drill={setTradeId}/>
        </Panel>}
        {tab==='pyramiding' && <Panel title="FIFO Unit 盈亏归因">
          {table({rows:(data.trades as {trade_id:number;units:DataRow[]}[]).flatMap(row=>row.units.map(unit=>({...unit,trade_id:row.trade_id} as DataRow))),
            columns:[{label:'交易',cell:r=>String(r.trade_id)},{label:'Unit',cell:r=>String(r.unit)},
              ...[['买入金额','buy'],['卖出金额','sell'],['费用','fees'],['公司行为','corporate_cash'],['净盈亏','net_pnl'],['峰值资金占用','max_capital']]
                .map(([label,key])=>({label,cell:(r:DataRow)=>money(r[key] as string)}))]})}
        </Panel>}
        {tab==='execution-quality' && <Panel title="执行与成本">
          <dl className="details columns">
            <div><dt>实际手续费</dt><dd>{money(data.total_fees as string)}</dd></div><div><dt>相对买入金额的费用</dt><dd>{pct(data.fees_over_buy_amount as string)}</dd></div>
            <div><dt>规则执行率</dt><dd>{pct(data.compliance_rate as string)}</dd></div><div><dt>无法评估</dt><dd>{String(data.unevaluated)}</dd></div>
            <div><dt>超风险事件</dt><dd>{String(data.over_risk_events)}</dd></div><div><dt>T+1 与跌停执行限制</dt><dd>{String(data.t_plus_one_events)} / {String(data.limit_down_events)}</dd></div>
          </dl></Panel>}
        {tab==='report' && <Panel title="报告结论">
          <ul>{(data.headlines as string[]).map(line=><li key={line}>{line}</li>)}</ul>
          <h3>待检验假设</h3><ul>{(data.hypotheses as string[]).map(line=><li key={line}>{line}</li>)}</ul>
        </Panel>}
        {tradeId && <Panel title={`原始交易 #${tradeId}`}>{drill.error ? <ErrorNote error={drill.error}/> : drill.isPending ? <Loading/> : <pre className="research-raw">{raw(drill.data)}</pre>}</Panel>}
        <Panel title="原始数值"><details><summary>显示本页数据与计算版本</summary><pre className="research-raw">{raw(response)}</pre></details></Panel>
      </>}
    </div>
  </>
}
