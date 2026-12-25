<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { request } from '../api'
import { personal, useBookLabels, type Book, type PrivateFiles } from '../api/library'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import LibraryReader from './LibraryReader.vue'
import LibraryUpload from './LibraryUpload.vue'
import BookFields from './BookFields.vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'

const props = defineProps<{ itemId: string; shared: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const { bi } = useI18n()
const { subjects, kinds } = useBookLabels()
const data = ref<PrivateFiles>()
const error = ref('')
const notice = ref('')
const upload = ref<InstanceType<typeof LibraryUpload>>()
const submission = ref<InstanceType<typeof LibraryUpload>>()
const editor = ref<HTMLDialogElement>()
const removal = ref<HTMLDialogElement>()
const fileId = ref('')
const draft = ref<Book>({ title: '', authors: '', edition: '', identifier: '', kind: '', subjects: [] })
const path = personal + '/items/' + props.itemId
async function load() {
  try {
    data.value = await request<PrivateFiles>(path + '/files')
  } catch (e) { error.value = (e as Error).message }
}
function edit() {
  const values = data.value?.classification
  draft.value.kind = values?.kind ?? ''
  draft.value.subjects = [...(values?.subjects ?? [])]
  editor.value?.showModal()
}
async function change(action: 'classify' | 'unlink' | 'delete' | 'upload', id = '') {
  try {
    if (action === 'classify') {
      const { kind, subjects } = draft.value
      await request(path + '/classification', 'PATCH', { kind, subjects })
      await closeDialogWithMotion(editor.value)
    } else if (action === 'unlink') {
      await request(personal + '/library-links/' + id, 'DELETE')
    } else if (action === 'delete') {
      await request(personal + '/files/' + fileId.value, 'DELETE')
      await closeDialogWithMotion(removal.value)
    }
    notice.value = bi('个人文献已更新', 'Personal library updated')
    await load()
    emit('changed')
  } catch (e) { error.value = (e as Error).message }
}
onMounted(load)
</script>

<template>
  <section v-if="data" class="private-files">
    <div class="ui-pill-list">
      <strong>{{ bi('原文与分类', 'Files & classification') }}</strong>
      <span v-if="data.classification?.kind" class="ui-pill ui-pill-accent">{{ kinds[data.classification.kind] }}</span>
      <span v-for="key in data.classification?.subjects" :key="key" class="ui-pill">{{ subjects[key] }}</span>
      <button type="button" @click="edit">{{ bi('修改分类', 'Edit categories') }}</button>
      <button type="button" @click="upload?.open()">{{ bi('添加附件', 'Attach file') }}</button>
    </div>
    <div v-for="link in data.links" :key="link.edition_id" class="ui-pill-list">
      <RouterLink v-if="link.book" :to="'/library/' + link.edition_id">{{ bi('公共图书馆', 'Shared library') }} · {{ link.book.title }}</RouterLink>
      <span v-else class="ui-pill ui-pill-warning">{{ bi('馆藏已下架', 'Edition unavailable') }}</span>
      <LibraryReader v-if="link.files" :files="link.files" />
      <button type="button" @click="change('unlink', link.edition_id)">{{ bi('解除关联', 'Unlink') }}</button>
    </div>
    <div v-for="file in data.files" :key="file.id" class="ui-pill-list">
      <span>{{ file.book.title }}</span>
      <LibraryReader :files="[file]" scope="private" />
      <button v-if="shared" type="button" @click="submission?.open(file)">{{ bi('投稿到公共图书馆', 'Contribute to library') }}</button>
      <button type="button" class="button-danger" @click="fileId = file.id; removal?.showModal()">{{ bi('删除附件', 'Delete file') }}</button>
    </div>
    <LibraryUpload ref="upload" :item-id="itemId" @saved="change('upload')" />
    <LibraryUpload v-if="shared" ref="submission" shared @saved="notice = bi('投稿已保存', 'Contribution saved')" />
    <dialog ref="editor" class="catalog-modal-dialog" :aria-label="bi('修改分类', 'Edit categories')">
      <div class="catalog-modal-body">
        <BookFields v-model="draft" classification-only />
        <div class="ui-pill-list">
          <button type="button" @click="closeDialogWithMotion(editor)">{{ bi('取消', 'Cancel') }}</button>
          <button type="button" class="button-primary" @click="change('classify')">{{ bi('保存分类', 'Save classification') }}</button>
        </div>
      </div>
    </dialog>
    <dialog ref="removal" class="catalog-modal-dialog" :aria-label="bi('删除附件', 'Delete file')">
      <div class="catalog-modal-body">
        <p>{{ bi('永久删除此私人附件？书目与笔记将保留。', 'Permanently delete this private file? Notes and metadata will be kept.') }}</p>
        <button type="button" @click="closeDialogWithMotion(removal)">{{ bi('取消', 'Cancel') }}</button>
        <button type="button" class="button-danger" @click="change('delete')">{{ bi('确认删除', 'Delete file') }}</button>
      </div>
    </dialog>
  </section>
  <StatusNotice v-model:message="error" />
  <SuccessToast v-model:message="notice" />
</template>

<style scoped>
.private-files { display: grid; gap: var(--space-3); margin-block: var(--space-4); overflow-wrap: anywhere }
</style>
