import { test, expect, type Page } from '@playwright/test'

async function dashboard(page: Page) {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
}
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
test('order, reject duplicate, exit, annotate, reconcile and sign back in', async ({ page }) => {
  await dashboard(page)
  await button(page, 'New order').click()
  await page.getByLabel('Quantity').fill('4')
  await button(page, 'Place paper buy').click()
  await expect(page.getByText('Filled · INFY')).toBeVisible()
  await button(page, 'View orders').click()
  await expect(page.locator('tbody tr').first()).toContainText('4 / 4')
  await button(page, 'New order').click()
  await button(page, 'Place paper buy').click()
  await expect(page.getByRole('dialog').getByText('Already holding this stock', { exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.goto('/#positions')
  await page.locator('tr').filter({ hasText: 'INFY' }).getByText('Exit').click()
  await button(page, 'Place paper sell').click()
  await expect(page.getByText('Filled · INFY')).toBeVisible()
  await button(page, 'View orders').click()
  await page.goto('/#history')
  await button(page, 'Add note').first().click()
  await page.getByLabel('Notes').fill('Reviewed the paper exit')
  await button(page, 'Save note').click()
  await expect(button(page, 'View note')).toBeVisible()
  await page.goto('/#paper')
  await button(page, 'Reconcile account').click()
  await expect(page.getByText(/match the fill journal/)).toBeVisible()
  await page.locator('.account').click()
  await button(page, 'Sign out').click()
  await button(page, 'Open demo').click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
})
test('watch, configure risk, replay automatic breakouts, pause and halt', async ({ page }) => {
  await dashboard(page)
  await page.goto('/#risk')
  await button(page, '1%').click()
  await button(page, 'Save settings').click()
  await expect(page.getByText('Settings saved')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Fixed stop (%)')).toHaveValue('1')
  await button(page, 'Reset session').click()
  await button(page, 'Empty account · 09:15').click()
  await expect(page.getByText('09:15 IST', { exact: true })).toBeVisible()
  await page.getByLabel('Replay speed').selectOption('5')
  await button(page, 'Play replay').click()
  await expect(page.getByText('09:15 IST', { exact: true })).not.toBeVisible()
  await button(page, 'Pause replay').click()
  await button(page, 'Halt entries').click()
  await expect(button(page, 'Resume entries')).toBeVisible()
  await page.goto('/#signals')
  await expect(page.getByText('RELIANCE').first()).toBeVisible()
  await page.goto('/#risk')
  await button(page, 'Resume entries').click()
  await button(page, 'Reset session').click()
  await button(page, 'Restore sample and defaults · 10:15').click()
  await expect(page.getByText('10:15 IST', { exact: true })).toBeVisible()
})
test('backtest and holdout, compare strategies', async ({ page }) => {
  await page.goto('/#backtest')
  await page.getByLabel('Holdout from').fill('2026-01-01')
  await button(page, 'Run backtest').click()
  await expect(page.getByText('Out of sample', { exact: true })).toBeVisible({ timeout: 35000 })
  await page.goto('/#comparison')
  await button(page, 'Run comparison').click()
  await expect(page.locator('tbody tr').first()).toContainText('Stop-limit', { timeout: 35000 })
  await page.getByRole('button', { name: '5-minute close' }).click()
  await expect(page.getByRole('heading', { name: /5-minute close/ })).toBeVisible()
})
test('responsive navigation, dark and light mode, full route sweep', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.setViewportSize({ width: 375, height: 812 })
  await dashboard(page)
  await button(page, 'Toggle theme').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await button(page, 'Open menu').click()
  await page.getByRole('link', { name: 'Watchlist' }).click()
  await expect(page.getByRole('heading', { name: 'Watchlist', exact: true })).toBeVisible()
  for (const path of [
    'market',
    'monitor',
    'signals',
    'scanner',
    'paper',
    'holdings',
    'orders',
    'history',
    'strategy',
    'risk',
    'analytics',
    'broker',
    'schedule',
    'notifications',
    'logs',
    'comparison',
    'backtest',
    'analysis/RELIANCE',
    'dashboard',
  ]) {
    await page.goto('/#' + path)
    await expect(page.locator('main .panel').first()).toBeVisible()
    await page.waitForTimeout(120)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path).toBe(
      true,
    )
  }
  expect(errors).toEqual([])
})
