import { readFileSync } from 'node:fs'
import { expect, test } from '@playwright/test'

const css = readFileSync(new URL('../../src/workspace-theme.css', import.meta.url), 'utf8')

test('the animated workspace pill keeps the active link theme colors', async ({ page }) => {
  await page.setContent('<header class="topbar workspace-header"><nav class="workspace-global-nav"><a href="/workbench" aria-current="page">Workbench</a></nav></header>')
  await page.addStyleTag({ content: css + '\n.workspace-global-nav a { transition: none !important; }' })

  const colors = await page.evaluate(() => ['emerald', 'celestial', 'parchment', 'nebula', 'obsidian', 'dome'].map(theme => {
    const root = document.documentElement
    root.dataset.theme = theme
    root.dataset.themeMode = ['obsidian', 'dome'].includes(theme) ? 'dark' : 'light'
    const nav = document.querySelector<HTMLElement>('.workspace-global-nav')!
    const link = nav.querySelector('a')!
    delete nav.dataset.pillReady
    const staticColor = getComputedStyle(link).backgroundColor
    nav.dataset.pillReady = 'true'
    const animatedColor = getComputedStyle(nav, '::before').backgroundColor
    return { theme, staticColor, animatedColor }
  }))
  for (const { theme, staticColor, animatedColor } of colors) {
    expect(staticColor, theme).not.toBe('rgba(0, 0, 0, 0)')
    expect(animatedColor, theme).toBe(staticColor)
  }
})
