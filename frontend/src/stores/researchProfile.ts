import { reactive } from 'vue'
import { preference, saveFailed, type Pref } from './workspacePreferences'

export const profileLabels = {
  instruction: '自定义回答偏好',
}
type Field = keyof typeof profileLabels
const data = reactive(new Map<string, Partial<Record<Field, string>>>())
function storageKey() {
  return 'astroagent.research.' + localStorage.getItem('astroagent.identity.owner') + '.'
}
try {
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith('astroagent.research.') && !key.endsWith('.')) localStorage.removeItem(key)
  }
} catch { /* Ignore storage unavailability. */ }

export function profile() {
  try {
    const key = storageKey()
    if (!data.has(key)) {
      const raw = JSON.parse(localStorage.getItem(key) || '{}')
      data.set(key, Object.fromEntries((Object.keys(profileLabels) as Field[]).filter(k => typeof raw?.[k] === 'string').map(k => [k, raw[k]])))
    }
    return data.get(key)!
  } catch { return {} as Partial<Record<Field, string>> }
}
export function updateProfile(key: Field, text: string) {
  try {
    const values = profile()
    values[key] = text.slice(0, 400)
    localStorage.setItem(storageKey(), JSON.stringify(values))
  } catch { saveFailed.value = true }
}

const hints = {
  frame: '默认坐标系', angle: '角距离单位',
  detail: '详略', style: '风格', language: '语言', uncertainty: '误差', source: '天文库', gaia: 'Gaia',
  engine: '绘图工具', journal: '期刊', plotExport: '图形格式', embedFonts: '嵌入字体',
  litSource: '文献库', litSort: '排序', litYears: '近年范围', peer: '优先同行评议',
  citationStyle: '引用格式', abstractLang: '摘要翻译',
  distance: '距离', motion: '自行', velocity: '速度', mass: '质量', age: '年龄', epoch: '时间',
  raFormat: '赤经', decFormat: '赤纬',
} satisfies Partial<Record<Pref, string>>

export function responsePreferences() {
  const lines: string[] = []
  for (const key of Object.keys(hints) as (keyof typeof hints)[]) {
    const value = preference(key)
    if (key === 'frame' && value === 'icrs') continue
    if (value !== 'auto' && value !== 'off') lines.push(hints[key] + '：' + (value === 'on' ? '是' : value))
  }
  const instruction = profile().instruction?.trim()
  if (instruction) lines.push(profileLabels.instruction + '：' + instruction)
  return lines.join('\n').slice(0, 2000)
}
