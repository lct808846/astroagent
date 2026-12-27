<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { request } from '../api'
import { management, root, type Book, type Edition, type Listing, type Submission } from '../api/library'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import BookFields from './BookFields.vue'
import LibraryFileMenu from './LibraryFileMenu.vue'
import UiSelect from './UiSelect.vue'
import StatusNotice from './StatusNotice.vue'

const props = defineProps<{ entry: Edition | Submission; compact?: boolean }>()
const emit = defineEmits<{ changed: [id?: string] }>()
const { bi } = useI18n()
type Action = 'publish' | 'return' | 'remove' | 'edit' | 'merge'
const labels = computed(() => ({
  publish: bi('审核发布', 'Approve'), return: bi('退回', 'Return'),
  remove: bi('下架', 'Unpublish'), edit: bi('编辑书目', 'Edit metadata'), merge: bi('合并版本', 'Merge editions'),
}))
const action = ref<Action>('publish')
const dialog = ref<HTMLDialogElement>()
const book = ref<Book>()
const error = ref('')
const busy = ref(false)
const reason = ref('')
const query = ref('')
const target = ref('')
const choices = ref<Edition[]>([])
const options = computed(() => {
  const items = choices.value.map(item => ({
    label: [item.book.title, item.book.edition, item.book.identifier, item.files.map(f => f.format.toUpperCase()).join('/')].filter(Boolean).join(' · '),
    value: item.id,
  }))
  if (action.value !== 'publish') return items
  return [{ label: bi('新作品', 'New work'), value: '' }, ...items.flatMap(item => [
    { label: bi('补充格式', 'Add format') + ' · ' + item.label, value: item.value },
    { label: bi('同作品新版', 'New edition') + ' · ' + item.label, value: 'work-' + item.value },
  ])]
})

let search = 0
async function searchEditions() {
  const seq = ++search
  try {
    const result = await request<Listing<Edition>>(root + '/editions?q=' + encodeURIComponent(query.value))
    if (seq === search) choices.value = result.items.filter(item => item.id !== props.entry.id)
  } catch (e) {
    if (seq === search) error.value = (e as Error).message
  }
}
watch(query, (_, __, cleanup) => {
  if (!dialog.value?.open || !['merge', 'publish'].includes(action.value)) return
  target.value = ''
  const timer = setTimeout(searchEditions, 240)
  cleanup(() => clearTimeout(timer))
})
function open(next: Action) {
  action.value = next
  const source = props.entry.book
  book.value = { ...source, subjects: [...source.subjects] }
  reason.value = target.value = ''
  query.value = source.title.slice(0, 80)
  choices.value = []
  dialog.value?.showModal()
  if (next === 'publish' || next === 'merge') void searchEditions()
}
async function commit() {
  if (busy.value) return
  const entry = props.entry
  const payload = { revision: entry.revision, action: action.value, reason: reason.value }
  busy.value = true
  try {
    let destination: string | undefined
    if ('status' in entry) {
      const work = target.value.startsWith('work-')
      const result = await request<{ edition_id?: string }>(management + '/submissions/' + entry.id + '/decision', 'POST', {
        ...payload, sha256: entry.sha256, book: book.value,
        edition_id: work ? null : target.value || null,
        work_id: work ? choices.value.find(item => item.id === target.value.slice(5))?.work_id : null,
      })
      destination = result.edition_id
    } else {
      await request(management + '/editions/' + entry.id, 'PATCH', {
        ...payload, book: action.value === 'edit' ? book.value : null,
        target_id: action.value === 'merge' ? target.value : null,
        file_id: action.value === 'remove' ? target.value || null : null,
      })
      destination = action.value === 'merge' ? target.value : action.value === 'edit' || (target.value && entry.files.length > 1) ? entry.id : undefined
    }
    await closeDialogWithMotion(dialog.value)
    emit('changed', destination)
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
</script>

<template>
  <div class="ui-pill-list">
    <template v-if="'status' in entry">
      <button type="button" @click="open('return')">{{ labels.return }}</button>
      <button type="button" class="button-primary" @click="open('publish')">{{ labels.publish }}</button>
    </template>
    <LibraryFileMenu v-else-if="compact" :label="bi('馆藏管理', 'Collection management')">
      <button type="button" role="menuitem" @click="open('edit')">{{ labels.edit }}</button>
      <button type="button" role="menuitem" @click="open('merge')">{{ labels.merge }}</button>
      <hr />
      <button type="button" role="menuitem" class="remove-file" @click="open('remove')">{{ labels.remove }}</button>
    </LibraryFileMenu>
    <template v-else>
      <button type="button" @click="open('edit')">{{ labels.edit }}</button>
      <button type="button" @click="open('merge')">{{ labels.merge }}</button>
      <button type="button" class="button-danger" @click="open('remove')">{{ labels.remove }}</button>
    </template>
    <StatusNotice v-model:message="error" />
    <dialog ref="dialog" class="catalog-modal-dialog" aria-labelledby="library-action-title">
      <header class="catalog-modal-header"><h2 id="library-action-title">{{ labels[action] }}</h2></header>
      <form class="catalog-modal-body" @submit.prevent="commit">
        <strong>{{ entry.book.title }}</strong>
        <template v-if="action === 'publish' || action === 'merge'">
          <label>{{ bi('查找已有版本', 'Find existing edition') }}<input v-model="query" type="search" maxlength="200" /></label>
          <UiSelect v-model="target" :aria-label="bi('目标版本', 'Target edition')" :options="options" :placeholder="bi('选择版本', 'Choose edition')" />
          <p v-if="action === 'publish' && choices.length" class="small muted">{{ bi('找到相近书目，请核对版次与格式。', 'Check possible matches and formats.') }}</p>
          <p v-if="action === 'merge'">{{ bi('已发布文件将移入目标版本，原版本将从目录移除。', 'Files will move to the target. The source edition will leave the catalog.') }}</p>
        </template>
        <UiSelect
v-if="action === 'remove' && 'files' in entry" v-model="target" :aria-label="bi('下架范围', 'Remove')"
          :options="[{ value: '', label: bi('整个版本', 'Entire edition') }, ...entry.files.map(file => ({ value: file.id, label: file.format.toUpperCase() }))]" />
        <BookFields v-if="book && (action === 'edit' || action === 'publish')" v-model="book" />
        <label>{{ bi('处理原因', 'Reason') }}<input v-model.trim="reason" maxlength="500" :required="action !== 'publish'" /></label>
        <footer class="ui-pill-list">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(dialog)">{{ bi('取消', 'Cancel') }}</button>
          <button :class="action === 'remove' ? 'button-danger' : 'button-primary'" :disabled="busy || (action === 'merge' && !target)">{{ bi('确认', 'Confirm') }} · {{ labels[action] }}</button>
        </footer>
      </form>
    </dialog>
  </div>
</template>

<style scoped>
form { display: grid; gap: var(--space-3) }
input { width: 100% }
footer { justify-content: flex-end; position: sticky; bottom: 0; background: var(--paper); padding-block: var(--space-2) }
</style>
