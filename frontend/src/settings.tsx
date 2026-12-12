import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Form, Input, InputNumber } from 'antd'
import { request, send } from './api'
import { pct, time } from './format'
import type { Parameters, Profile } from './types'
import { ErrorNote, Header, Loading, Panel } from './ui'

const ratios: Record<string, string> = {
  first_risk: '首次建仓风险', symbol_risk: '单标的成本风险上限', portfolio_risk: '组合开放风险上限',
  industry_risk: '同行业开放风险上限', symbol_capital: '单标的资金占比上限', total_capital: '账户资金使用率上限',
  drawdown_warning: '回撤预警', drawdown_block: '暂停新增风险阈值',
}
const model: Record<string, string> = { atr_period: 'ATR 周期', stop_multiple: '初始止损（N）', add_interval: '加仓间隔（N）', max_units: '最大 Unit 数量' }
const fees: Record<string, string> = {
  commission: '佣金费率', minimum_commission: '最低佣金（元）', transfer: '过户费率', stamp_duty: '卖出印花税率', slippage: '双向滑点比例',
}

export function Settings() {
  const client = useQueryClient()
  const history = useQuery({ queryKey: ['profiles'], queryFn: () => request<Profile[]>('/risk/profiles') })
  const latest = history.data?.[0]
  const save = useMutation({
    mutationFn: (payload: { parameters: Parameters; reason: string }) => send<Profile>('/risk/profiles', 'POST', payload),
    onSuccess: () => {
      for (const key of ['profiles', 'account', 'portfolio', 'plans', 'indicators']) void client.invalidateQueries({ queryKey: [key] })
    },
  })
  return <>
    <Header title="风控设置" description="维护实验参数版本。启用新版本后，已校验计划释放预占并等待重新校验。" />
    {history.error ? <ErrorNote error={history.error} /> : !latest ? <Loading /> :
      <div className="overview-grid settings-grid">
        <Panel title="新建风险配置版本" extra={<span className="chip">当前 v{latest.id}</span>}>
          {save.error && <ErrorNote error={save.error} />}
          {save.isSuccess && <Alert showIcon type="success" title={`已保存配置 v${save.data.id}`} />}
          <Form layout="vertical" key={latest.id} initialValues={{ ...latest.parameters, reason: '' }}
            onFinish={({ reason, ...parameters }) => save.mutate({ reason, parameters })}>
            <h3>资金与回撤</h3><p className="field-help">百分比使用小数输入，0.005 表示 0.50%。</p>
            <div className="form-grid">{Object.entries(ratios).map(([field, label]) => <Form.Item key={field} name={field} label={label} rules={[{ required: true }]}>
              <InputNumber stringMode min="0" max="1" step="0.001" /></Form.Item>)}</div>
            <h3>头寸模型</h3><div className="form-grid">{Object.entries(model).map(([field, label]) => {
              const integer = field === 'atr_period' || field === 'max_units'
              return <Form.Item key={field} name={field} label={label} rules={[{ required: true }]}>
                <InputNumber<string | number> stringMode={!integer} min={integer ? 1 : '0.01'} step={integer ? 1 : '0.1'} max={field === 'max_units' ? 4 : undefined} /></Form.Item>
            })}</div>
            <h3>费用</h3><div className="form-grid">{Object.entries(fees).map(([field, label]) => <Form.Item key={field} name={['fees', field]} label={label} rules={[{ required: true }]}>
              <InputNumber stringMode min="0" step={field === 'minimum_commission' ? '0.01' : '0.00001'} /></Form.Item>)}</div>
            <Form.Item name="reason" label="修改原因" rules={[{ required: true, whitespace: true, message: '请填写修改原因' }]}><Input.TextArea maxLength={500} /></Form.Item>
            <Button type="primary" htmlType="submit" loading={save.isPending}>保存新版本</Button>
          </Form>
        </Panel>
        <Panel title="变更历史">
          <div className="version-list">{(history.data ?? []).map(version => <details key={version.id} open={version.id === latest.id}>
            <summary><strong>v{version.id}</strong> {version.reason}</summary><p className="muted">{time(version.created_at)}{version.previous_id && ` · 基于 v${version.previous_id}`}</p>
            <dl className="details columns">{Object.entries(ratios).map(([key, label]) =>
              <div key={key}><dt>{label}</dt><dd>{pct(String(version.parameters[key]))}</dd></div>)}
              {Object.entries(model).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{String(version.parameters[key])}</dd></div>)}
              {Object.entries(fees).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{String((version.parameters.fees as Record<string, string>)[key])}</dd></div>)}</dl>
          </details>)}</div>
        </Panel>
      </div>}
  </>
}
