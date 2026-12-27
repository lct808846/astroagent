import { expect, test } from '@playwright/test'
import { BRAND } from '../../src/i18n/brand'

test('signed-in homepage CTA is not clipped after changing language and scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.addInitScript(() => localStorage.setItem('astroagent.locale', 'zh-CN'))
  await page.route('**/api/v1/auth/session', route => route.fulfill({
    json: { user: { id: 'nav-fixture', email: 'fixture@example.org', admin: false }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 },
  }))
  await page.goto('/')
  const footer = page.locator('.home-footer-bottom > span')
  await expect(footer).toContainText(BRAND.productName + ' ' + BRAND.version)
  await page.locator('.home-lang-pill button').last().click()
  await expect(footer).toContainText(BRAND.productNameEn + ' ' + BRAND.version)
  const cta = page.locator('.home-nav-cta')
  await expect(cta).toHaveText('Open Workbench')
  await expect(cta).toHaveAttribute('href', '/workbench')
  await page.evaluate(() => window.scrollTo({ top: 700, behavior: 'instant' }))
  await expect(page.locator('.home-nav-wrap')).toHaveClass(/is-scrolled/)

  for (const width of [1440, 1201, 1200, 1110, 960, 420, 320]) {
    await page.setViewportSize({ width, height: 900 })
    await expect.poll(() => cta.evaluate(el => {
      const bar = el.closest('.home-nav-bar')!.getBoundingClientRect()
      const rect = el.getBoundingClientRect()
      return rect.left >= bar.left && rect.right <= bar.right - 2
    }), { message: 'CTA fits the floating header at ' + width }).toBe(true)
  }
  await page.getByRole('button', { name: 'Toggle navigation menu' }).click()
  await expect(page.getByRole('navigation', { name: 'Mobile homepage navigation' })).toBeVisible()
})

test('homepage showcase tabs never create a vertical scrollbar', async ({ page }) => {
  await page.goto('/')
  const tabs = page.locator('.home-stage-tabs')
  await expect(tabs).toBeVisible()
  const metrics = () => tabs.evaluate(el => ({
    overflowY: getComputedStyle(el).overflowY,
    scrollbarWidth: getComputedStyle(el).scrollbarWidth,
    clientHeight: el.clientHeight,
    scrollHeight: el.scrollHeight,
  }))
  for (const width of [3840, 2560, 2048, 1440, 960, 420, 320]) {
    await page.setViewportSize({ width, height: 1080 })
    await expect.poll(metrics).toMatchObject({ overflowY: 'hidden', scrollbarWidth: 'none' })
    await expect.poll(async () => {
      const m = await metrics()
      return m.scrollHeight - m.clientHeight
    }).toBe(0)
  }
  await tabs.getByRole('tab').last().click()
  await expect(tabs.getByRole('tab').last()).toHaveAttribute('aria-selected', 'true')
})

test('homepage hero keeps a dark still image when video is unable to present a frame', async ({ page }) => {
  await page.route('**/home-deep-space/m45-motion-*.mp4*', route => route.abort())
  await page.goto('/')
  const hero = page.locator('.ds-hero-visual')
  const poster = hero.locator('picture img')
  const video = hero.locator('video')
  await expect(hero).toHaveCSS('background-color', 'rgb(1, 24, 38)')
  await expect(poster).toBeVisible()
  await expect.poll(() => poster.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true)
  await expect(video).toHaveCSS('visibility', 'hidden')
  await expect(video).not.toHaveClass(/is-ready/)
  // Playback events alone must not expose a blank media surface.
  await video.dispatchEvent('playing')
  await expect(video).toHaveCSS('visibility', 'hidden')
  await expect(poster).toBeVisible()
})

test('all shared public motion visuals retain their posters until a video frame is presented', async ({ page }) => {
  // The synthetic service defaults to an authenticated user. Exercise the public login surface explicitly.
  await page.route('**/api/v1/auth/session', route => route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }))
  await page.route('**/home-deep-space/*-motion-*.mp4*', route => route.abort())
  await page.goto('/')

  const checkStill = async (asset: string) => {
    const visual = page.locator('.home-motion-visual').filter({ has: page.locator(`img[src$="/${asset}-motion-poster.jpg"]`) })
    await visual.scrollIntoViewIfNeeded()
    const poster = visual.locator('img')
    const video = visual.locator('video')
    await expect(visual).toHaveCSS('background-color', 'rgb(1, 24, 38)')
    await expect.poll(() => poster.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true)
    await expect(video).toHaveCSS('visibility', 'hidden')
    await video.dispatchEvent('playing')
    await expect(video).not.toHaveClass(/is-ready/)
    await expect(video).toHaveCSS('visibility', 'hidden')
  }

  await checkStill('discovery')
  await page.locator('#scenarios .fm-switch').click()
  await checkStill('radio')
  await checkStill('aphelion')
  await checkStill('orion')
  await checkStill('footer')
  await page.goto('/login')
  await expect(page).toHaveURL(/\/login(?:\?|$)/)
  await checkStill('login')
})

test('slow JPEG decoding never exposes a white poster surface on home or login', async ({ page }) => {
  // The synthetic service defaults to an authenticated user. Exercise the public login surface explicitly.
  await page.route('**/api/v1/auth/session', route => route.fulfill({ status: 401, json: { detail: 'Not authenticated' } }))
  await page.route('**/home-deep-space/*-motion-*.mp4*', route => route.abort())
  for (const pagePath of ['/', '/login']) {
    let releasePoster!: () => void
    const posterBlocked = new Promise<void>(resolve => { releasePoster = resolve })
    const assetPattern = pagePath === '/' ? '**/home-deep-space/m45-motion-poster*.jpg*' : '**/home-deep-space/login-motion-poster.jpg*'
    await page.route(assetPattern, async route => {
      await posterBlocked
      await route.continue()
    })
    try {
      await page.goto(pagePath, { waitUntil: 'domcontentloaded' })
      if (pagePath === '/login') await expect(page).toHaveURL(/\/login(?:\?|$)/)
      const visual = page.locator(pagePath === '/' ? '.ds-hero-visual' : '.auth-sky-motion')
      const poster = visual.locator('img')
      await expect(visual).toHaveCSS('background-color', 'rgb(1, 24, 38)')
      await expect(poster).toHaveCSS('background-color', 'rgb(1, 24, 38)')
      await expect(poster).toHaveCSS('visibility', 'hidden')
      releasePoster()
      await expect(poster).toHaveClass(/is-poster-ready/)
      await expect(poster).toHaveCSS('visibility', 'visible')
    } finally {
      releasePoster()
      await page.unroute(assetPattern)
    }
  }
})


test('real homepage video keeps presented media visible across native six-second loops', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ reducedMotion: false })))
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/')
  const hero = page.locator('.ds-hero-motion')
  await expect(hero).toBeAttached()
  test.skip(!await hero.evaluate((v: HTMLVideoElement) => Boolean(v.canPlayType('video/mp4; codecs="avc1.42E01E"'))), 'Browser cannot decode H.264')
  await expect(hero).toHaveClass(/is-ready/)
  const observed = await hero.evaluate(async (video: HTMLVideoElement) => {
    let waiting = 0, wraps = 0, hidden = false, previous = video.currentTime
    const onWait = () => { waiting++ }
    video.addEventListener('waiting', onWait)
    const observer = new MutationObserver(() => { if (!video.classList.contains('is-ready')) hidden = true })
    observer.observe(video, { attributes: true, attributeFilter: ['class'] })
    await new Promise<void>(resolve => {
      const started = performance.now()
      const timer = window.setInterval(() => {
        if (previous - video.currentTime > 1) wraps++
        previous = video.currentTime
        if (wraps >= 2 || performance.now() - started > 15000) { window.clearInterval(timer); resolve() }
      }, 20)
    })
    observer.disconnect(); video.removeEventListener('waiting', onWait)
    return { waiting, wraps, hidden, duration: video.duration }
  })
  expect(observed.duration).toBeCloseTo(6, 1)
  expect(observed.wraps).toBeGreaterThanOrEqual(2)
  expect(observed.hidden).toBe(false)
  // Also explicitly cover transient waiting on the shared motion component.
  const scene = page.locator('.home-motion-visual').filter({ has: page.locator('img[src$="/discovery-motion-poster.jpg"]') })
  await scene.scrollIntoViewIfNeeded()
  const shared = scene.locator('video')
  await expect(shared).toHaveClass(/is-ready/)
  await shared.dispatchEvent('waiting')
  await expect(shared).toHaveClass(/is-ready/)
  // On an actual fatal failure, the poster must come back.
  await shared.dispatchEvent('error')
  await expect(shared).not.toHaveClass(/is-ready/)
  await expect(scene.locator('img')).toBeVisible()
})
