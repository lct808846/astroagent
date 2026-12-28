import { expect, it } from 'vitest'
import { matchPassages, nearestPassage, passageLayout } from '../../src/utils/pdfPassages'

function layerWith(...parts: string[]) {
  const layer = document.createElement('div')
  for (const text of parts) {
    const span = document.createElement('span')
    span.textContent = text
    layer.append(span)
  }
  return layer
}

it('aligns wrapped words, ligatures, math font encodings and repeated text in order', () => {
  const layer = layerWith('obser-', 'vation ﬁeld', "TCB ' J2015.0 + 123", 'bright stars G . 13', 'row', 'row')
  const matches = matchPassages(layer, ['obser\u00advation field', 'TCB ≃ J2015.0 + 123', 'bright stars G ≲ 13', 'row', 'row'])
  expect(matches.map(group => group.length)).toEqual([2, 1, 1, 1, 1])
  expect(matches.flat()).toEqual([...layer.children])
})

it('rejects ambiguous fallback and mismatched scientific values', () => {
  const layer = layerWith('bright stars G . 13', 'bright stars G . 13', '0.12 mas')
  expect(matchPassages(layer, ['bright stars G ≲ 13', '0.13 mas'])).toEqual([[], []])
})

it('tracks fragments across a column break without jumping to the other column', () => {
  const layer = layerWith('left', 'bottom', 'continued', 'right', 'last')
  const rect = (left: number, top: number) => new DOMRect(left, top, 100, 20)
  layer.getBoundingClientRect = () => new DOMRect(0, 0, 600, 800)
  const spans = [...layer.querySelectorAll('span')]
  spans.forEach((span, i) => {
    span.getBoundingClientRect = () => rect(i < 2 ? 40 : 312, [60, 700, 60, 90, 700][i])
  })
  const layout = passageLayout(layer, [[spans[0]], spans.slice(1, 3), [spans[3]], [spans[4]]])
  expect(nearestPassage(layout, 68, false)).toBe(0)
  expect(nearestPassage(layout, 68, true)).toBe(1)
  expect(nearestPassage(layout, 105, true)).toBe(2)
  expect(nearestPassage(layout, 706, false)).toBe(1)
  expect(nearestPassage(layout, 706, true)).toBe(3)
})


it('matches unique discretionary hyphen and encoded scientific symbols without accepting other numbers', () => {
  const layer = layerWith('source separation at ( `, b ) = (−30, −4)', 'distance estimator 1 / $ with uncertainty')
  expect(matchPassages(layer, ['source sepa\u00adration at (𝓁, b) = (−30, −4)', 'distance estimator 1 / ϖ with uncertainty']).map(x => x.length)).toEqual([1, 1])
  expect(matchPassages(layer, ['source sepa\u00adration at (𝓁, b) = (−30, −5)'])).toEqual([[]])
})
