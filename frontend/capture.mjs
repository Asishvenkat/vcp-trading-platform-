// Run against an isolated demo after a production client build.
import { chromium } from '@playwright/test'
import { existsSync } from 'node:fs'
import { mkdir } from 'node:fs/promises'

const origin = 'http://127.0.0.1:' + (process.env.PORT || '3000')
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || (existsSync('/usr/bin/chromium') ? '/usr/bin/chromium' : undefined),
})
const folder = new URL('../docs/', import.meta.url)
await mkdir(folder, { recursive: true })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const [name, route, selector] of [
    ['dashboard', 'dashboard', '.recharts-area-curve'],
    ['scanner', 'scanner', '.mk-symbol'],
    ['analysis', 'analysis/RELIANCE', '.mk-chart-host canvas'],
    ['mobile', 'dashboard', '.recharts-area-curve'],
  ]) {
    if (name === 'mobile') await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(origin + '/#' + route)
    await page.locator(selector).first().waitFor({state:'visible'})
    await page.evaluate(() => document.fonts.ready)
    await page.waitForTimeout(450)
    if (errors.length) throw Error(errors.join('\n'))
    await page.screenshot({path: new URL(name + '.png', folder).pathname})
    console.log('Captured',name)
  }
} finally {
  await browser.close()
}
