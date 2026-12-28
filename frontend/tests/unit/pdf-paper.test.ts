import { expect, it } from 'vitest'
import { runs, splitText } from '../../src/utils/pdfPaper'

it('keeps masks separate across columns, tables and figures', () => {
  const fragment = (x: number, y: number) => ({ x, y, w: 60, h: 10, text: 'sample' })
  const groups = runs([fragment(45, 680), fragment(45, 692), fragment(350, 50), fragment(445, 50), fragment(445, 220)])
  expect(groups.map(group => group.length)).toEqual([2, 1, 1, 1])
})

it('does not put a closing punctuation mark at the top of the next column', () => {
  expect(splitText('这是第一栏。接下来是第二栏', [5, 8])).toEqual(['这是第一栏。', '接下来是第二栏'])
  expect(splitText('数据产品或源类型 源数量', [125, 67])).toEqual(['数据产品或源类型', '源数量'])
})
