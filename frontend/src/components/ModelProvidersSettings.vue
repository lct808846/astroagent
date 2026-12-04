<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { providersApi, type ModelProvider, type ProviderCatalog, type ProviderDraft, type ProviderModel, type ProviderProtocol } from '../api/model-providers'
import { useI18n } from '../stores/locale'
import { useModels } from '../stores/models'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import SettingsSelect from './SettingsSelect.vue'

const emit = defineEmits<{ changed: [] }>()
const models = useModels()
const { bi } = useI18n()
const catalog = ref<ProviderCatalog | null>(null), busy = ref(false), loading = ref(false)
const error = ref(''), message = ref(''), editing = ref(false), deleting = ref<ModelProvider | null>(null)
const editor = ref<HTMLDialogElement | null>(null), picker = ref<HTMLDialogElement | null>(null)
const deleteDialog = ref<HTMLDialogElement | null>(null)
const apiKey = ref(''), storedKey = ref(false)
// API tokens are not login passwords. Mask a normal text control in supported browsers.
const keyInputType = typeof CSS !== 'undefined' && CSS.supports('-webkit-text-security', 'disc') ? 'text' : 'password'
const candidates = ref<ProviderModel[]>([]), selected = ref<string[]>([]), search = ref('')
const directoryTruncated = ref(false)
const form = ref<ProviderDraft>(emptyDraft())
const protocols: readonly { value: ProviderProtocol; label: string; description: string }[] = [
  { value: 'openai_chat', label: 'OpenAI Chat Completions', description: 'DeepSeek、Qwen 与多数兼容网关' },
  { value: 'openai_responses', label: 'OpenAI Responses', description: '使用 /responses 的 OpenAI 服务或兼容网关' },
  { value: 'anthropic', label: 'Anthropic Messages', description: 'Claude 原生 Messages API' },
  { value: 'gemini', label: 'Google Gemini', description: 'Google AI Studio 原生 generateContent API' },
]
const thinkingOptions = [
  { value: 'none', label: '不发送思考参数', description: '通用兼容设置' },
  { value: 'thinking', label: 'thinking', description: '通过 thinking 参数关闭思考' },
  { value: 'enable_thinking', label: 'enable_thinking', description: '通过 enable_thinking 参数关闭思考' },
] as const
const protocolName = (value: ProviderProtocol) => protocols.find(item => item.value === value)?.label || value
const addressExample = computed(() => form.value.protocol === 'gemini' ? 'https://generativelanguage.googleapis.com/v1beta' : form.value.protocol === 'anthropic' ? 'https://api.anthropic.com/v1' : 'https://api.example.com/v1')
function emptyDraft(): ProviderDraft {
  return { revision: 0, id: 'provider-' + crypto.randomUUID().slice(0, 8), name: '', base_url: '', protocol: 'openai_chat', enabled: true, thinking_parameter: 'none', models: [] }
}
const filteredModels = computed(() => candidates.value.filter(model => (model.id + ' ' + model.label).toLowerCase().includes(search.value.trim().toLowerCase())))
async function load() {
  if (loading.value) return
  loading.value = true; error.value = ''
  try { catalog.value = await providersApi.list() }
  catch (e) { error.value = e instanceof Error ? e.message : '服务商列表读取失败。' }
  finally { loading.value = false }
}
async function changed(value: ProviderCatalog, text: string) {
  catalog.value = value; message.value = text
  await models.load(true)
  emit('changed')
}
async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''
  try { await task() }
  catch (e) { error.value = e instanceof Error ? e.message : '模型服务操作未完成。' }
  finally { busy.value = false }
}
function parseOptionalPrice(value: unknown): number | null {
  if (value === '' || value === null || value === undefined) return null
  const num = Number(value)
  return Number.isFinite(num) && num >= 0 ? num : Number.NaN
}
function currencySymbol(currency?: 'USD' | 'CNY'): string {
  return currency === 'CNY' ? '¥' : '$'
}
function formatModelPrice(model: ProviderModel): string {
  if (typeof model.input_price_per_1m === 'number' && typeof model.output_price_per_1m === 'number') {
    const symbol = currencySymbol(model.price_currency)
    return `自定义单价 ${symbol}${model.input_price_per_1m} / ${symbol}${model.output_price_per_1m} 每百万`
  }
  if (typeof model.reference_input_price_per_1m === 'number' && typeof model.reference_output_price_per_1m === 'number') {
    const symbol = currencySymbol(model.reference_price_currency)
    return `参考价 ${symbol}${model.reference_input_price_per_1m} / ${symbol}${model.reference_output_price_per_1m} 每百万`
  }
  return ''
}
function hasCustomPrice(model: ProviderModel): boolean {
  return model.input_price_per_1m !== null && model.input_price_per_1m !== undefined
    && String(model.input_price_per_1m) !== ''
    && model.output_price_per_1m !== null && model.output_price_per_1m !== undefined
    && String(model.output_price_per_1m) !== ''
}
function clearModelPrice(model: ProviderModel) {
  model.input_price_per_1m = null
  model.output_price_per_1m = null
  model.price_currency = model.reference_price_currency === 'CNY' ? 'CNY' : 'USD'
}
async function edit(provider?: ModelProvider) {
  if (busy.value || !catalog.value) return
  error.value = ''; apiKey.value = ''; editing.value = !!provider; storedKey.value = !!provider?.key_configured
  form.value = provider ? {
    revision: catalog.value.revision, id: provider.id, name: provider.name, base_url: provider.base_url,
    protocol: provider.protocol, enabled: provider.enabled, thinking_parameter: provider.thinking_parameter,
    models: provider.models.map(model => ({
      id: model.id,
      label: model.label,
      input_price_per_1m: model.input_price_per_1m ?? null,
      output_price_per_1m: model.output_price_per_1m ?? null,
      price_currency: model.price_currency === 'CNY' ? 'CNY' : (model.reference_price_currency === 'CNY' ? 'CNY' : 'USD'),
      reference_input_price_per_1m: model.reference_input_price_per_1m ?? null,
      reference_output_price_per_1m: model.reference_output_price_per_1m ?? null,
      reference_price_currency: model.reference_price_currency,
    })),
  } : { ...emptyDraft(), revision: catalog.value.revision }
  await nextTick(); editor.value?.showModal()
}
function payload(discover = false): ProviderDraft {
  return { ...form.value, name: form.value.name.trim(), base_url: form.value.base_url.trim(),
    models: discover ? [] : form.value.models.map(model => {
      const inPrice = parseOptionalPrice(model.input_price_per_1m)
      const outPrice = parseOptionalPrice(model.output_price_per_1m)
      return {
        id: model.id.trim(),
        label: model.label.trim() || model.id.trim(),
        input_price_per_1m: inPrice,
        output_price_per_1m: outPrice,
        price_currency: model.price_currency === 'CNY' ? 'CNY' : 'USD',
      }
    }),
    thinking_parameter: form.value.protocol === 'openai_chat' ? form.value.thinking_parameter : 'none',
    ...(apiKey.value ? { api_key: apiKey.value } : {}),
  }
}
function save() {
  const draft = payload()
  if (!draft.base_url.startsWith('https://') || /\/(chat\/completions|responses|messages|models)\/?$/.test(draft.base_url) || draft.base_url.includes(':generateContent')) {
    error.value = '请填写 HTTPS API 根地址，不包含具体请求端点。'; return
  }
  if (draft.models.some(model => !/^[A-Za-z0-9][A-Za-z0-9._:/-]*$/.test(model.id))) {
    error.value = '请核对模型 ID，使用服务商提供的英文、数字与 . _ : / - 标识。'; return
  }
  if (new Set(draft.models.map(model => model.id)).size !== draft.models.length) {
    error.value = '同一个服务商的模型 ID 不能重复。'; return
  }
  if (draft.models.some(model => (model.input_price_per_1m !== null && (Number.isNaN(model.input_price_per_1m) || model.input_price_per_1m! < 0))
    || (model.output_price_per_1m !== null && (Number.isNaN(model.output_price_per_1m) || model.output_price_per_1m! < 0))
    || ((model.input_price_per_1m === null) !== (model.output_price_per_1m === null)))) {
    error.value = '模型单价需同时填写非负的输入与输出单价，或同时留空。'; return
  }
  void run(async () => {
    const value = await providersApi.save(draft)
    editor.value?.close(); apiKey.value = ''
    await changed(value, '模型服务商已保存。')
  })
}
function discover() {
  if (!form.value.name.trim() || !form.value.base_url.trim() || (!apiKey.value && !storedKey.value)) {
    error.value = '请先填写服务商名称、API 地址和密钥。'; return
  }
  void run(async () => {
    const response = await providersApi.discover(payload(true))
    directoryTruncated.value = response.truncated
    const merged = new Map(response.models.map(model => [model.id, model]))
    for (const model of form.value.models) if (model.id.trim()) merged.set(model.id, { ...model })
    candidates.value = [...merged.values()]
    selected.value = form.value.models.filter(model => model.id.trim()).map(model => model.id)
    search.value = ''
    await nextTick(); picker.value?.showModal()
  })
}
function applyModels() {
  if (selected.value.length > 32) { error.value = '每个服务商最多选择 32 个模型。'; picker.value?.close(); return }
  form.value.models = candidates.value
    .filter(model => selected.value.includes(model.id))
    .map(model => ({
      id: model.id,
      label: model.label,
      input_price_per_1m: model.input_price_per_1m ?? null,
      output_price_per_1m: model.output_price_per_1m ?? null,
      price_currency: model.price_currency === 'CNY' ? 'CNY' : 'USD',
    }))
  picker.value?.close()
}
function selectFiltered() {
  const chosen = new Set(selected.value)
  const all = filteredModels.value.every(model => chosen.has(model.id))
  for (const model of filteredModels.value) { if (all) chosen.delete(model.id); else chosen.add(model.id) }
  if (chosen.size > 32) { error.value = '每个服务商最多选择 32 个模型，请缩小搜索范围。'; picker.value?.close(); return }
  selected.value = [...chosen]
}
function setDefault(model: ProviderModel) {
  if (!catalog.value || !model.selection_id) return
  void run(async () => { await changed(await providersApi.defaultModel(model.selection_id!, catalog.value!.revision), '默认模型已更新。') })
}
function confirmDelete(provider: ModelProvider) {
  if (busy.value) return
  deleting.value = provider; error.value = ''; deleteDialog.value?.showModal()
}
function remove() {
  if (!deleting.value || !catalog.value) return
  void run(async () => {
    const value = await providersApi.remove(deleting.value!.id, catalog.value!.revision)
    deleteDialog.value?.close(); deleting.value = null
    await changed(value, '模型服务商已移除。')
  })
}
onMounted(() => { void load() })
</script>

<template>
  <div class="model-providers-settings">
    <SuccessToast v-model:message="message" />
    <StatusNotice v-if="error && !editor?.open && !deleteDialog?.open" :title="bi('模型服务操作未完成', 'Provider Action Failed')" :message="error" @dismiss="error = ''" />
    <p class="settings-footnote">{{ bi('配置模型服务，供查询、科研绘图与文献问答使用。选择与服务商对应的 API 协议，密钥加密保存在服务端。', 'Configure LLM providers for queries, plotting, and literature Q&A. API keys are encrypted server-side.') }}</p>
    <div class="provider-section-heading"><h3>{{ bi('模型服务商', 'Model Providers') }}</h3></div>
    <p v-if="loading" role="status">{{ bi('正在读取服务商…', 'Loading providers…') }}</p>
    <template v-else-if="catalog">
      <article v-for="provider in catalog.providers" :key="provider.id" class="provider-card">
        <header class="provider-card-heading">
          <div>
            <h4>{{ provider.name }}</h4>
            <div class="ui-pill-list">
              <span class="ui-pill" :class="provider.enabled && provider.key_configured ? 'ui-pill-success' : 'ui-pill-warning'"><span class="ui-dot" aria-hidden="true" />{{ !provider.enabled ? bi('已停用', 'Disabled') : provider.key_configured ? bi('已配置', 'Configured') : bi('待配置密钥', 'Key Missing') }}</span>
              <span class="ui-pill ui-pill-ads">{{ protocolName(provider.protocol) }}</span>
              <span class="ui-pill ui-pill-neutral">{{ bi(`${provider.models.length} 个模型`, `${provider.models.length} models`) }}</span>
            </div>
          </div>
          <div class="provider-actions"><button type="button" :disabled="busy" @click="edit(provider)">{{ bi('编辑', 'Edit') }}</button><button type="button" :disabled="busy" @click="confirmDelete(provider)">{{ bi('删除', 'Delete') }}</button></div>
        </header>
        <p class="provider-address"><span class="ui-pill ui-pill-mono">{{ provider.base_url }}</span></p>
        <details class="provider-models" :open="catalog.providers.length === 1">
          <summary>{{ bi(`已选模型清单（${provider.models.length}）`, `Selected Models (${provider.models.length})`) }}</summary>
          <div v-for="model in provider.models" :key="model.id" class="settings-row"><div><h4>{{ model.label }}</h4><p v-if="model.id !== model.label || formatModelPrice(model)">{{ [model.id !== model.label ? model.id : '', formatModelPrice(model)].filter(Boolean).join(' · ') }}</p></div><span v-if="model.selection_id === catalog.default_model" class="ui-pill ui-pill-accent"><span class="ui-dot" aria-hidden="true" />{{ bi('默认模型', 'Default') }}</span><button v-else type="button" :disabled="busy || !provider.enabled || !provider.key_configured" @click="setDefault(model)">{{ bi('设为默认', 'Set Default') }}</button></div>
          <p v-if="!provider.models.length" class="settings-footnote">{{ bi('还未选择模型，编辑服务商后获取目录或手动添加。', 'No models selected yet. Edit provider to discover or add manually.') }}</p>
        </details>
      </article>
      <p v-if="!catalog.providers.length" class="settings-footnote">{{ bi('尚未添加服务商。添加并选择模型后，即可在工作台使用。', 'No providers configured yet.') }}</p>
      <button type="button" class="provider-add-button" :disabled="busy || catalog.providers.length >= 16" @click="edit()">{{ bi('＋ 添加模型服务商', '+ Add Model Provider') }}</button>
    </template>
    <p class="settings-footnote">{{ bi('“已配置”仅表示配置已保存。获取模型目录由你手动触发，不等于模型的工具调用或科研回答质量已通过验收。', '"Configured" means saved locally on the server; it does not imply live tool-calling verification.') }}</p>

    <dialog ref="editor" class="project-dialog provider-dialog" aria-labelledby="provider-edit-title" @close="apiKey = ''" @cancel="busy && $event.preventDefault()">
      <header class="provider-dialog-heading"><h2 id="provider-edit-title">{{ editing ? bi('编辑模型服务商', 'Edit Model Provider') : bi('添加模型服务商', 'Add Model Provider') }}</h2><button type="button" class="provider-close" :aria-label="bi('关闭服务商编辑', 'Close')" :disabled="busy" @click="editor?.close()">×</button></header>
      <StatusNotice v-if="error" :title="bi('请检查服务商设置', 'Check Provider Settings')" :message="error" @dismiss="error = ''" />
      <form class="provider-form" autocomplete="off" @submit.prevent="save">
        <label>{{ bi('显示名称', 'Display Name') }}<input v-model="form.name" maxlength="60" required :placeholder="bi('例如：我的模型服务', 'e.g., My LLM Provider')" :disabled="busy" /></label>
        <div class="provider-field"><span>{{ bi('API 协议', 'API Protocol') }}</span><SettingsSelect v-model="form.protocol" :label="bi('API 协议', 'API protocol')" :options="protocols" :disabled="busy" /></div>
        <label>{{ bi('API 地址', 'API Base URL') }}<input v-model="form.base_url" type="url" maxlength="500" required :placeholder="addressExample" :disabled="busy" /></label>
        <p class="settings-footnote">{{ bi('根地址示例：', 'Example base URL: ') }}{{ addressExample }}. {{ bi('不包含具体请求端点。科研查询及绘图要求模型支持工具调用。', 'Do not include endpoint paths. Tool calling is required.') }}</p>
        <label>{{ bi('API 密钥', 'API Key') }}<input v-model="apiKey" class="provider-api-key" name="provider-api-token" :type="keyInputType" autocomplete="off" autocapitalize="off" autocorrect="off" :spellcheck="false" data-lpignore="true" data-1p-ignore data-form-type="other" maxlength="4096" :required="!storedKey" :placeholder="storedKey ? bi('已配置，留空保留；更改地址或协议需重新填写', 'Configured; leave blank to keep') : bi('输入此服务商的 API 密钥', 'Enter API key')" :disabled="busy" /></label>
        <label class="provider-enabled settings-row settings-switch-row"><span>{{ bi('启用此服务商', 'Enable Provider') }}</span><input v-model="form.enabled" class="settings-switch" type="checkbox" role="switch" :disabled="busy" /></label>
        <details class="provider-advanced"><summary>{{ bi('高级设置', 'Advanced') }}</summary><label>{{ bi('服务商标识', 'Provider ID') }}<input v-model="form.id" pattern="[a-z][a-z0-9-]{0,23}" maxlength="24" :disabled="editing || busy" required /></label><div v-if="form.protocol === 'openai_chat'" class="provider-field"><span>{{ bi('思考参数', 'Thinking Parameter') }}</span><SettingsSelect v-model="form.thinking_parameter" :label="bi('思考参数', 'Thinking parameter')" :options="thinkingOptions" :disabled="busy" /></div></details>
        <section class="provider-model-editor">
<div class="provider-section-heading"><h3>{{ bi('模型目录', 'Model Catalog') }}</h3><button type="button" :disabled="busy" @click="discover">{{ busy ? bi('正在处理…', 'Processing…') : bi('获取可用模型', 'Fetch Models') }}</button></div>
          <p v-if="!form.models.length" class="settings-footnote">{{ bi('获取目录后勾选要使用的模型，也可手动填写服务商提供的模型 ID。', 'Fetch models or add model IDs manually.') }}</p>
          <div v-for="(model, index) in form.models" :key="index" class="provider-model-entry">
            <div class="provider-model-fields">
              <label>{{ bi('模型 ID', 'Model ID') }}<input v-model="model.id" maxlength="128" required placeholder="e.g. gemini-4-hydrogen" :disabled="busy" /></label>
              <label>{{ bi('显示名称', 'Label') }}<input v-model="model.label" maxlength="80" :placeholder="bi('工作台展示名', 'Display label')" :disabled="busy" /></label>
              <button type="button" class="provider-model-remove" :disabled="busy" :aria-label="bi('移除此模型', 'Remove model')" :title="bi('移除此模型', 'Remove model')" @click="form.models.splice(index, 1)">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
              </button>
            </div>
            <div class="provider-model-pricing-row">
              <label class="provider-price-box">
                <span class="provider-price-tag">{{ bi('输入', 'In') }}</span>
                <span class="provider-price-sym">{{ currencySymbol(model.price_currency) }}</span>
                <input
                  v-model.number="model.input_price_per_1m"
                  type="number"
                  min="0"
                  max="10000"
                  step="any"
                  :aria-label="bi('输入单价（每百万 tokens）', 'Input price per 1M tokens')"
                  :placeholder="model.reference_input_price_per_1m != null ? String(model.reference_input_price_per_1m) : bi('留空', 'Auto')"
                  :disabled="busy"
                />
                <span class="provider-price-unit">/1M</span>
              </label>
              <label class="provider-price-box">
                <span class="provider-price-tag">{{ bi('输出', 'Out') }}</span>
                <span class="provider-price-sym">{{ currencySymbol(model.price_currency) }}</span>
                <input
                  v-model.number="model.output_price_per_1m"
                  type="number"
                  min="0"
                  max="10000"
                  step="any"
                  :aria-label="bi('输出单价（每百万 tokens）', 'Output price per 1M tokens')"
                  :placeholder="model.reference_output_price_per_1m != null ? String(model.reference_output_price_per_1m) : bi('留空', 'Auto')"
                  :disabled="busy"
                />
                <span class="provider-price-unit">/1M</span>
              </label>
              <div class="provider-currency-toggle" role="group" :aria-label="bi('计价币种', 'Currency')">
                <button
                  type="button"
                  :class="{ active: (model.price_currency || 'USD') === 'USD' }"
                  :aria-pressed="(model.price_currency || 'USD') === 'USD'"
                  :disabled="busy"
                  @click="model.price_currency = 'USD'"
                >
                  USD
                </button>
                <button
                  type="button"
                  :class="{ active: model.price_currency === 'CNY' }"
                  :aria-pressed="model.price_currency === 'CNY'"
                  :disabled="busy"
                  @click="model.price_currency = 'CNY'"
                >
                  CNY
                </button>
              </div>
            </div>
            <div v-if="hasCustomPrice(model) || model.reference_input_price_per_1m != null" class="provider-model-price-hint">
              <template v-if="hasCustomPrice(model)">
                <span class="ui-pill ui-pill-accent">{{ bi('自定义单价', 'Custom Price') }}</span>
                <button type="button" class="provider-price-reset" :disabled="busy" @click="clearModelPrice(model)">{{ bi('恢复默认', 'Reset') }}</button>
              </template>
              <span v-else class="provider-price-ref-note">
                {{ bi('留空自动使用官方参考价：', 'Reference: ') }}{{ currencySymbol(model.reference_price_currency) }}{{ model.reference_input_price_per_1m }} / {{ currencySymbol(model.reference_price_currency) }}{{ model.reference_output_price_per_1m }} {{ bi('每百万', '/1M') }}
              </span>
            </div>
          </div>
          <button type="button" :disabled="busy || form.models.length >= 32" @click="form.models.push({ id: '', label: '', input_price_per_1m: null, output_price_per_1m: null, price_currency: 'USD' })">{{ bi('＋ 手动添加模型', '+ Add Model') }}</button>
        </section>
        <div class="project-actions"><button type="button" :disabled="busy" @click="editor?.close()">{{ bi('取消', 'Cancel') }}</button><button class="button-primary" :disabled="busy">{{ busy ? bi('正在处理…', 'Saving…') : bi('保存服务商', 'Save Provider') }}</button></div>
      </form>
    </dialog>
    <dialog ref="picker" class="project-dialog provider-picker" aria-labelledby="provider-picker-title">
      <header class="provider-dialog-heading"><h2 id="provider-picker-title">{{ bi('选择模型', 'Select Models') }}</h2><button type="button" class="provider-close" :aria-label="bi('关闭模型选择', 'Close')" @click="picker?.close()">×</button></header>
      <p>{{ bi('勾选后加入此服务商的模型列表，最多 32 个。', 'Select up to 32 models to include for this provider.') }}</p>
      <p v-if="directoryTruncated" class="settings-footnote">{{ bi('服务商目录尚有更多模型，本次仅显示已获取的部分；找不到的模型可返回手动添加。', 'Catalog truncated; add missing IDs manually.') }}</p>
      <div class="provider-picker-search"><label>{{ bi('搜索模型', 'Search') }}<input v-model="search" type="search" :placeholder="bi('模型名称或 ID', 'Model name or ID')" /></label><button type="button" @click="selectFiltered">{{ bi('全选 / 取消', 'Toggle All') }}</button></div>
      <div class="provider-picker-list"><label v-for="model in filteredModels" :key="model.id"><input v-model="selected" type="checkbox" :value="model.id" /><span>{{ model.id }}</span></label><p v-if="!filteredModels.length" class="settings-footnote">{{ bi('没有匹配模型，可返回手动添加。', 'No matching models.') }}</p></div>
      <div class="project-actions"><span class="settings-footnote">{{ bi('已选', 'Selected') }} {{ selected.length }} / 32</span><button type="button" @click="picker?.close()">{{ bi('取消', 'Cancel') }}</button><button type="button" class="button-primary" @click="applyModels">{{ bi('更新列表', 'Update List') }}</button></div>
    </dialog>
    <dialog ref="deleteDialog" class="project-dialog provider-auth-dialog" aria-labelledby="provider-delete-title" @cancel="busy && $event.preventDefault()">
      <h2 id="provider-delete-title">{{ bi(`删除 ${deleting?.name}？`, `Delete ${deleting?.name}?`) }}</h2><p>{{ bi('将移除此服务商和它的可选模型，已有会话与科研记录保留。默认模型被移除时会选择下一个已启用模型。', 'Removes this provider and its models; existing conversations and records remain intact.') }}</p>
      <StatusNotice v-if="error" :title="bi('删除未完成', 'Delete Failed')" :message="error" @dismiss="error = ''" />
      <div class="project-actions"><button type="button" :disabled="busy" @click="deleteDialog?.close()">{{ bi('取消', 'Cancel') }}</button><button type="button" class="button-danger" :disabled="busy" @click="remove">{{ bi('删除服务商', 'Delete Provider') }}</button></div>
    </dialog>
  </div>
</template>
