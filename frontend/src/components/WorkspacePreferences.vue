<script setup lang="ts">
import { isShortcut, keyCombination, shortcutKeys, validShortcut, type Shortcut } from '../utils/workbenchShortcuts'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { profile, profileLabels, updateProfile } from '../stores/researchProfile'
import { syncing, setSync, choices, defaults, selected, preference, changePreference, saveFailed, type Pref } from '../stores/workspacePreferences'
import { useModels } from '../stores/models'
import UiSelect from './UiSelect.vue'
import StatusNotice from './StatusNotice.vue'

const props = defineProps<{ section: string; title?: string }>()
const { bi } = useI18n()
const models = useModels()
const modelScope = 'draft'
const modelOptions = computed(() => [
  { value: '', label: bi('系统默认', 'System default') },
  ...models.options.map(item => ({ value: item.id, label: models.labelFor(item.id) })),
])
function setModel(id: string) {
  if (id) models.select(modelScope, id)
  else models.forget([modelScope])
}
const permissionError = ref('')
const groups: Record<string, Pref[]> = {
  startup: ['rememberModel', 'zone', 'rightPanel', 'home', 'sidebar', 'autoTranslate'],
  chat: ['detail', 'style', 'language', 'math', 'trace', 'sendKey', 'starters', 'follow', 'wrapCode'],
  notifications: ['quiet', 'queryNotice', 'sound', 'desktop', 'tasks'],
  shortcuts: shortcutKeys,
  research: ['raFormat', 'decFormat', 'distance', 'motion', 'velocity', 'mass', 'age', 'epoch', 'uncertainty', 'frame', 'angle', 'digits', 'notation'],
  queries: ['source', 'gaia', 'estimate', 'confirmLarge', 'saveQuery', 'saveSnapshot', 'cone', 'match', 'catalogLimit', 'rows', 'catalogExport'],
  plotting: ['engine', 'journal', 'colorSafe', 'plotFont', 'plotFontSize', 'lineWidth', 'legend', 'plotExport', 'embedFonts', 'size', 'dpi', 'palette', 'grid', 'ticks'],
  citations: ['bibKey', 'journalName', 'litSource', 'litYears', 'litSort', 'peer', 'citationStyle', 'abstractLang', 'literatureRows', 'importMode', 'citationExport'],
  connections: ['zoteroLimit', 'zoteroTag', 'zoteroConflict'],
  labs: ['crosshair'],
  privacy: ['filePolicy', 'externalConfirm', 'retrieval', 'pasteFiles'],
}
const search = ref('')
const fields = computed(() => (groups[props.section] ?? []).filter(key => {
  const term = search.value.trim().toLowerCase()
  return props.section !== 'shortcuts' || !term || (labels.value[key] + ' ' + selected(key)).toLowerCase().includes(term)
}))
const profileFields = computed(() => (Object.keys(profileLabels) as (keyof typeof profileLabels)[]).filter(k => k === 'instruction'))
const labels = computed<Record<Pref, string>>(() => ({
  rememberModel: bi('记住最后使用的模型', 'Remember last model'),
  dateFormat: bi('日期格式', 'Date format'),
  timeFormat: bi('时间格式', 'Time format'),
  zone: bi('时区', 'Time zone'),
  rightPanel: bi('科研画布启动状态', 'Research Canvas'),
  detail: bi('回答详细程度', 'Answer detail'),
  style: bi('回答风格', 'Response style'),
  language: bi('回答语言', 'Reply language'),
  math: bi('公式渲染', 'Render math'),
  trace: bi('默认展开工具详情', 'Expand trace'),
  raFormat: bi('赤经格式', 'Right ascension'),
  decFormat: bi('赤纬格式', 'Declination'),
  distance: bi('距离单位', 'Distance'),
  motion: bi('自行单位', 'Proper motion'),
  velocity: bi('速度单位', 'Velocity'),
  mass: bi('质量单位', 'Mass'),
  age: bi('年龄单位', 'Age'),
  epoch: bi('时间表达', 'Time representation'),
  uncertainty: bi('不确定度展示（回答）', 'Uncertainty in replies'),
  source: bi('首选查询来源（对话）', 'Preferred chat source'),
  gaia: bi('Gaia 版本偏好（对话）', 'Preferred Gaia release'),
  estimate: bi('查询前显示规模估算', 'Preview query size'),
  confirmLarge: bi('确认大规模星表查询', 'Confirm large queries'),
  saveQuery: bi('保存最近的星表查询', 'Save last query'),
  saveSnapshot: bi('保存可下载星表的查询首页快照', 'Save first page of downloadable catalogs'),
  engine: bi('对话绘图工具', 'Chat plot engine'),
  journal: bi('期刊偏好（对话）', 'Journal for chat'),
  colorSafe: bi('色盲友好色标（cividis）','Accessible colors (cividis)'),
  plotFont: bi('绘图字体', 'Font'),
  plotFontSize: bi('轴标签字号（pt）', 'Axis label size'),
  lineWidth: bi('坐标轴线宽（pt）', 'Axis width'),
  legend: bi('图例位置', 'Legend'),
  plotExport: bi('对话绘图首选格式', 'Preferred chat format'),
  embedFonts: bi('嵌入矢量字体（PDF）', 'Embed vector fonts in chat'),
  litSource: bi('文献来源（对话）', 'Literature source'),
  litYears: bi('检索年限（对话）', 'Search years'),
  litSort: bi('文献排序（关联文献与对话）', 'Sort papers'),
  peer: bi('优先同行评议（对话）', 'Prefer refereed in chat'),
  citationStyle: bi('引用样式（对话）', 'Citation style'),
  abstractLang: bi('摘要翻译（对话）', 'Abstract translation'),
  quiet: bi('免打扰（本地时间）', 'Quiet hours'),
  queryNotice: bi('星表查询完成通知', 'Query notification'),
  filePolicy: bi('对话附件发送', 'File sending'),
  externalConfirm: bi('发送前确认外部查询授权', 'Confirm before sending'),
  bibKey: bi('BibTeX 引用键','BibTeX keys'),
  journalName: bi('BibTeX 期刊名','Journal names'),
  cadence: bi('新建前沿简报频率','New digest cadence'),
  home: bi('登录后打开', 'After sign-in'),
  sidebar: bi('工作台左侧栏', 'Workbench sidebar'),
  sendKey: bi('发送消息', 'Send message'),
  starters: bi('新会话显示快捷任务', 'Show new chat shortcuts'),
  follow: bi('自动跟随生成内容', 'Follow streamed text'),
  wrapCode: bi('代码块自动换行', 'Wrap code blocks'),
  tasks: bi('后台计算与直接绘图结果通知', 'Background computation and plot alerts'),
  sound: bi('回答完成提示音', 'Reply sound'),
  desktop: bi('后台收到回答时通知', 'Notify on replies in background'),
  stopKey: bi('停止当前回答', 'Stop reply'),
  settingsKey: bi('打开设置','Open settings'),
  projectKey: bi('新建项目','New project'),
  searchKey: bi('搜索会话和项目','Find chats and projects'),
  focusKey: bi('聚焦提问框', 'Focus composer'),
  sidebarKey: bi('切换左侧栏', 'Toggle sidebar'),
  newChatKey: bi('新建会话', 'New chat'),
  resultsKey: bi('切换科研画布', 'Toggle Research Canvas'),
  uploadKey: bi('上传文件', 'Upload files'),
  sourcesKey: bi('打开项目资料', 'Open project sources'),
  topKey: bi('跳到对话开头', 'Jump to first message'),
  bottomKey: bi('跳到最新消息', 'Jump to latest message'),
  frame: bi('跨库天区检索坐标系', 'Cross-catalog region frame'),
  angle: bi('星表覆盖半径单位', 'Catalog coverage unit'),
  digits: bi('分析统计有效数字', 'Analysis significant digits'),
  notation: bi('统计数值格式', 'Statistics notation'),
  cone: bi('圆锥查询半径（角分）', 'Cone radius (arcmin)'),
  match: bi('交叉匹配半径（角秒）', 'Match radius (arcsec)'),
  catalogLimit: bi('单星表默认行数上限', 'Single catalog row limit'),
  catalogExport: bi('星表导出格式', 'Catalog export format'),
  citationExport: bi('单篇文献导出格式', 'Single reference export'),
  zoteroLimit: bi('Zotero 每次最多拉取', 'Zotero import limit'),
  zoteroTag: bi('将集合名称添加为标签', 'Add collection name as a tag'),
  zoteroConflict: bi('Zotero 重复文献默认处理', 'Zotero duplicate handling'),
  crosshair: bi('数据表悬停高亮行列', 'Highlight hovered table row and column'),
  rows: bi('数据表每页行数', 'Table rows per page'),
  size: bi('图幅（英寸）', 'Figure size (inches)'),
  dpi: bi('PNG 分辨率（DPI）', 'PNG resolution (DPI)'),
  palette: bi('散点图连续色标', 'Scatter color map'),
  grid: bi('显示网格线', 'Grid lines'),
  ticks: bi('刻度方向', 'Tick direction'),
  literatureRows: bi('文献每页篇数', 'Papers per page'),
  importMode: bi('默认导入方式', 'Default import mode'),
  retrieval: bi('项目会话知识库检索', 'Project chat retrieval'),
  pasteFiles: bi('允许粘贴图片', 'Allow pasting images'),
  autoTranslate: bi('文献自动翻译', 'Auto-translate literature'),
}))
const names = computed<Record<string, string>>(() => ({
  '/workbench': bi('查询工作台','Workbench'), '/catalogs': bi('天文数据库','Catalogs'),
  '/images': bi('图像库','Images'), '/literature': bi('个人文献库','Personal library'), '/papers': bi('论文协作','Papers'),
  recentProject: bi('最近的项目','Last project'), resume: bi('上次工作页面','Last workspace'),
  HMS: bi('时分秒','HMS'), DMS: bi('度分秒','DMS'), decimal: bi('普通小数','Decimal'),
  '3.5 × 2.6': bi('单栏 · 3.5 × 2.6','Single · 3.5 × 2.6'), '7 × 5': bi('双栏 · 7 × 5','Double · 7 × 5'),
  bibcode: bi('优先 ADS 编码','Prefer bibcode'), author_year_title: bi('作者、年份、标题','Author, year, title'),
  ads_macro: bi('ADS 宏','ADS macros'), full_name: bi('完整名称','Full name'),
  daily: bi('每日','Daily'), weekly: bi('每周','Weekly'),
  last: bi('上次使用的模块','Last module'), open: bi('展开','Open'), closed: bi('收起','Closed'),
  remember: bi('记住上次状态','Remember'), auto: bi('自动','Auto'), none: bi('仅手动选择','Manual selection only'),
  off: bi('关闭','Off'), on: bi('开启','On'), scientific: bi('科学计数法','Scientific'),
  icrs: 'ICRS', fk5: 'FK5 (J2000)', galactic: bi('银道坐标','Galactic'), ecliptic: bi('黄道坐标','Ecliptic'),
  deg: '°', arcmin: '′', arcsec: '″', in: bi('向内','In'), out: bi('向外','Out'), inout: bi('双向','Both'),
  ecsv: 'ECSV', csv: 'CSV', tsv: 'TSV', fits: 'FITS', votable: 'VOTable', json: 'JSON', parquet: 'Parquet', hdf5: 'HDF5',
  bibtex: 'BibTeX', ris: 'RIS', skip: bi('跳过','Skip'), update_metadata: bi('更新书目信息','Update metadata'),
  identifier: 'DOI / ADS', batch: 'BibTeX / RIS', zotero: 'Zotero', manual: bi('手工录入','Manual entry'),
}))
const presetName = ref('')
const presets = ref<{ name: string; values: Record<string, string> }[]>([])
const presetKey = 'astroagent.plot.presets.v1'
onMounted(() => {
  try {
    const items = JSON.parse(localStorage.getItem(presetKey) || '[]')
    if (Array.isArray(items)) presets.value = items.filter(p => typeof p?.name === 'string' && p.values)
  } catch { saveFailed.value = true }
})
function savePreset(remove = '') {
  const name = presetName.value.trim()
  if (!remove && (!name || presets.value.some(p => p.name === name))) {
    permissionError.value = bi('请使用新的预设名称','Use a new preset name')
    return
  }
  if (remove) presets.value = presets.value.filter(p => p.name !== remove)
  else {
    const values = Object.fromEntries(groups.plotting!.map(k => [k, preference(k)]))
    presets.value.push({ name, values })
    presetName.value = ''
  }
  try { localStorage.setItem(presetKey, JSON.stringify(presets.value)) } catch { saveFailed.value = true }
}
function applyPreset(values: Record<string, string>) {
  for (const k of groups.plotting!) if (values[k]) changePreference(k, values[k]!)
}
const recording = ref<Shortcut | null>(null)
function bindShortcut(action: Shortcut, value: string) {
  recording.value = null
  permissionError.value = ''
  if (action === 'sendKey' && value === 'off') {
    permissionError.value = bi('发送消息需要保留一个快捷键。', 'Keep a shortcut for sending messages.')
    return
  }
  if (!validShortcut(action, value)) {
    permissionError.value = bi('该按键不可用，请尝试其他组合。', 'This key is unavailable. Try another combination.')
    return
  }
  const conflict = value !== 'off' && shortcutKeys.find(key => key !== action && (
    selected(key) === value ||
    (action === 'sendKey' && value === 'Ctrl+Enter' && selected(key) === 'Meta+Enter') ||
    (key === 'sendKey' && selected(key) === 'Ctrl+Enter' && value === 'Meta+Enter')
  ))
  if (conflict) {
    permissionError.value = bi('该快捷键已用于「' + labels.value[conflict] + '」。', 'Already used for ' + labels.value[conflict] + '.')
    return
  }
  changePreference(action, value)
}
function captureShortcut(event: KeyboardEvent, action: Shortcut) {
  if (recording.value !== action || event.key === 'Tab') return
  event.preventDefault()
  event.stopPropagation()
  if (event.isComposing || event.repeat) return
  if (event.key === 'Escape' && action !== 'stopKey') {
    recording.value = null
    return
  }
  const value = keyCombination(event)
  if (value) bindShortcut(action, ['Backspace', 'Delete'].includes(value) ? 'off' : value)
}
function options(key: Pref) {
  const list = choices[key].map((value: string) => ({ value, label: names.value[value] ?? value }))
  if (key === 'size') {
    const size = selected('size')
    if (size && !list.some(item => item.value === size)) list.push({ value: size, label: size })
    for (const item of list) {
      if (item.value === '3.5 × 2.6') item.label = bi('单栏','Single column') + ' · ' + item.value
      if (item.value === '7 × 5') item.label = bi('双栏','Double column') + ' · ' + item.value
    }
  }
  if (key === 'legend') list[0]!.label = bi('不显示','Hidden')
  return list
}
function setDimension(event: Event, index: number) {
  const input = event.target as HTMLInputElement
  const parts = preference('size').split(' × ')
  if (!input.value || !input.validity.valid) {
    input.value = parts[index]!
    permissionError.value = bi('图幅范围为 1.5 至 16 英寸','Use 1.5 to 16 inches')
    return
  }
  parts[index] = String(input.valueAsNumber)
  changePreference('size', parts.join(' × '))
}
async function toggle(key: Pref, event: Event) {
  const input = event.target as HTMLInputElement
  const enable = input.checked
  permissionError.value = ''
  if (enable && (key === 'queryNotice' || key === 'desktop' || key === 'tasks')) {
    try {
      if (!('Notification' in window) || await Notification.requestPermission() !== 'granted') throw new Error()
    } catch {
      input.checked = selected(key) === 'on'
      permissionError.value = bi('浏览器未允许通知，请检查网站权限。', 'Check notification permissions for this site.')
      return
    }
  }
  changePreference(key, enable ? 'on' : 'off')
}
</script>

<template>
  <section v-if="groups[section]" class="settings-group">
    <div class="settings-group-head">
      <h3>{{ title ?? bi('本机偏好', 'Device preferences') }}</h3>
    </div>
    <template v-if="section === 'plotting'">
      <div v-for="item in presets" :key="item.name" class="settings-row pref-row">
        <button type="button" class="button-secondary" @click="applyPreset(item.values)">{{ bi('应用绘图预设','Apply plot preset') }} · {{ item.name }}</button>
        <button type="button" @click="savePreset(item.name)">{{ bi('移除','Remove') }}</button>
      </div>
      <div class="settings-row pref-row">
        <input v-model="presetName" maxlength="36" :placeholder="bi('绘图预设名称','Plot preset name')" @keydown.enter.prevent="savePreset()" />
        <button type="button" class="button-secondary" :disabled="!presetName.trim()" @click="savePreset()">{{ bi('保存当前绘图偏好','Save plot preset') }}</button>
      </div>
    </template>
    <label v-if="section === 'startup'" class="settings-row pref-row settings-switch-row pref-sync-row">
      <span>{{ bi('跨设备同步常用偏好','Sync preferences across devices') }}</span>
      <input type="checkbox" class="settings-switch" role="switch" :checked="syncing" @change="setSync(!syncing)" />
    </label>
    <input v-if="section === 'shortcuts'" v-model="search" type="search" :placeholder="bi('搜索操作或按键','Search actions or keys')" />
    <p v-if="!fields.length" class="ui-empty-inline">{{ bi('没有匹配的快捷键','No matching shortcuts') }}</p>
    <div v-if="section === 'chat' && models.options.length" class="settings-row pref-row">
      <h4>{{ bi('新会话模型', 'New chat model') }}</h4>
      <UiSelect
:model-value="models.preferences.get(modelScope) || ''" :options="modelOptions"
        :aria-label="bi('新会话模型', 'New chat model')" @update:model-value="setModel" />
    </div>
    <div
v-for="(key, index) in fields" :key="key" class="settings-row pref-row"
      :style="{ '--pref-order': index + (section === 'chat' && models.options.length ? 1 : 0) }">
      <h4>{{ labels[key] }}</h4>
      <div v-if="isShortcut(key)" class="shortcut-actions">
        <button
type="button" class="button-secondary shortcut-record" :aria-pressed="recording === key"
          :aria-label="labels[key] + ' · ' + (names[selected(key)] ?? selected(key))"
          @click="recording = recording === key ? null : key" @blur="recording = null"
          @keydown="captureShortcut($event, key)">
          {{ recording === key ? bi('请按快捷键…', 'Press keys…') : names[selected(key)] ?? selected(key) }}
        </button>
        <button
v-if="selected(key) !== defaults[key]" type="button" class="shortcut-reset"
          :aria-label="bi('恢复默认快捷键', 'Reset shortcut') + ' · ' + labels[key]"
          :title="bi('恢复默认', 'Reset') + ' · ' + (names[defaults[key]] ?? defaults[key])"
          @click="bindShortcut(key, defaults[key])">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 4v6h6M3.5 10a9 9 0 1 1 2 8" /></svg>
        </button>
      </div>
      <input
v-else-if="(choices[key] as readonly string[]).includes('on')" type="checkbox" role="switch"
        class="settings-switch" :aria-label="labels[key]" :checked="selected(key) === 'on'"
        :aria-describedby="key === 'autoTranslate' && selected(key) === 'on' ? 'auto-translate-description' : undefined"
        @change="toggle(key, $event)">
      <UiSelect
v-else :model-value="selected(key)" :options="options(key)" :aria-label="labels[key]"
        @update:model-value="changePreference(key, $event)" />
      <p v-if="key === 'autoTranslate' && selected(key) === 'on'" id="auto-translate-description" class="pref-description">
        {{ bi('开启后，在文献库打开文献详情时，摘要会自动翻译为中文；也可在详情页手动点击「翻译」按钮随时翻译。', 'When enabled, literature abstracts are auto-translated to Chinese on open; you can also tap "Translate" in the detail view anytime.') }}
      </p>
    </div>
    <div v-if="fields.includes('size')" class="settings-row pref-row">
      <h4>{{ bi('自定义图幅（英寸）','Custom figure size (in)') }}</h4>
      <div class="dimensions">
        <template v-for="(part, i) in preference('size').split(' × ')" :key="i">
          <span v-if="i">×</span>
          <input
type="number" min="1.5" max="16" step="0.01" :value="part"
            :aria-label="i ? bi('图高','Height') : bi('图宽','Width')" @change="setDimension($event, i)" />
        </template>
      </div>
    </div>
    <template v-if="section === 'chat'">
      <label v-for="k in profileFields" :key="k" class="settings-row pref-row">
        <span>{{ profileLabels[k] }}</span>
        <textarea
:value="profile()[k]" maxlength="400" rows="3"
          @input="updateProfile(k, ($event.target as HTMLTextAreaElement).value)" />
      </label>
    </template>
    <div v-if="section === 'connections'" class="settings-row pref-row">
      <h4>Zotero</h4>
      <RouterLink class="button-secondary" to="/literature?import=zotero">{{ bi('管理连接', 'Manage connection') }} ↗</RouterLink>
    </div>
    <StatusNotice
v-if="permissionError || saveFailed" :title="bi('设置未保存','Preference not saved')"
      :message="permissionError || bi('保存或同步偏好失败。','Device storage unavailable.')"
      @dismiss="permissionError = ''; saveFailed = false" />
  </section>
</template>

<style scoped>
.dimensions { display: flex; gap: 6px; align-items: center; }
.dimensions input { width: 5rem; }
.pref-row textarea { width: min(60%, 26rem); min-width: 0; resize: vertical; padding: 8px; }
input[type="search"] { width: 100%; margin-block: 12px; }
.pref-row > .shortcut-actions { display: grid; grid-template-columns: auto 30px; flex: 0 1 auto; align-items: center; gap: 8px; }
.shortcut-record { min-width: 120px; font-family: var(--font-mono); }
.shortcut-record[aria-pressed="true"] { color: var(--accent); border-color: var(--accent); }
.shortcut-reset { display: grid; place-items: center; width: 30px; height: 30px; min-height: 0; padding: 0; border: 0; border-radius: 50%; box-shadow: none; color: var(--muted); background: transparent; }
.shortcut-reset:hover:not(:disabled) { color: var(--accent); background: var(--accent-soft); }
.settings-group-head, .pref-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
.settings-group-head h3, .pref-row h4 { margin: 0; }
.pref-row > .pref-description { flex: 0 0 100%; margin: 0; }
.pref-sync-row { flex-wrap: nowrap; }
.pref-sync-row > span { flex: 1; min-width: 0; max-width: none; text-align: left; font: inherit; font-weight: 550; }
.pref-sync-row > .settings-switch { flex-shrink: 0; }
</style>
