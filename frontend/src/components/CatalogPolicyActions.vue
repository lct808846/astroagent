<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { BAND_OPTIONS, catalogsApi } from '../api/catalogs'
import type { CatalogBand, CatalogDetail, CatalogGroup } from '../api/catalogs'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ detail: CatalogDetail; groups?: CatalogGroup[] }>()
const emit = defineEmits<{ changed: []; publish: []; archived: []; error: [unknown]; notice: [string] }>()

const policy = ref({ ...props.detail.entry.policy })
const editOpen = ref(false)
const editForm = reactive({
  name: props.detail.entry.name,
  group_id: props.detail.entry.group_name === '公共天文数据库' ? '' : props.detail.entry.group_id,
  band: (props.detail.entry.band || '') as CatalogBand,
  facility: props.detail.entry.facility || '',
  target_name: props.detail.entry.target_name || '',
  tags: props.detail.entry.tags.join(', '),
  description: props.detail.entry.description,
})
const busy = ref(false)
const dialog = ref<HTMLDialogElement | null>(null)

const groupOptions = computed(() =>
  [{ value: '', label: '未分类' }, ...(props.groups || [])
    .filter(group => group.name !== '公共天文数据库')
    .map(group => ({ value: group.id, label: group.name }))],
)

watch(() => props.detail, next => {
  policy.value = { ...next.entry.policy }
  editForm.name = next.entry.name
  editForm.group_id = next.entry.group_name === '公共天文数据库' ? '' : next.entry.group_id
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
    emit('notice', '已保存数据元信息。')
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
      <label class="catalog-check-chip"><input v-model="policy.allow_download" type="checkbox" /><span>允许所有用户下载</span></label>
      <label v-if="detail.entry.asset_type !== 'image'" class="catalog-check-chip"><input v-model="policy.allow_copy" type="checkbox" :disabled="!policy.allow_download" /><span>允许复制到个人项目</span></label>
      <label class="catalog-check-chip"><input v-model="policy.allow_model_summary" type="checkbox" /><span>允许 AI 助手读取说明和统计摘要</span></label>
      <label v-if="detail.entry.asset_type === 'catalog'" class="catalog-check-chip"><input v-model="policy.allow_model_rows" type="checkbox" :disabled="!policy.allow_model_summary" /><span>允许 AI 助手读取查询样本</span></label>
    </div>
    <div class="catalog-actions">
      <button type="button" class="button-primary" :disabled="busy" @click="apply('policy')">保存策略</button>
      <button type="button" class="button-secondary" :disabled="busy" @click="editOpen = !editOpen">
        {{ editOpen ? '收起元信息编辑' : '编辑元信息' }}
      </button>
      <button type="button" class="button-secondary" :disabled="busy" @click="emit('publish')">发布新版本</button>
      <button type="button" class="button-danger" :disabled="busy" @click="dialog?.showModal()">归档数据</button>
    </div>

    <form v-if="editOpen" class="catalog-form catalog-modal-section" @submit.prevent="saveMetadata">
      <div class="catalog-input-row">
        <label>数据名称<input v-model.trim="editForm.name" maxlength="128" required /></label>
        <label v-if="groupOptions.length">所属分类<UiSelect v-model="editForm.group_id" :options="groupOptions" aria-label="所属分类" /></label>
        <label>波段<UiSelect v-model="editForm.band" :options="BAND_OPTIONS" aria-label="波段" /></label>
      </div>
      <div class="catalog-input-row">
        <label>望远镜 / 仪器<input v-model.trim="editForm.facility" maxlength="128" /></label>
        <label>代表目标名<input v-model.trim="editForm.target_name" maxlength="128" /></label>
        <label>标签（逗号分隔）<input v-model.trim="editForm.tags" maxlength="480" /></label>
      </div>
      <label>说明<textarea v-model.trim="editForm.description" maxlength="2000" rows="2" required /></label>
      <div class="catalog-actions">
        <button type="submit" class="button-primary" :disabled="busy">保存元信息</button>
      </div>
    </form>

    <Teleport to="body">
      <dialog ref="dialog" class="catalog-archive-dialog" aria-label="归档数据">
        <div class="catalog-dialog-body">
          <h2>归档天文数据</h2>
          <p>归档后所有用户将无法从数据库目录或旧版本链接打开此数据。系统会保留原始文件和版本记录以供审计。</p>
          <div class="catalog-actions catalog-dialog-actions">
            <button type="button" :disabled="busy" @click="dialog?.close()">取消</button>
            <button type="button" class="button-danger" :disabled="busy" @click="apply('archive')">确认归档</button>
          </div>
        </div>
      </dialog>
    </Teleport>
  </div>
</template>
