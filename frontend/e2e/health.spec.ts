import { expect, test } from '@playwright/test'

test('shows backend health and the initialized account through Vite', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '账户总览' })).toBeVisible()
  await expect(page.getByRole('status')).toHaveText('后端已连接')
  await expect(page.getByText('¥60,000.00', { exact: true }).first()).toBeVisible()
})
