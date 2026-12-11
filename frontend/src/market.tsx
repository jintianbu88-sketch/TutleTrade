import { lazy, Suspense, useState } from 'react'
import { Alert, Button, Form, Input, Modal, Select } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { request, send } from './api'
import { fixed, marketTone, pct, time } from './format'
import type { Instrument, Metrics, Snapshot, Watch } from './types'
import { Empty, ErrorNote, Header, Icon, Loading, Panel } from './ui'

const DailyChart = lazy(() => import('./chart'))
export const sourceName: Record<string, string> = { akshare: 'AKShare · 东方财富', akshare_tencent: 'AKShare · 腾讯', hithink: '同花顺', 'synthetic-test': '合成测试行情' }
export const tradeStatus: Record<string, string> = { TRADING: '正常交易', SUSPENDED: '停牌', ST: 'ST 风险', DELISTING: '退市风险', UNKNOWN: '待核验' }
const adjustmentName: Record<string, string> = { raw: '不复权', qfq: '前复权', hfq: '后复权' }

type WatchForm = { reason: string; entry_condition: string; tags: string[]; note: string }

export function Market({ onPlan }: { onPlan: (symbol: string) => void }) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Instrument>()
  const [provider, setProvider] = useState('')
  const [adjustment, setAdjustment] = useState('raw')
  const [filter, setFilter] = useState('')
  const [sort, setSort] = useState('created')
  const [editor, setEditor] = useState<{ symbol: string; item?: Watch }>()
  const [form] = Form.useForm<WatchForm>()
  const client = useQueryClient()
  const search = useQuery({ queryKey: ['search', query], queryFn: () => request<Instrument[]>('/instruments/search?q=' + encodeURIComponent(query)) })
  const symbol = selected?.symbol ?? ''
  const code = '/market/' + symbol
  const source = provider ? '?provider=' + provider : ''
  const metrics = useQuery({ queryKey: ['indicators', symbol, provider], queryFn: () => request<Metrics>(code + '/indicators' + source), enabled: !!symbol })
  const bars = useQuery({ queryKey: ['bars', symbol, adjustment, provider],
    queryFn: () => request<Snapshot>(code + '/bars?adjustment=' + adjustment + (provider ? '&provider=' + provider : '')), enabled: !!symbol })
  const watch = useQuery({ queryKey: ['watch', filter, sort], queryFn: () => request<Watch[]>('/watchlist?q=' + encodeURIComponent(filter) + '&sort=' + sort) })
  const save = useMutation({
    mutationFn: (values: WatchForm) => editor?.item
      ? send<Watch>('/watchlist/' + editor.item.id, 'PATCH', values)
      : send<Watch>('/watchlist', 'POST', { symbol: editor?.symbol, ...values }),
    onSuccess: () => { setEditor(undefined); void client.invalidateQueries({ queryKey: ['watch'] }) },
  })
  const remove = useMutation({ mutationFn: (id: number) => send('/watchlist/' + id, 'DELETE'),
    onSuccess: () => void client.invalidateQueries({ queryKey: ['watch'] }) })
  function open(code: string, item?: Watch) {
    save.reset()
    form.setFieldsValue(item ?? { reason: '', entry_condition: '', tags: [], note: '' })
    setEditor({ symbol: code, item })
  }
  const m = metrics.data
  return <>
    <Header title="行情与观察池" description="检索沪深证券、查看已完成日线，并记录入场观察。" />
    <div className="market-grid">
      <Panel title="证券搜索">
        <Input allowClear aria-label="股票代码或名称" placeholder="输入股票代码或名称" value={query} onChange={event => setQuery(event.target.value)} />
        {search.error ? <ErrorNote error={search.error} /> : search.isPending ? <Loading /> :
          <div className="search-results">{search.data.map(item => <button key={item.symbol} type="button"
            className={symbol === item.symbol ? 'selected' : ''} onClick={() => setSelected(item)}>
            <span><strong>{item.name}</strong><small>{item.symbol} · {item.exchange}</small></span><Icon name="arrow" size={15} />
          </button>)}{search.data.length === 0 && <Empty>未找到证券</Empty>}</div>}
      </Panel>
      <Panel title={selected ? selected.name + ' · ' + selected.symbol : '日线行情'} extra={selected && <div className="inline-actions">
        <Button size="small" onClick={() => open(symbol)}>加入观察池</Button><Button size="small" type="primary" onClick={() => onPlan(symbol)}>制定计划</Button>
      </div>}>
        {selected ? <>
          <div className="market-controls">
            <Select aria-label="行情源" value={provider} onChange={setProvider} options={[{ value: '', label: '默认行情源' }, { value: 'akshare', label: 'AKShare · 东方财富' }, { value: 'akshare_tencent', label: 'AKShare · 腾讯' }, { value: 'hithink', label: '同花顺' }]} />
            <Select aria-label="复权方式" value={adjustment} onChange={setAdjustment}
              options={Object.entries(adjustmentName).map(([value, label]) => ({ value, label }))} />
            <span className="chip">{selected.exchange} · {selected.board === 'MAIN' ? '主板' : '板块待核验'}</span>
            <span className="chip">{selected.industry ?? '行业待核验'}</span>
          </div>
          {metrics.error && <ErrorNote error={metrics.error} retry={() => void metrics.refetch()} />}
          {m && <>
            <div className="quote"><strong>{fixed(m.price)}</strong><span className={marketTone(m.change)}>{pct(m.change, true)}</span>
              <span className="chip">{tradeStatus[m.trading_status] ?? m.trading_status}</span></div>
            <div className="muted quote-source">{sourceName[m.provider] ?? m.provider} · 不复权指标 · 行情日 {m.date} · 更新 {time(m.as_of)}</div>
            {!m.complete && <Alert type="warning" showIcon title="行情过期或指标、成交量不完整" />}
          </>}
          {bars.isPending ? <Loading /> : bars.error ? <ErrorNote error={bars.error} retry={() => void bars.refetch()} /> :
            <><div className="chart-caption"><strong>日 K 线与成交量</strong><span>{sourceName[bars.data.provider] ?? bars.data.provider} · {adjustmentName[bars.data.adjustment]}</span></div>
              <Suspense fallback={<Loading />}><DailyChart bars={bars.data.bars} /></Suspense></>}
          {m && <dl className="details metrics">
            <div><dt>ATR{m.atr_period}</dt><dd>{fixed(m.atr)}</dd></div><div><dt>ATR / 价格</dt><dd>{pct(m.atr_ratio)}</dd></div>
            <div><dt>MA20</dt><dd>{fixed(m.ma20)}</dd></div><div><dt>MA60</dt><dd>{fixed(m.ma60)}</dd></div>
            <div><dt>前20日最高</dt><dd>{fixed(m.prior_high20)}</dd></div><div><dt>前20日最低</dt><dd>{fixed(m.prior_low20)}</dd></div>
          </dl>}
        </> : <Empty>选择一只证券查看日线和指标</Empty>}
      </Panel>
      <Panel title="观察池" className="wide" extra={<div className="inline-actions">
        <Input aria-label="筛选观察池" placeholder="筛选观察池" value={filter} onChange={event => setFilter(event.target.value)} allowClear />
        <Select aria-label="观察池排序" value={sort} onChange={setSort} options={[{ value: 'created', label: '添加时间' }, { value: 'symbol', label: '代码' }, { value: 'name', label: '名称' }]} />
      </div>}>
        {remove.error && <ErrorNote error={remove.error} />}
        {watch.error ? <ErrorNote error={watch.error} /> : watch.isPending ? <Loading /> : watch.data.length === 0 ? <Empty>暂无符合条件的观察项</Empty> :
          <div className="table-wrap"><table><thead><tr><th>证券</th><th>关注原因 / 入场条件</th><th>标签 / 备注</th><th>添加时间</th><th>操作</th></tr></thead>
            <tbody>{watch.data.map(item => <tr key={item.id}><td><Button type="link" onClick={() => setSelected(item.instrument)}>{item.instrument.name} {item.symbol}</Button></td>
              <td>{item.reason || '—'}<small>{item.entry_condition}</small></td><td>{item.tags.join('、') || '—'}<small>{item.note}</small></td><td>{time(item.created_at)}</td>
              <td><Button size="small" onClick={() => open(item.symbol, item)}>编辑</Button> <Button danger size="small" onClick={() => remove.mutate(item.id)}>移除</Button></td></tr>)}</tbody>
          </table></div>}
      </Panel>
    </div>
    <Modal title={(editor?.item ? '编辑观察项' : '加入观察池') + (editor ? ' · ' + editor.symbol : '')}
      open={!!editor} onCancel={() => setEditor(undefined)} onOk={() => form.submit()} okText="保存观察项" cancelText="取消" confirmLoading={save.isPending}>
      {save.error && <ErrorNote error={save.error} />}
      <Form form={form} layout="vertical" onFinish={values => save.mutate(values)}>
        <Form.Item name="reason" label="关注原因"><Input.TextArea /></Form.Item>
        <Form.Item name="entry_condition" label="入场条件"><Input /></Form.Item>
        <Form.Item name="tags" label="研究标签"><Select mode="tags" tokenSeparators={[',', '，']} /></Form.Item>
        <Form.Item name="note" label="备注"><Input.TextArea /></Form.Item>
      </Form>
    </Modal>
  </>
}
