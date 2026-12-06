<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { ref } from 'vue'
import { ApiError, download } from '../api'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'

const { bi } = useI18n()
const dialog = ref<HTMLDialogElement | null>(null)
const busy = ref(false)
const error = ref('')
const message = ref('')

function open() {
  error.value = ''
  dialog.value?.showModal()
}

function close() {
  if (!busy.value) void closeDialogWithMotion(dialog.value)
}

async function confirmExport() {
  if (busy.value || !dialog.value?.open) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const date = new Date().toISOString().slice(0, 10)
    await download('/api/v1/account/export', `siderfolio-data-${date}.zip`)
    dialog.value?.close()
    message.value = bi('已将 ZIP 交给浏览器下载。', 'The ZIP was sent to your browser for download.')
  } catch (e) {
    error.value = e instanceof ApiError && e.code === 'account_export_too_large'
      ? bi('账户数据超过单次导出大小限制，未生成文件。', 'Account data exceeds the size limit for one export. No file was generated.')
      : bi('暂时无法导出账户数据，请重试。', 'Account data could not be exported. Please try again.')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="settings-group" aria-labelledby="account-export-heading">
    <div class="settings-group-head settings-group-head-compact">
      <div>
        <h3 id="account-export-heading">{{ bi('导出数据', 'Export Data') }}</h3>
        <p class="small muted">{{ bi('将账户基本信息和普通、已归档会话下载为 ZIP 文件。', 'Download basic account information and active and archived conversations as a ZIP file.') }}</p>
      </div>
      <div class="settings-archive-actions">
        <button type="button" :disabled="busy" @click="open">{{ bi('导出数据', 'Export Data') }}</button>
      </div>
    </div>
    <SuccessToast v-model:message="message" />
    <dialog ref="dialog" class="project-dialog account-preferences-dialog" aria-labelledby="account-export-title" aria-describedby="account-export-description" @cancel="busy && $event.preventDefault()">
      <header class="account-dialog-heading">
        <h2 id="account-export-title">{{ bi('导出账户数据', 'Export Account Data') }}</h2>
        <button type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="close">×</button>
      </header>
      <div id="account-export-description" class="account-export-description">
        <p>{{ bi('ZIP 包含你的基本账户信息，以及普通和已归档会话的可阅读 HTML 和 JSON。', 'The ZIP includes your basic account information and active and archived conversation transcripts as readable HTML and JSON.') }}</p>
        <p class="small muted">{{ bi('这不是项目备份。文件直接下载到本机，不会发送邮件。ZIP 包含私人内容，请妥善保存。', 'This is not a project backup. The file downloads directly to this device; no email is sent. Keep the ZIP private.') }}</p>
      </div>
      <StatusNotice v-if="error" :title="bi('数据导出未完成', 'Export Incomplete')" :message="error" @dismiss="error = ''" />
      <p v-if="busy" class="small muted account-export-progress" role="status">{{ bi('正在准备 ZIP，请稍候…', 'Preparing the ZIP file…') }}</p>
      <div class="project-actions">
        <button type="button" autofocus :disabled="busy" @click="close">{{ bi('取消', 'Cancel') }}</button>
        <button type="button" class="button-primary" :disabled="busy" @click="confirmExport">{{ busy ? bi('正在导出…', 'Exporting…') : bi('确认导出', 'Confirm Export') }}</button>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.account-export-description { display: grid; gap: var(--space-2); }
.account-export-progress { margin-top: var(--space-3); }
</style>
