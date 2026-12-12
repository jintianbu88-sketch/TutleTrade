import { lazy, Suspense, useState } from 'react'
import { Alert, Button, Checkbox, Form, Input, InputNumber, Select } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ACCOUNT_STORAGE, downloadScoped, request, selectedAccount, send } from './api'
import { fixed, money, time } from './format'
import { Empty, ErrorNote, Header, Loading, Panel } from './ui'
import type { Snapshot } from './types'

const DailyChart = lazy(() => import('./chart'))
type AccountMode = 'PAPER' | 'LIVE' | 'TEST' | 'REPLAY'
type Account = { id:string; label:string; mode:AccountMode }
const names:Record<AccountMode,string> = { PAPER:'实时模拟',LIVE:'真实成交记录',TEST:'合成测试',REPLAY:'历史回放' }

export function AccountPicker() {
  const accounts=useQuery({ queryKey:['account-menu'],queryFn:()=>request<Account[]>('/accounts',{headers:{'X-Tutle-Account':'default'}}) })
  const selected=selectedAccount()
  const mode=accounts.data?.find(a=>a.id===selected)?.mode
  return <div className="scope-picker">
    {mode && <span className={'chip account-mode '+mode.toLowerCase()}>{mode} · {names[mode]}</span>}
    <Select aria-label="切换账户" value={accounts.data?.some(a=>a.id===selected)?selected:undefined}
      placeholder="选择账户" size="small" onChange={value=>{localStorage.setItem(ACCOUNT_STORAGE,value);window.location.reload()}}
      options={(accounts.data??[]).map(a=>({value:a.id,label:`${a.label} · ${a.mode}`}))}/>
  </div>
}

type DiagnosticsData = { app_version:string;db_version:string;mode:AccountMode;provider:string;
  git_commit:string|null;platform:string;system_version:string;architecture:string;python:string;node:string|null;
  listen:string|null;data_directory:string|null;
  provider_status:string;last_cache_refresh:string|null;latest_quote_day:string|null;last_snapshot:string|null;data_complete:boolean|null;
  last_backup:string|null;unresolved_risk_events:number;reconciliation:{status:string;differences:number};
  daily_job:{day:string;status:string;completed_at:string|null}|null }
type Backup = { id:string;created_at:string;digest:string;revision:string }
type Proof = { status:string; differences:number;checks:{check:string;status:string;reference?:string}[] }

export function Diagnostics() {
  const cache=useQueryClient()
  const [proof,setProof]=useState<Proof>()
  const [backupMessage,setBackupMessage]=useState('')
  const [created,setCreated]=useState('')
  const diagnostic=useQuery({queryKey:['diagnostics'], queryFn:()=>request<DiagnosticsData>('/diagnostics')})
  const backups=useQuery({queryKey:['backups'],queryFn:()=>request<Backup[]>('/diagnostics/backups')})
  const verify=useMutation({mutationFn:()=>request<Proof>('/diagnostics/reconciliation'),onSuccess:setProof})
  const output=useMutation({mutationFn:()=>downloadScoped('/diagnostics/export','tutle-diagnostics.json')})
  const add=useMutation({mutationFn:(values:{label:string})=>send<Account>('/accounts/paper','POST',values),onSuccess:account=>{
    setCreated(account.id)
    void cache.invalidateQueries({queryKey:['account-menu']})
  }})
  const backup=useMutation({mutationFn:(identity?:string)=>identity ?
    send<{restored:boolean;file:string}>(`/diagnostics/backups/${identity}/restore`,'POST') :
    send<{restored?:boolean;file?:string}>('/diagnostics/backups','POST'),
    onSuccess:result=>{
      setBackupMessage(result.restored?'已恢复到独立文件 · '+result.file:'备份已保存并核验')
      void cache.invalidateQueries({queryKey:['backups']})
      void cache.invalidateQueries({queryKey:['diagnostics']})
    },
  })
  const data=diagnostic.data
  return <>
    <Header title="系统诊断" description="核对当前账户的账本、行情缓存、收盘任务与本地备份。"
      action={<Button onClick={()=>output.mutate()}>导出脱敏诊断</Button>}/>
    <div className="overview-grid">
      <Panel title="运行状态" className="wide">
        {diagnostic.error ? <ErrorNote error={diagnostic.error}/> : !data ? <Loading/> : <dl className="details metrics">
          <div><dt>应用 / 数据库版本</dt><dd>{data.app_version} / {data.db_version}</dd></div>
          <div><dt>Git 提交</dt><dd>{data.git_commit?.slice(0,12) || '开发模式或 ZIP 安装'}</dd></div>
          <div><dt>操作系统与架构</dt><dd>{data.platform} {data.system_version} · {data.architecture}</dd></div>
          <div><dt>Python / Node.js</dt><dd>{data.python} / {data.node || '—'}</dd></div>
          <div><dt>监听地址</dt><dd>{data.listen || '开发模式'}</dd></div>
          <div><dt>个人数据目录</dt><dd className="directory-value">{data.data_directory || '开发模式数据库配置'}</dd></div>
          <div><dt>账户模式</dt><dd>{data.mode} · {names[data.mode]}</dd></div>
          <div><dt>行情 Provider</dt><dd>{data.provider} · {data.provider_status==='CACHE_PRESENT'?'有缓存记录':'待核验'}</dd></div>
          <div><dt>最近行情缓存</dt><dd>{time(data.last_cache_refresh)}</dd></div>
          <div><dt>最近行情日 / 最近估值日</dt><dd>{data.latest_quote_day??'—'} / {data.last_snapshot??'—'}</dd></div>
          <div><dt>每日任务</dt><dd>{data.daily_job ? data.daily_job.day+' · '+data.daily_job.status : '尚无任务记录'}</dd></div>
          <div><dt>数据完整性</dt><dd>{data.data_complete==null?'无收盘快照':data.data_complete?'已完成':'待核对'}</dd></div>
          <div><dt>未处理风险事件</dt><dd>{data.unresolved_risk_events}</dd></div>
          <div><dt>最近备份</dt><dd>{time(data.last_backup)}</dd></div>
        </dl>}
        {output.error && <ErrorNote error={output.error}/>}
      </Panel>
      <Panel title="创建实时模拟账户">
        {add.error && <ErrorNote error={add.error}/>}
        {created && <Alert showIcon type="success" title="PAPER 账户已创建" action={<Button size="small"
          onClick={()=>{localStorage.setItem(ACCOUNT_STORAGE,created);location.reload()}}>切换到此账户</Button>}/>}
        <Form layout="vertical" onFinish={values=>add.mutate(values)}>
          <Form.Item name="label" label="模拟账户名称" rules={[{required:true}]}><Input maxLength={60}/></Form.Item>
          <Button type="primary" htmlType="submit" loading={add.isPending}>创建 PAPER 账户</Button>
        </Form>
      </Panel>
      <Panel title="资金账本对账">
        <p>当前状态 {proof?.status??data?.reconciliation.status??'—'} · 差异 {proof?.differences??data?.reconciliation.differences??'—'}</p>
        <Button onClick={()=>verify.mutate()} loading={verify.isPending}>核对账本</Button>
        {verify.error && <ErrorNote error={verify.error}/>}
        {proof && <div className="table-wrap"><table><thead><tr><th>检查</th><th>结果</th></tr></thead>
          <tbody>{proof.checks.slice(0,20).map((row,i)=><tr key={i}><td>{row.check}</td><td>{row.status}</td></tr>)}</tbody></table></div>}
      </Panel>
      <Panel title="数据备份与恢复" className="wide" extra={<Button onClick={()=>backup.mutate(undefined)} loading={backup.isPending}>创建本地备份</Button>}>
        {backup.error && <ErrorNote error={backup.error}/>}
        {backupMessage && <Alert showIcon type="success" title={backupMessage}/>}
        {backups.error ? <ErrorNote error={backups.error}/> : backups.isPending ? <Loading/> : backups.data.length===0 ? <Empty>暂无备份</Empty> :
          <div className="table-wrap"><table><thead><tr><th>备份时间</th><th>版本</th><th>SHA-256</th><th>恢复</th></tr></thead>
            <tbody>{backups.data.map(b=><tr key={b.id}><td>{time(b.created_at)}</td><td>{b.revision}</td><td>{b.digest.slice(0,16)}</td>
              <td><Button size="small" disabled={backup.isPending} onClick={()=>backup.mutate(b.id)}>恢复到新文件</Button></td></tr>)}</tbody></table></div>}
      </Panel>
    </div>
  </>
}

type Historical = {
  id:string;account_id:string;mode:'REPLAY';revision:number;day:string;has_next:boolean;status:string;cash:string;equity:string|null;provider:string;
  symbols:string[];limitations:string[];positions:{symbol:string;shares:number;sellable:number;stop:string|null}[];
  orders:{id:number;day:string;side:string;symbol:string;quantity:number;filled:number;status:string;reason?:string}[];
}

export function ReplayWorkspace() {
  const cache=useQueryClient()
  const [selected,setSelected]=useState('')
  const [operation,setOperation]=useState<Historical>()
  const [tradeSymbol,setTradeSymbol]=useState('')
  const collection=useQuery({queryKey:['replay-list'],queryFn:()=>request<Historical[]>('/replays')})
  const detail=useQuery({queryKey:['replay',selected],enabled:!!selected,queryFn:()=>request<Historical>('/replays/'+selected)})
  const row=operation?.id===selected ? operation : detail.data
  const symbol=tradeSymbol||row?.symbols[0]
  const root='/replays/'+selected
  const bars=useQuery({queryKey:['replay-bars',selected,symbol,row?.day],enabled:!!row&&!!symbol,
    queryFn:()=>request<Snapshot&{atr20:string|null}>(root+'/bars/'+symbol)})
  const changed=()=>{
    void cache.invalidateQueries({queryKey:['replay-list']})
    void cache.invalidateQueries({queryKey:['replay',selected]})
  }
  const create=useMutation({mutationFn:(values:{start:string;end:string;symbols?:string;watch?:boolean;assumption?:boolean;slippage?:string;participation?:string;provider:string})=>
    send<Historical>('/replays?provider='+values.provider,'POST',{
      start:values.start,end:values.end,symbols:values.symbols?.split(/[ ,，]+/).filter(Boolean)??[],
      from_watchlist:!!values.watch,config:{ allow_main_board_assumption:!!values.assumption,
        ...(values.slippage?{slippage:values.slippage}:{}),...(values.participation?{participation:values.participation}:{}) },
    }),onSuccess:value=>{setSelected(value.id);setOperation(value);setTradeSymbol('');changed()}})
  const control=useMutation({mutationFn:(action:string)=>send<Historical>(root+'/control','POST',{revision:row?.revision,action}),
    onSuccess:value=>{setOperation(value);changed()}})
  const order=useMutation({mutationFn:(values:{side:string;quantity:number;type:string;limit?:string})=>send(root+'/orders','POST',
    {...values,symbol,request_key:crypto.randomUUID()}),onSuccess:()=>{setOperation(undefined);changed()}})
  const cancel=useMutation({mutationFn:(id:number)=>send(root+`/orders/${id}/cancel`,'POST'),
    onSuccess:()=>{setOperation(undefined);changed()}})
  return <>
    <Header title="历史行情回放" description="用后端时钟逐交易日推进。订单仅在回放账户尝试模拟成交。" action={<span className="chip">REPLAY</span>}/>
    <div className="lifecycle-stack">
      <Panel title="回放会话" extra={<Select virtual={false} aria-label="选择回放会话" placeholder="恢复会话" value={selected||undefined}
        onChange={value=>{setSelected(value);setOperation(undefined);setTradeSymbol('')}} options={(collection.data??[]).map(r=>({value:r.id,label:`${r.day} · ${r.symbols.join('、')}`}))}/>}>
        {collection.error && <ErrorNote error={collection.error}/>}
        {create.error && <ErrorNote error={create.error}/>}
        <Form layout="vertical" initialValues={{provider:'akshare_tencent'}} onFinish={values=>create.mutate(values)}>
          <div className="form-grid dense-grid">
            <Form.Item label="回放起始日期" name="start" rules={[{required:true}]}><Input type="date"/></Form.Item>
            <Form.Item label="回放结束日期" name="end" rules={[{required:true}]}><Input type="date"/></Form.Item>
            <Form.Item label="证券代码" name="symbols"><Input placeholder="如 600519,000001"/></Form.Item>
            <Form.Item label="行情源" name="provider"><Select options={[{value:'akshare_tencent',label:'腾讯日线'},{value:'akshare',label:'东方财富日线'},{value:'hithink',label:'同花顺'}]}/></Form.Item>
            <Form.Item name="slippage" label="模拟滑点"><InputNumber stringMode min="0" max="1" step=".001" placeholder="0.002"/></Form.Item>
            <Form.Item name="participation" label="成交量参与率"><InputNumber stringMode min="0" max="1" step=".0001" placeholder="0.0005"/></Form.Item>
          </div>
          <div className="inline-actions">
            <Form.Item name="watch" valuePropName="checked"><Checkbox>选用当前观察池代码</Checkbox></Form.Item>
            <Form.Item name="assumption" valuePropName="checked"><Checkbox>接受普通主板历史交易假设</Checkbox></Form.Item>
          </div><Button type="primary" htmlType="submit" loading={create.isPending}>新建回放</Button>
        </Form>
      </Panel>
      {row && <>
        <Panel title={`回放时钟 · ${row.day}`} extra={<span className="chip">{row.status} · {row.provider}</span>}>
          {control.error && <ErrorNote error={control.error}/>}
          <div className="inline-actions">
            <Button type="primary" disabled={!row.has_next||row.status!=='RUNNING'} loading={control.isPending} onClick={()=>control.mutate('step')}>推进一日</Button>
            <Button disabled={row.status!=='RUNNING'} onClick={()=>control.mutate('pause')}>暂停</Button>
            <Button disabled={row.status!=='PAUSED'} onClick={()=>control.mutate('resume')}>继续</Button>
            <Button disabled={row.status==='RUNNING'} onClick={()=>control.mutate('reset')}>重置进度</Button>
            <Button onClick={()=>void downloadScoped(root+'/export','tutle-replay.json')}>导出回放</Button>
          </div>
          <dl className="details metrics"><div><dt>回放资金</dt><dd>{money(row.cash)}</dd></div>
            <div><dt>回放权益</dt><dd>{money(row.equity)}</dd></div><div><dt>当前 ATR20</dt><dd>{fixed(bars.data?.atr20)}</dd></div></dl>
          <p className="field-help">{row.limitations.join('。')}</p>
        </Panel>
        <Panel title="时钟内已完成日线" extra={<Select aria-label="回放股票" value={symbol} onChange={setTradeSymbol} options={row.symbols.map(value=>({value,label:value}))}/>}>
          {bars.error ? <ErrorNote error={bars.error}/> : !bars.data ? <Loading/> : <Suspense fallback={<Loading/>}><DailyChart bars={bars.data.bars}/></Suspense>}
        </Panel>
        <div className="overview-grid">
          <Panel title="下一交易日模拟订单">
            {order.error && <ErrorNote error={order.error}/>}
            <Form layout="vertical" onFinish={values=>order.mutate(values)} initialValues={{side:'BUY',type:'MARKET',quantity:200}}>
              <div className="form-grid">
                <Form.Item name="side" label="模拟方向"><Select options={[{value:'BUY',label:'买入'},{value:'SELL',label:'卖出'}]}/></Form.Item>
                <Form.Item name="type" label="订单类型"><Select options={[{value:'MARKET',label:'开盘市价式'},{value:'LIMIT',label:'开盘限价式'}]}/></Form.Item>
                <Form.Item name="quantity" label="模拟股数"><InputNumber min={1} precision={0}/></Form.Item>
                <Form.Item name="limit" label="模拟限价"><InputNumber stringMode min="0.01"/></Form.Item>
              </div><Button type="primary" htmlType="submit" disabled={!row.has_next||row.status!=='RUNNING'} loading={order.isPending}>排入回放订单</Button>
            </Form>
          </Panel>
          <Panel title="当前回放持仓">{row.positions.length===0?<Empty>暂无持仓</Empty>:row.positions.map(p=>
            <p key={p.symbol}>{p.symbol} · {p.shares} 股 · 可卖 {p.sellable} 股 · 止损 {money(p.stop)}</p>)}</Panel>
          <Panel title="模拟订单记录" className="wide">
            {cancel.error && <ErrorNote error={cancel.error}/>}
            {row.orders.length===0?<Empty>暂无订单</Empty>:<div className="table-wrap"><table><thead>
              <tr><th>编号</th><th>证券</th><th>订单量 / 成交量</th><th>状态</th><th>操作</th></tr></thead><tbody>
              {row.orders.map(o=><tr key={o.id}><td>{o.id}</td><td>{o.symbol}</td><td>{o.quantity} / {o.filled}</td>
                <td>{o.status}<small>{o.reason}</small></td><td>{o.status==='QUEUED' && <Button size="small" onClick={()=>cancel.mutate(o.id)}>取消订单</Button>}</td></tr>)}
              </tbody></table></div>}
          </Panel>
        </div>
      </>}
    </div>
  </>
}
