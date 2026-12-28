import { expect, it } from 'vitest'
import { normalizeOcrText } from '../../src/utils/pdfScan'

it('joins OCR-split Chinese terms but preserves numbers and Latin units', () => {
  expect(normalizeOcrText('双星 团 研 究 记 录 两 个 星团 的 年 龄 为 12 Myr， 距 离 约 为 2.29 kpc. 测量 恒星 的 自行 与 视 向 速度 ， 并 保留 不 确定 度 。')).toBe('双星团研究记录两个星团的年龄为 12 Myr， 距离约为 2.29 kpc. 测量恒星的自行与视向速度， 并保留不确定度。')
  expect(normalizeOcrText('proper motion 12.5 mas')).toBe('proper motion 12.5 mas')
})
