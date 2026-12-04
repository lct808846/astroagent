import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const rootDir = path.resolve(__dirname, '..')
const require = createRequire(path.join(rootDir, 'frontend', 'package.json'))
const { chromium } = require('@playwright/test')

const faviconSvgPath = path.join(rootDir, 'frontend', 'public', 'favicon.svg')
const publicPngPath = path.join(rootDir, 'frontend', 'public', 'siderfolio-logo.png')
const backendPngPath = path.join(rootDir, 'src', 'astroagent', 'auth_data', 'siderfolio-logo.png')
const screenshotsDir = path.join(rootDir, 'docs', 'assets', 'screenshots')
const showcaseDir = path.join(rootDir, 'frontend', 'src', 'assets', 'showcase')

const crops = [
  {
    src: 'workbench-table.jpg',
    dest: 'case1-table.jpg',
    width: 1440,
    height: 950,
    clip: { x: 942, y: 74, width: 488, height: 866 },
  },
  {
    src: 'workbench-analysis.jpg',
    dest: 'case1-analysis.jpg',
    width: 1440,
    height: 950,
    clip: { x: 942, y: 74, width: 488, height: 866 },
  },
  {
    src: 'workbench-plot.jpg',
    dest: 'case1-plot.jpg',
    width: 1440,
    height: 950,
    clip: { x: 942, y: 74, width: 488, height: 866 },
  },
  {
    src: 'nbody-simulation.png',
    dest: 'case2-params.jpg',
    width: 1440,
    height: 900,
    clip: { x: 276, y: 132, width: 646, height: 590 },
  },
  {
    src: 'nbody-simulation.png',
    dest: 'case2-orbits.jpg',
    width: 1440,
    height: 900,
    clip: { x: 942, y: 72, width: 488, height: 818 },
  },
]

async function main() {
  fs.mkdirSync(path.dirname(publicPngPath), { recursive: true })
  fs.mkdirSync(path.dirname(backendPngPath), { recursive: true })
  fs.mkdirSync(showcaseDir, { recursive: true })

  const svgContent = fs.readFileSync(faviconSvgPath, 'utf8')
  const browser = await chromium.launch({ headless: true })

  try {
    // 1. Render 256x256 transparent PNG brand icon
    const iconPage = await browser.newPage({
      viewport: { width: 256, height: 256 },
      deviceScaleFactor: 1,
    })
    await iconPage.setContent(`<!doctype html>
<html>
<head>
<style>
  html, body { margin: 0; padding: 0; width: 256px; height: 256px; background: transparent; overflow: hidden; }
  svg { display: block; width: 256px; height: 256px; }
</style>
</head>
<body>${svgContent}</body>
</html>`)
    await iconPage.screenshot({
      path: publicPngPath,
      omitBackground: true,
      type: 'png',
    })
    await iconPage.close()
    fs.copyFileSync(publicPngPath, backendPngPath)
    console.log('Generated brand PNG:', publicPngPath)
    console.log('Synced backend PNG:', backendPngPath)

    // 2. Crop showcase frames from existing scientific screenshots without legacy topbars
    for (const item of crops) {
      const srcPath = path.join(screenshotsDir, item.src)
      const ext = path.extname(srcPath).toLowerCase() === '.png' ? 'image/png' : 'image/jpeg'
      const dataUrl = `data:${ext};base64,${fs.readFileSync(srcPath).toString('base64')}`

      const page = await browser.newPage({
        viewport: { width: item.width, height: item.height },
        deviceScaleFactor: 1,
      })
      await page.setContent(`<!doctype html>
<html>
<head>
<style>
  html, body { margin: 0; padding: 0; width: ${item.width}px; height: ${item.height}px; overflow: hidden; background: #fff; }
  img { display: block; width: ${item.width}px; height: ${item.height}px; }
</style>
</head>
<body><img src="${dataUrl}" alt="" /></body>
</html>`)
      await page.waitForFunction(() => {
        const img = document.querySelector('img')
        return Boolean(img && img.complete && img.naturalWidth > 0)
      })
      const outPath = path.join(showcaseDir, item.dest)
      await page.screenshot({
        path: outPath,
        type: 'jpeg',
        quality: 92,
        clip: item.clip,
      })
      await page.close()
      console.log('Generated showcase crop:', outPath)
    }
  } finally {
    await browser.close()
  }
}

main().catch(err => {
  console.error(err)
  process.exit(1)
})
