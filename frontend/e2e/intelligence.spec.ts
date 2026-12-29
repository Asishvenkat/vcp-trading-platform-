import { test, expect } from '@playwright/test'
test('analyze, inspect and journal a partial recommendation', async ({ page }) => {
  await page.goto('/#live')
  await page.getByLabel('Research signal').fill('BUY TCS @ 3000')
  await page.getByText('Analyze signal').click()
  await page.getByText('BUY TCS ↗').click()
  await expect(page.locator('.signal-json')).toContainText('Review')
  await page.getByLabel('Journal note').fill('Verify target')
  await page.getByText('Save note').click()
  await expect(page.getByRole('status')).toHaveText('Saved')
  await page.goto('/#journal')
  await page.getByText('BUY TCS ↗').click()
  await expect(page.getByLabel('Journal note')).toHaveValue('Verify target')
})
