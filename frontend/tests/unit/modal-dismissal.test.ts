// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { expect, test } from 'vitest'

const root = resolve(process.cwd(), 'src')
function vueFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry =>
    entry.isDirectory() ? vueFiles(join(dir, entry.name)) : entry.name.endsWith('.vue') ? [join(dir, entry.name)] : [],
  )
}

test('formal native dialogs never close through backdrop click handlers; navigation menus are exempt', () => {
  const offenders: string[] = []
  let count = 0
  for (const file of vueFiles(root)) {
    const path = relative(root, file)
    const source = readFileSync(file, 'utf8')
    // Match opening tags, including quoted Vue expressions containing >.
    for (const [tag] of source.matchAll(/<dialog\b(?:[^"'<>]|"[^"]*"|'[^']*')*>/g)) {
      if (path === 'views/CatalogWorkspace.vue' && tag.includes('@click.self="closePhoneTools"')) continue
      if (path === 'components/WorkspaceHeader.vue' && tag.includes('@click.self="closeMobileNav"')) continue
      count++
      if (/\s(?:@|v-on:)(?:click|pointerdown|mousedown|touchstart)(?:\.|\s*=)|\bclosedby\s*=\s*["']any["']/i.test(tag)) {
        offenders.push(path + ': ' + tag)
      }
    }
  }
  expect(count).toBeGreaterThan(50)
  expect(offenders).toEqual([])
})
