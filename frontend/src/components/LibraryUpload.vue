<script setup lang="ts">
import { computed, nextTick, ref, shallowRef } from 'vue'
import { useProjects } from '../stores/projects'
import { literatureApi } from '../api/literature'
import { request } from '../api'
import { management, personal, root, sendFile, type Book, type Edition, type Inspection, type LibraryFile, type Listing, type Submission } from '../api/library'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import BookFields from './BookFields.vue'
import UiSelect from './UiSelect.vue'
import StatusNotice from './StatusNotice.vue'

const props = defineProps<{ shared?: boolean; itemId?: string }>()
const emit = defineEmits<{ saved: [id: string] }>()
const { bi } = useI18n()
const projects = useProjects()
const linkPdf = ref(true)
const destination = ref('')
const destinations = computed(() => projects.customProjects.map(p => ({ label: p.name, value: p.id })))
const dialog = ref<HTMLDialogElement>()
const picked = shallowRef<File>()
const record = ref<LibraryFile>()
const book = ref<Book>()
const origin = ref('')
const revision = ref(0)
const rights = ref('')
const confirmed = ref(false)
const target = ref('')
const editions = ref<Edition[]>([])
const suggestions = computed(() => [
  { label: bi('新作品', 'New work'), value: '' },
  ...editions.value.flatMap(edition => {
    const label = [edition.book.title, edition.book.edition, edition.book.identifier].filter(Boolean).join(' · ')
    return [
      { value: edition.id, label: bi('增补格式', 'Add format') + ' · ' + label, disabled: edition.files.some(file => file.format === record.value?.format) },
      { value: 'work-' + edition.work_id, label: bi('同作品新版', 'New edition') + ' · ' + label },
    ]
  }),
])
async function findMatches(token: number) {
  if (!direct.value || !book.value) return
  const q = book.value.title.slice(0, 100)
  try {
    const result = await request<Listing<Edition>>(root + '/editions?q=' + encodeURIComponent(q))
    if (token === generation) editions.value = result.items
  } catch (e) { if (token === generation) error.value = (e as Error).message }
}
const busy = ref(false)
const error = ref('')
const direct = computed(() => props.shared && identityUser.value?.admin && !revision.value)
const dialogTitle = computed(() => direct.value
  ? bi('发布到公共图书馆', 'Publish to the public library')
  : props.shared
    ? revision.value ? bi('修改投稿', 'Revise submission') : bi('投稿到公共图书馆', 'Contribute to the public library')
    : bi('上传个人文献', 'Upload private file'))
let generation = 0

function reset() {
  generation++
  picked.value = undefined
  record.value = undefined
  book.value = undefined
  rights.value = origin.value = ''
  confirmed.value = false
  revision.value = 0
  editions.value = []
  target.value = ''
  busy.value = false
}

async function open(source?: LibraryFile & { book: Book }) {
  reset()
  linkPdf.value = true
  destination.value = ''
  if (!props.shared) {
    void projects.load().then(() => {
      destination.value ||= projects.customProjects.find(p => p.name === '个人空间')?.id
        || projects.activeCustomProjectId || projects.customProjects[0]?.id || ''
    }).catch(e => { error.value = (e as Error).message })
  }
  if (source) {
    record.value = source
    book.value = structuredCloneSafe(source.book)
    if ('revision' in source) {
      const submission = source as Submission
      revision.value = submission.revision
      rights.value = submission.rights
    } else {
      origin.value = source.id
      void findMatches(generation)
    }
  }
  await nextTick()
  dialog.value?.showModal()
}
function structuredCloneSafe(value: Book) {
  return { ...value, subjects: [...value.subjects] }
}
defineExpose({ open })

async function inspect(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const token = ++generation
  busy.value = true
  book.value = undefined
  record.value = undefined
  confirmed.value = false
  try {
    const parsed = await sendFile<Inspection>(root + '/inspect', file)
    if (token !== generation) return
    picked.value = file
    record.value = { ...parsed, id: '' }
    book.value = parsed.book
    target.value = ''
    editions.value = []
    await findMatches(token)
  } catch (e) {
    if (token === generation) error.value = (e as Error).message
  } finally {
    if (token === generation) busy.value = false
  }
}

async function save() {
  if (!book.value || !record.value || busy.value) return
  busy.value = true
  const file = record.value
  try {
    let id = ''
    if (!props.shared && picked.value) {
      const suffix = props.itemId ? '?item_id=' + props.itemId : ''
      const saved = await sendFile<{ item_id: string }>(personal + '/files' + suffix, picked.value, book.value)
      id = saved.item_id
      if (linkPdf.value && file.format === 'pdf') {
        try {
          await projects.load()
          const project = destination.value || projects.customProjects[0]?.id || (await projects.create('个人空间')).id
          await literatureApi.attachLocalPdf(id, project, picked.value, crypto.randomUUID())
          projects.invalidateProject(project)
        } catch (e) {
          error.value = bi('个人库已保存，项目关联失败。', 'Saved privately. Project link failed. ') + (e as Error).message
        }
      }
    } else if (props.shared && confirmed.value) {
      const data = { book: book.value, rights: rights.value, confirmed: true, sha256: file.sha256 }
      const path = root + '/submissions'
      if (revision.value) {
        await request(path + '/' + file.id, 'PATCH', { ...data, revision: revision.value })
      } else {
        const result = origin.value
          ? await request<{ id: string }>(path + '/from-private/' + origin.value, 'POST', data)
          : await sendFile<{ id: string }>(path, picked.value!, data)
        if (direct.value) {
          try {
            const published = await request<{ edition_id: string }>(management + '/submissions/' + result.id + '/decision', 'POST',
              { revision: 1, sha256: file.sha256, action: 'publish',
                edition_id: target.value.startsWith('work-') ? null : target.value || null,
                work_id: target.value.startsWith('work-') ? target.value.slice(5) : null })
            id = published.edition_id
          } catch (e) {
            error.value = bi('投稿已保存，请在审核队列核对发布状态。', 'Submission saved. Check the review queue.') + ' ' + (e as Error).message
            await closeDialogWithMotion(dialog.value)
            return
          }
        }
      }
    } else return
    emit('saved', id)
    await closeDialogWithMotion(dialog.value)
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <StatusNotice v-model:message="error" />
  <dialog ref="dialog" class="catalog-modal-dialog" :aria-label="dialogTitle" @close="reset" @cancel="busy && $event.preventDefault()">
    <header class="catalog-modal-header">
      <h2>{{ dialogTitle }}</h2>
    </header>
    <form class="catalog-modal-body upload-form" @submit.prevent="save">
      <label v-if="!origin && !revision">PDF / EPUB / DOCX · 100 MiB · TXT / MD / TeX / HTML · 10 MiB
        <input type="file" accept=".pdf,.epub,.docx,.txt,.md,.tex,.html" :disabled="busy" @change="inspect" />
      </label>
      <p v-if="busy" role="status">{{ bi('正在处理…', 'Processing…') }}</p>
      <template v-if="record && book">
        <template v-if="!shared && record.format === 'pdf'">
          <label><input v-model="linkPdf" type="checkbox" :disabled="busy" /> {{ bi('同步 PDF 到项目', 'Link PDF to project') }}</label>
          <UiSelect
            v-if="linkPdf && destinations.length" v-model="destination" :options="destinations" :disabled="busy"
            :aria-label="bi('目标项目', 'Destination project')" />
          <small v-else-if="linkPdf">{{ bi('创建个人空间', 'Create personal space') }}</small>
        </template>
        <strong>{{ picked?.name || book.title }} · {{ record.format.toUpperCase() }} · {{ (record.size / 1048576).toFixed(2) }} MiB</strong>
        <small v-if="record.evidence" class="muted">{{ bi('分类依据', 'Classification') }} · {{ record.vocabulary }} · {{ Object.values(record.evidence).join(' · ') || bi('待补充', 'Unclassified') }}</small>
        <BookFields v-if="!itemId || shared" v-model="book" />
        <template v-if="shared">
          <label v-if="direct && editions.length">{{ bi('发现相近书目，请核对版次', 'Possible matches. Check the edition.') }}
            <UiSelect v-model="target" :aria-label="bi('目标版本', 'Target edition')" :options="suggestions" />
          </label>
          <label>{{ bi('传播授权依据（选填）', 'Distribution permission (optional)') }}<input v-model.trim="rights" maxlength="500" /></label>
          <label><input v-model="confirmed" type="checkbox" required /> {{ bi('我有权向全部站内成员共享以上书目和文件。', 'I have permission to share this metadata and file with all members.') }}</label>
        </template>
      </template>
      <footer class="ui-pill-list">
        <button type="button" :disabled="busy" @click="closeDialogWithMotion(dialog)">{{ bi('取消', 'Cancel') }}</button>
        <button class="button-primary" :disabled="busy || !book || (shared && !confirmed)">
          {{ direct ? bi('确认发布', 'Publish') : shared ? bi('提交审核', 'Submit for review') : bi('保存到个人库', 'Save privately') }}
        </button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.upload-form { display: grid; gap: var(--space-3); overflow-wrap: anywhere }
.upload-form input:not([type=checkbox]) { width: 100%; min-width: 0 }
footer { justify-content: flex-end; position: sticky; bottom: 0; background: var(--paper); padding-block: var(--space-2) }
</style>
