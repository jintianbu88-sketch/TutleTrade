import { expect, test, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'

async function capture(page: Page, name: string) {
  const directory = process.env.TUTLE_SCREENSHOTS
  if (!directory) return
  await mkdir(directory, { recursive: true })
  await page.screenshot({ path: join(directory, name + '.png'), fullPage: true, animations: 'disabled' })
}

test('capture desktop account dashboard', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '账户总览' })).toBeVisible()
  await expect(page.getByText('实验账户初始化', { exact: true })).toBeVisible()
  await capture(page, '01-overview')
})

test('search, chart, watchlist, restore and verify editable observation', async ({ page }) => {
  await page.goto('/#market')
  await page.getByLabel('股票代码或名称').fill('茅台')
  await page.getByRole('button', { name: /贵州茅台/ }).click()
  await expect(page.getByRole('img', { name: /日线蜡烛图/ })).toBeVisible()
  await expect(page.getByText('ATR20', { exact: true })).toBeVisible()
  await expect(page.getByText(/合成测试行情 · 不复权指标/)).toBeVisible()
  await page.getByRole('button', { name: '加入观察池' }).click()
  await page.getByLabel('关注原因').fill('合成行情验收')
  await page.getByLabel('入场条件').fill('趋势突破')
  await page.getByLabel('备注').fill('等待确认')
  await page.getByRole('button', { name: '保存观察项' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('cell', { name: /合成行情验收/ })).toBeVisible()
  await capture(page, '02-market')
  await page.reload()
  await expect(page.getByText('等待确认')).toBeVisible()
  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await page.getByLabel('备注').fill('已复盘')
  await page.getByRole('button', { name: '保存观察项' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('cell', { name: /已复盘/ })).toBeVisible()
  await page.getByRole('button', { name: '移除', exact: true }).click()
  await expect(page.getByText('暂无符合条件的观察项')).toBeVisible()
})

test('calculate, edit, block, confirm and cancel an actual stored plan', async ({ page }) => {
  await page.goto('/#plans')
  await page.getByLabel('股票代码').fill('600519')
  await page.getByLabel('计划入场价格').fill('20')
  await page.getByLabel('风险比例').fill('0.001')
  await page.getByRole('button', { name: '计算头寸' }).click()
  await expect(page.getByText('风险拦截', { exact: true })).toBeVisible()
  await expect(page.getByText('额度不足一手', { exact: true })).toBeVisible()
  await page.getByLabel('风险比例').fill('0.005')
  await page.getByRole('button', { name: '计算头寸' }).click()
  await expect(page.getByText('校验通过', { exact: true })).toBeVisible()
  await expect(page.getByText('候选加仓路径')).toBeVisible()
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect(page.getByRole('heading', { name: /计划 #/ })).toBeVisible()
  await page.getByLabel('计划入场价格').fill('21')
  await page.getByRole('button', { name: '保存修改' }).click()
  await expect(page.getByRole('button', { name: '确认计划' })).toBeEnabled()
  await page.getByRole('button', { name: '确认计划' }).click()
  await expect(page.getByRole('button', { name: '重新校验' })).toBeVisible()
  await capture(page, '03-plan')
  await page.reload()
  await expect(page.getByRole('cell', { name: '已校验' })).toBeVisible()
  await page.getByRole('button', { name: /600519 · #/ }).click()
  await page.getByRole('button', { name: '取消计划' }).click()
  await expect(page.getByRole('cell', { name: '已取消' })).toBeVisible()
})

test('create a new risk profile and restore the active version on reload', async ({ page }) => {
  await page.goto('/#settings')
  await page.getByLabel('首次建仓风险').fill('0.004')
  await page.getByLabel('修改原因').fill('合成验收参数变更')
  await page.getByRole('button', { name: '保存新版本' }).click()
  await expect(page.getByText(/已保存配置 v/)).toBeVisible()
  await page.reload()
  await expect(page.getByText('合成验收参数变更')).toBeVisible()
  await expect(page.getByLabel('首次建仓风险')).toHaveValue('0.004')
  await capture(page, '04-settings')
})

test('mobile layout and provider request failure', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '账户总览' })).toBeVisible()
  await expect(page.getByText('¥60,000.00', { exact: true }).first()).toBeVisible()
  expect(await page.locator('body').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(390)
  await capture(page, '05-mobile')
  await page.route('**/api/market/600519/**', route => route.fulfill({
    status: 502, contentType: 'application/json', body: JSON.stringify({ detail: '合成行情请求失败' }),
  }))
  await page.getByRole('link', { name: '行情与观察池' }).click()
  await page.getByLabel('股票代码或名称').fill('600519')
  await page.getByRole('button', { name: /贵州茅台/ }).click()
  await expect(page.getByText('合成行情请求失败', { exact: true }).first()).toBeVisible()
  expect(await page.locator('body').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(390)
})
