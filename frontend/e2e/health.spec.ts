import { expect, test } from '@playwright/test'

test('shows the real backend health through the development proxy', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'TutleTrade' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveText('后端已连接')
})
