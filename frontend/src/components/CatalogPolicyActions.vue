<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, reactive, ref, watch } from 'vue'
import { bandOptions, catalogsApi } from '../api/catalogs'
import type { CatalogBand, CatalogDetail, CatalogGroup } from '../api/catalogs'
import { activeDomain, isDefaultCollection } from '../domains'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const { bi, locale } = useI18n()
const bandOptionItems = computed(() => bandOptions(locale.value))
const isAstro = computed(() => activeDomain.key === 'astronomy')
const domainLabel = computed(() => (isAstro.value ? '天文' : activeDomain.label || activeDomain.key))

const props = defineProps<{ detail: CatalogDetail; groups?: CatalogGroup[] }>()
const emit = defineEmits<{ changed: []; publish: []; archived: []; error: [unknown]; notice: [string] }>()

const policy = ref({ ...props.detail.entry.policy })
const editOpen = ref(false)
const editForm = reactive({
  name: props.detail.entry.name,
  group_id: isDefaultCollection(props.detail.entry.group_name) ? '' : props.detail.entry.group_id,
  band: (props.detail.entry.band || '') as CatalogBand,
  facility: props.detail.entry.facility || '',
  target_name: props.detail.entry.target_name || '',
  tags: props.detail.entry.tags.join(', '),
  description: props.detail.entry.description,
})
const busy = ref(false)
const dialog = ref<HTMLDialogElement | null>(null)

const groupOptions = computed(() =>
  [{ value: '', label: bi('未分类', 'Uncategorized') }, ...(props.groups || [])
    .filter(group => !isDefaultCollection(group.name))
    .map(group => ({ value: group.id, label: group.name }))],
)

watch(() => props.detail, next => {
  policy.value = { ...next.entry.policy }
  editForm.name = next.entry.name
  editForm.group_id = isDefaultCollection(next.entry.group_name) ? '' : next.entry.group_id
  editForm.band = (next.entry.band || '') as CatalogBand
  editForm.facility = next.entry.facility || ''
  editForm.target_name = next.entry.target_name || ''
  editForm.tags = next.entry.tags.join(', ')
  editForm.description = next.entry.description
})

watch(() => policy.value.allow_download, allowed => {
  if (!allowed) policy.value.allow_copy = false
})
watch(() => policy.value.allow_model_summary, allowed => {
  if (!allowed) policy.value.allow_model_rows = false
})

async function apply(action: 'policy' | 'archive') {
  if (busy.value) return
  busy.value = true
  try {
    if (action === 'policy') {
      await catalogsApi.policy(props.detail.entry.id, policy.value)
      emit('changed')
    } else {
      await catalogsApi.archive(props.detail.entry.id)
      dialog.value?.close()
      emit('archived')
    }
  } catch (failure) { emit('error', failure) }
  finally { busy.value = false }
}

async function saveMetadata() {
  if (busy.value) return
  busy.value = true
  try {
    await catalogsApi.updateMetadata(props.detail.entry.id, {
      name: editForm.name.trim(),
      group_id: editForm.group_id || null,
      band: editForm.band,
      facility: editForm.facility.trim(),
      target_name: editForm.target_name.trim(),
      tags: editForm.tags.split(/[,，]/).map(tag => tag.trim()).filter(Boolean),
      description: editForm.description.trim(),
    })
    editOpen.value = false
    emit('changed')
    emit('notice', bi('已保存数据元信息。', 'Catalog metadata saved.'))
  } catch (failure) {
    emit('error', failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div v-if="detail.entry.can_manage" class="catalog-form">
    <div class="catalog-checks">
      <label class="catalog-check-chip"><input v-model="policy.allow_download" type="checkbox" /><span>{{ bi('允许所有用户下载', 'Allow download for all users') }}</span></label>
      <label v-if="detail.entry.asset_type !== 'image'" class="catalog-check-chip"><input v-model="policy.allow_copy" type="checkbox" :disabled="!policy.allow_download" /><span>{{ bi('允许送入项目对话', 'Allow send to project chats') }}</span></label>
      <label class="catalog-check-chip"><input v-model="policy.allow_model_summary" type="checkbox" /><span>{{ bi('允许 AI 助手读取说明和统计摘要', 'Allow AI to read notes & stats') }}</span></label>
      <label v-if="detail.entry.asset_type === 'catalog'" class="catalog-check-chip"><input v-model="policy.allow_model_rows" type="checkbox" :disabled="!policy.allow_model_summary" /><span>{{ bi('允许 AI 助手读取查询样本', 'Allow AI to inspect query rows') }}</span></label>
    </div>
    <div class="catalog-actions">
      <button type="button" class="button-primary" :disabled="busy" @click="apply('policy')">{{ bi('保存策略', 'Save Policy') }}</button>
      <button type="button" class="button-secondary" :disabled="busy" @click="editOpen = !editOpen">
        {{ editOpen ? bi('收起元信息编辑', 'Close Metadata Editor') : bi('编辑元信息', 'Edit Metadata') }}
      </button>
      <button type="button" class="button-secondary" :disabled="busy" @click="emit('publish')">{{ bi('发布新版本', 'Publish New Version') }}</button>
      <button type="button" class="button-danger" :disabled="busy" @click="dialog?.showModal()">{{ bi('归档数据', 'Archive') }}</button>
    </div>

    <form v-if="editOpen" class="catalog-form catalog-modal-section" @submit.prevent="saveMetadata">
      <div class="catalog-input-row">
        <label>{{ bi('数据名称', 'Name') }}<input v-model.trim="editForm.name" maxlength="128" required /></label>
        <label v-if="groupOptions.length">{{ bi('所属分类', 'Group') }}<UiSelect v-model="editForm.group_id" :options="groupOptions" :aria-label="bi('所属分类', 'Group')" /></label>
        <label v-if="isAstro">{{ bi('波段', 'Band') }}<UiSelect v-model="editForm.band" :options="bandOptionItems" :aria-label="bi('波段', 'Band')" /></label>
      </div>
      <div class="catalog-input-row">
        <label v-if="isAstro">{{ bi('望远镜 / 仪器', 'Facility / Instrument') }}<input v-model.trim="editForm.facility" maxlength="128" /></label>
        <label v-if="isAstro">{{ bi('代表目标名', 'Target Name') }}<input v-model.trim="editForm.target_name" maxlength="128" /></label>
        <label>{{ bi('标签（逗号分隔）', 'Tags (comma-separated)') }}<input v-model.trim="editForm.tags" maxlength="480" /></label>
      </div>
      <label>{{ bi('说明', 'Description') }}<textarea v-model.trim="editForm.description" maxlength="2000" rows="2" required /></label>
      <div class="catalog-actions">
        <button type="submit" class="button-primary" :disabled="busy">{{ bi('保存元信息', 'Save Metadata') }}</button>
      </div>
    </form>

    <Teleport to="body">
      <dialog ref="dialog" class="catalog-archive-dialog" :aria-label="bi('归档数据', 'Archive data')">
        <div class="catalog-dialog-body">
          <h2>{{ bi(`归档${domainLabel}数据`, `Archive ${isAstro ? 'Astronomical ' : ''}Asset`) }}</h2>
          <p>{{ bi('归档后所有用户将无法从数据库目录或旧版本链接打开此数据。系统会保留原始文件和版本记录以供审计。', 'Once archived, users cannot open this asset from the directory or old links. Raw files and version logs remain for audit.') }}</p>
          <div class="catalog-actions catalog-dialog-actions">
            <button type="button" :disabled="busy" @click="closeDialogWithMotion(dialog)">{{ bi('取消', 'Cancel') }}</button>
            <button type="button" class="button-danger" :disabled="busy" @click="apply('archive')">{{ bi('确认归档', 'Confirm Archive') }}</button>
          </div>
        </div>
      </dialog>
    </Teleport>
  </div>
</template>
