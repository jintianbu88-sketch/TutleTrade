import { expect, test, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'

async function capture(page: Page, name: string) {
  const directory=process.env.TUTLE_SCREENSHOTS
  if (!directory) return
  await mkdir(directory,{recursive:true})
  await page.screenshot({path:join(directory,name+'.png'),fullPage:true,animations:'disabled'})
}

test('research explains loading, API failure and empty samples',async({page})=>{
  let ready!:()=>void
  const paused=new Promise<void>(resolve=>{ready=resolve})
  await page.route('**/api/statistics/summary?*',async route=>{
    await paused
    await route.fulfill({status:502,contentType:'application/json',body:JSON.stringify({detail:'合成验收请求失败'})})
  })
  await page.goto('/#research')
  await expect(page.getByText('正在读取数据')).toBeVisible()
  ready()
  await expect(page.getByText('合成验收请求失败')).toBeVisible()
  await page.unroute('**/api/statistics/summary?*')
  await page.getByRole('button',{name:'重试'}).click()
  await expect(page.getByText('暂无符合条件的有效研究样本')).toBeVisible()
  await expect(page.getByText('合成测试数据',{exact:true})).toBeVisible()
  await capture(page,'00-research-empty')
})

test('closed synthetic execution flows through research, attribution and export',async({page})=>{
  await page.goto('/#executions')
  await page.getByLabel('成交证券代码').fill('600519')
  await page.getByLabel('实际成交时间（北京时间）').fill('2026-12-10T09:35')
  await page.getByLabel('实际成交股数').fill('200')
  await page.getByLabel('实际成交价格').fill('20')
  await page.getByLabel('无计划时的初始止损').fill('18.8')
  await page.getByLabel('无计划时的初始 N').fill('0.6')
  await page.getByLabel('成交原因').fill('合成生命周期买入')
  await page.getByRole('button',{name:'登记实际成交'}).click()
  await expect(page.getByText(/成交 #\d+ · 已入账/)).toBeVisible()

  await page.getByRole('link',{name:'持仓管理'}).click()
  await page.getByRole('button',{name:/600519 · #/}).click()
  await expect(page.getByRole('heading',{name:'止损调整历史'})).toBeVisible()
  await capture(page,'05-lifecycle-position')

  const sell=await page.request.post('/api/executions',{data:{request_key:'research-browser-sell',instrument_id:'600519',side:'SELL',
    quantity:200,price:'24',source:'synthetic-test',execution_reason:'合成生命周期退出',execution_time:'2026-12-11T09:35:00+08:00'}})
  expect(sell.status()).toBe(201)
  expect((await sell.json()).status).toBe('BOOKED')
  await page.getByRole('link',{name:'交易日志'}).click()
  await expect(page.getByText('已归档',{exact:true})).toBeVisible()
  await page.getByRole('link',{name:'研究中心'}).click()
  await expect(page.getByText('¥800.00',{exact:true})).toBeVisible()
  await capture(page,'01-research-summary')

  for (const day of ['2026-12-09','2026-12-10']) {
    const snapshot=await page.request.post('/api/jobs/daily-sync?day='+day)
    expect(snapshot.status()).toBe(200)
    expect((await snapshot.json()).complete).toBe(true)
  }
  await page.getByRole('tab',{name:'资金曲线'}).click()
  await expect(page.getByRole('img',{name:'资金流调整后净值'})).toBeVisible()
  await capture(page,'06-research-equity')

  await page.getByRole('tab',{name:'R 倍数'}).click()
  await expect(page.getByRole('img',{name:'R 倍数直方图'})).toBeVisible()
  await capture(page,'02-research-r-distribution')
  await page.getByRole('tab',{name:'策略归因'}).click()
  await expect(page.getByRole('table')).toBeVisible()
  await capture(page,'03-research-attribution')
  await page.getByRole('tab',{name:'样本可靠性'}).click()
  await page.getByRole('button',{name:'计算区间'}).click()
  await expect(page.getByText('样本不足，无法报告区间')).toBeVisible()
  await capture(page,'04-research-reliability')
  const downloaded=await page.request.get('/api/export?metric=summary&format=json')
  expect((await downloaded.json()).data.net_pnl).toBe('800')
})
