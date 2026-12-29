import { test, expect } from '@playwright/test'
test('save a strategy, replay imported bars, export and review operations', async ({ page }) => {
  await page.goto('/#lab')
  await expect(page.getByText('Historical research', { exact: true })).toBeVisible()
  for (const [endpoint, data] of [
    ['universe', 'symbol,name\nPFTEST,Study'],
    [
      'candles',
      'symbol,time,open,high,low,close,volume\nPFTEST,2025-01-02,100,105,98,101,10000\nPFTEST,2025-01-03,102,108,100,106,10000',
    ],
  ]) {
    const res = await page.request.post('/api/catalog/' + endpoint, {
      headers: { 'X-Pivot': 'app', 'Content-Type': 'text/csv' },
      data,
    })
    expect(res.ok()).toBeTruthy()
  }
  await page.getByText('Strategy builder', { exact: true }).click()
  await page.getByRole('button', { name: 'Save strategy', exact: true }).click()
  await expect(page.getByRole('button', { name: 'v1', exact: true })).toBeVisible()
  await page.getByLabel('NSE symbols').fill('PFTEST')
  await page.getByLabel('From', { exact: true }).first().fill('2025-01-02')
  await page.getByLabel('Through', { exact: true }).first().fill('2025-01-03')
  await page.getByRole('button', { name: 'Restart replay', exact: true }).click()
  await expect(page.getByText('PFTEST · 2025-01-02 · simulated')).toBeVisible()
  await page.getByRole('button', { name: 'Next bar' }).click()
  await expect(page.getByText('PFTEST · 2025-01-03 · simulated')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByText(/Export study #/).click()
  expect((await download).suggestedFilename()).toContain('.csv')
  await page.goto('/#reports')
  await expect(page.getByText('Download simulation reports')).toBeVisible()
  await page.goto('/#architecture')
  await expect(page.getByText('PivotFlow · System architecture')).toBeVisible()
})
