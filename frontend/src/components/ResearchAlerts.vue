<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { request } from '../api'
import { useI18n } from '../stores/locale'
import { BRAND } from '../i18n/brand'
import { quietNow } from '../stores/workspacePreferences'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ owner: string; settings?: boolean }>()
const { bi } = useI18n()
const names = computed(() => ({
  compute: bi('N 体模拟完成', 'Simulation complete'),
  failure: bi('计算任务失败', 'Computation failed'),
  agent_done: bi('研究任务完成', 'Agent run finished'),
  agent_failed: bi('研究任务失败', 'Agent run failed'),
  agent_approval: bi('任务等待授权', 'Approval needed'),
  invite: bi('论文协作邀请', 'Paper invitation'),
  review: bi('论文批注', 'Paper comments'),
}))
type Topic = 'compute' | 'failure' | 'agent_done' | 'agent_failed' | 'agent_approval' | 'invite' | 'review'
type Mail = { topics: Topic[]; minutes: number }
const topics: Topic[] = ['compute', 'failure', 'agent_done', 'agent_failed', 'agent_approval', 'invite', 'review']
const endpoint = '/api/v1/workspace-preferences/alerts'
const storageKey = computed(() => 'astroagent.alerts.' + props.owner)
const error = ref('')
const notice = ref('')
const ready = ref(false)
const saving = ref(false)
const mail = ref<Mail>({ topics: [], minutes: 1440 })
const channels = ref<string[]>([])
let timer: number | undefined
let disposed = false
let checking = false
let cursor = new Date().toISOString()
function read() {
  try {
    const list = JSON.parse(localStorage.getItem(storageKey.value) || '[]')
    channels.value = Array.isArray(list) ? list : []
  } catch { channels.value = [] }
}
async function toggle(id: string, event: Event) {
  const input = event.target as HTMLInputElement
  const wantOn = input.checked
  error.value = ''
  const next = channels.value.filter(k => k !== id)
  try {
    if (wantOn) {
      if (id.startsWith('browser')) {
        if (!('Notification' in window)) {
          throw new Error(bi('当前浏览器不支持桌面通知。', 'Browser notifications are not supported.'))
        }
        const permission = Notification.permission === 'granted'
          ? 'granted'
          : await Notification.requestPermission()
        if (permission !== 'granted') {
          throw new Error(bi('浏览器未允许通知权限，请在站点设置中开启。', 'Notifications blocked. Allow notifications in browser site settings.'))
        }
      }
      next.push(id)
    }
    localStorage.setItem(storageKey.value, JSON.stringify(next))
    channels.value = next
  } catch (err) {
    input.checked = channels.value.includes(id)
    error.value = err instanceof Error ? err.message : String(err)
  }
}
async function update(payload: Mail): Promise<boolean> {
  saving.value = true
  error.value = ''
  try {
    mail.value = await request<Mail>(endpoint, 'PUT', payload)
    return true
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    return false
  } finally {
    saving.value = false
  }
}
async function toggleMail(k: Topic, event: Event) {
  const input = event.target as HTMLInputElement
  const wantOn = input.checked
  const active = mail.value.topics
  const nextTopics = wantOn
    ? (active.includes(k) ? active : [...active, k])
    : active.filter(x => x !== k)
  const ok = await update({ ...mail.value, topics: nextTopics })
  if (!ok) input.checked = mail.value.topics.includes(k)
}
async function check() {
  if (checking || disposed) return
  read()
  if (!channels.value.length) { cursor = new Date().toISOString(); return }
  if (quietNow()) return
  checking = true
  try {
    const data = await request<{until:string; counts:Partial<Record<Topic,number>>}>(endpoint + '?since=' + encodeURIComponent(cursor))
    if (disposed) return
    cursor = data.until
    for (const channel of ['site','browser']) {
      const text = topics.filter(k => channels.value.includes(channel + k) && data.counts[k])
        .map(k => names.value[k] + ' × ' + data.counts[k]).join(' · ')
      if (!text) continue
      if (channel === 'site') notice.value = text
      else if (document.hidden && 'Notification' in window && Notification.permission === 'granted') {
        new Notification(bi(BRAND.productName, BRAND.productNameEn), { body: text, tag: 'research-updates' })
      }
    }
  } catch (err) { if (!disposed) error.value = err instanceof Error ? err.message : String(err) }
  finally { checking = false }
}
onMounted(async () => {
  if (!props.settings) {
    timer = window.setInterval(check, 60000)
    return
  }
  read()
  try {
    const data = await request<{mail: Mail; ready: boolean}>(endpoint)
    mail.value = data.mail
    ready.value = data.ready
  } catch (err) { error.value = err instanceof Error ? err.message : String(err) }
})
onBeforeUnmount(() => { disposed = true; window.clearInterval(timer) })
</script>

<template>
  <section v-if="props.settings" class="settings-group">
    <div class="settings-group-head"><h3>{{ bi('科研动态','Research updates') }}</h3></div>
    <div class="channels muted"><span /><span>{{ bi('站内','App') }}</span><span>{{ bi('浏览器','Web') }}</span><span>{{ bi('邮件','Mail') }}</span></div>
    <div v-for="topic in topics" :key="topic" class="channels settings-row">
      <span>{{ names[topic] }}</span>
      <input
v-for="channel in ['site','browser']" :key="channel" class="settings-switch" type="checkbox" role="switch"
        :aria-label="names[topic] + ' ' + channel" :checked="channels.includes(channel + topic)" @change="toggle(channel + topic, $event)" />
      <input
type="checkbox" role="switch" class="settings-switch" :aria-label="names[topic] + ' Email'"
        :disabled="saving || (!ready && !mail.topics.length)" :checked="mail.topics.includes(topic)" @change="toggleMail(topic, $event)" />
    </div>
    <div v-if="mail.topics.length" class="settings-row">
      <h4>{{ bi('邮件汇总间隔','Email interval') }}</h4>
      <UiSelect
:model-value="mail.minutes" :disabled="saving" :aria-label="bi('汇总间隔','Interval')"
        :options="[60,360,1440].map(value => ({ value, label: value/60 + ' h' }))" @update:model-value="update({ ...mail, minutes: $event })" />
    </div>
    <p v-if="!ready" class="muted small">{{ bi('邮件服务未配置','Mail is unavailable') }}</p>
  </section>
  <SuccessToast v-model:message="notice" />
  <StatusNotice v-model:message="error" />
</template>
<style scoped>
.channels { display:grid; grid-template-columns: minmax(0,1fr) repeat(3, minmax(44px, 14%)); align-items:center; text-align:center; padding-block:12px; gap:4px; }
.channels > :first-child { text-align:left; }
.channels input { justify-self:center; }
</style>
