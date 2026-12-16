import { expect, test } from '@playwright/test'
import type { ComputeResult, ComputeTask } from '../../src/api/compute'

for (const scope of ['project', 'personal'] as const) {
  test('completed N-body chat result link and reload use the correct ' + scope + ' scope', async ({ page, request }) => {
    const madeProject = await request.post('/api/v1/projects', { data: { name: 'QA compute project' } })
    expect(madeProject.status()).toBe(201)
    const project = await madeProject.json()
    const madeChat = await request.post('/api/v1/conversations', {
      data: { title: 'QA completed compute link', ...(scope === 'project' ? { project_id: project.id } : {}) },
    })
    expect(madeChat.status()).toBe(201)
    const conversation = await madeChat.json()
    const conversationPath = '/conversations/' + conversation.id
    const projectBase = '/api/v1/projects/' + project.id
    const accountBase = '/api/v1/account'
    const expectedList = (scope === 'project' ? projectBase : accountBase) + '/compute-tasks'
    const forbiddenList = (scope === 'project' ? accountBase : projectBase) + '/compute-tasks'
    const fixture: { target?: ComputeTask } = {}
    const computeRequests: string[] = []

    await page.route('**/api/v1/compute/status', route =>
      route.fulfill({ json: { enabled: true, worker_ready: true, engines: ['rebound', 'petar'] } }),
    )
    await page.route('**/api/v1/projects/memberships', async route => {
      // Let the conversation render before memberships to recreate the cold race.
      await new Promise(resolve => setTimeout(resolve, 600))
      await route.continue()
    })
    await page.route(/\/api\/v1\/(?:account|projects\/[^/]+)\/compute-tasks(?:\/[^?]*)?$/, route => {
      const path = new URL(route.request().url()).pathname
      const target = fixture.target
      computeRequests.push(path)
      if (path === expectedList || path === forbiddenList) {
        return route.fulfill({ json: {
          worker_ready: true, engines: ['rebound'],
          tasks: path === expectedList && target ? [target] : [],
        } })
      }
      if (target && path === expectedList + '/' + target.id) return route.fulfill({ json: target })
      if (target && path === expectedList + '/' + target.id + '/result') {
        return route.fulfill({ json: completedResult })
      }
      if (target && path.startsWith(expectedList + '/' + target.id + '/plots/')) {
        return route.fulfill({
          contentType: 'image/svg+xml',
          body: '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><circle cx="10" cy="10" r="4"/></svg>',
        })
      }
      return route.fulfill({ status: 404, json: { code: 'compute_not_found', message: 'No compute job in this scope.' } })
    })

    await page.goto(conversationPath)
    await page.getByRole('textbox', { name: '输入问题或任务' }).fill('__qa_inline_nbody__ 请用 PeTar 运行双体 N 体模拟')
    await page.getByRole('button', { name: '发送问题', exact: true }).click()
    const receipt = page.getByRole('link', { name: '合成计算已排队' })
    await expect(receipt).toHaveAttribute('href', /result=compute&compute_task=[0-9a-f-]+$/)
    const href = (await receipt.getAttribute('href'))!
    const id = new URL(href, page.url()).searchParams.get('compute_task')!
    fixture.target = finishedTask(id)
    if (scope === 'project') {
      await expect(page.getByRole('button', { name: project.name }).first()).toBeVisible()
    }

    const panel = page.locator('#workbench-results')
    const assertResult = async () => {
      await expect(panel.getByRole('heading', { name: 'QA completed binary orbit' })).toBeVisible()
      await expect(panel.getByText('32 帧 · 2 粒子')).toBeVisible()
      await expect(panel.getByRole('img', { name: 'QA completed binary orbit trajectory' })).toBeVisible()
      await expect(page).toHaveURL(url => url.pathname === conversationPath &&
        url.searchParams.get('compute_task') === id && url.searchParams.get('result') === 'compute')
    }
    await receipt.click()
    await assertResult()
    await page.setViewportSize({ width: 390, height: 760 })
    await page.reload()
    await assertResult()
    expect(computeRequests.filter(path => path === expectedList + '/' + id + '/result').length).toBeGreaterThanOrEqual(2)
    expect(computeRequests.some(path => path === forbiddenList || path.startsWith(forbiddenList + '/'))).toBe(false)

    // Never redirect scope via URL parameter or show another task from the roster.
    const unrelatedId = '323ae7ec-8a88-41b4-94be-4256095bcfde'
    expect(unrelatedId).not.toBe(id)
    await page.goto(conversationPath + '?result=compute&compute_task=' + unrelatedId + '&project=' + (scope === 'project' ? 'account' : project.id))
    await expect(panel.getByText('当前空间无法访问链接中的模拟任务。')).toBeVisible()
    await expect(panel.getByRole('heading', { name: 'QA completed binary orbit' })).toHaveCount(0)
    expect(computeRequests.some(path => path === forbiddenList || path.startsWith(forbiddenList + '/'))).toBe(false)
    expect(computeRequests.some(path => path.includes(unrelatedId))).toBe(false)
  })
}

const particles: ComputeTask['parameters']['particles'] = [
  { id: 'A', mass: 1, position: [-0.5, 0, 0], velocity: [0, -4.4429, 0] },
  { id: 'B', mass: 1, position: [0.5, 0, 0], velocity: [0, 4.4429, 0] },
]
const now = new Date().toISOString()
function finishedTask(id: string): ComputeTask {
  return {
    id, name: 'QA completed binary orbit', state: 'succeeded', created_at: now, updated_at: now,
    samples_completed: 32, sample_count: 32, source: 'conversation',
    parameters: { particles, duration: 0.1, samples: 32, engine: 'rebound' },
    parameter_sha256: '0'.repeat(64), revision: 3, origin_id: null, attempt_id: null,
    started_at: now, finished_at: now, error: null, events: [{ state: 'succeeded', at: now }],
  }
}

const completedResult: ComputeResult = {
  format_version: 1, engine: 'rebound', integrator: 'IAS15', rebound_version: '4.4.11',
  rebound_wheel_sha256: '0'.repeat(64), epsilon: 1e-9, min_distance: 1e-5,
  astroagent_version: '2.7.2', image_id: null, gravitational_constant: 4 * Math.PI ** 2,
  zero_threshold: 1e-12, wall_seconds: 0.01, environment: 'synthetic browser fixture', warnings: [],
  samples: Array.from({ length: 32 }, (_, idx) => ({
    time: idx * 0.1 / 31,
    particles: particles.map(particle => ({
      position: [particle.position[0]!, particle.position[1]!, particle.position[2]!],
      velocity: [particle.velocity[0]!, particle.velocity[1]!, particle.velocity[2]!],
    })),
    energy: -1, angular_momentum: [0, 0, 1], energy_delta: 0, energy_relative: 0,
    angular_delta: 0, angular_relative: 0,
  })),
}
