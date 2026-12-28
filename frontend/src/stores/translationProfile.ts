import { onBeforeUnmount, ref, watch } from 'vue'
import { request } from '../api'
import { identityUser } from '../identity-state'
import type { components } from '../types/generated'
import { preferences, waitForPreferenceSync } from './workspacePreferences'

export type Term = components['schemas']['Term']
type Profile = components['schemas']['Profile']
type Patch = Omit<components['schemas']['Change'], 'revision'>
export const profilePath = '/api/v1/library/translation-profile'

export function useTranslationProfile() {
  const profile = ref<Profile>()
  const failure = ref('')
  const saving = ref(false)
  let epoch = 0
  let loading = false
  function accept(value: Profile, current: number) {
    if (epoch === current && (!profile.value || value.revision > profile.value.revision)) {
      profile.value = value
    }
  }
  async function change(patch: Patch) {
    if (!profile.value || saving.value) return false
    const current = epoch
    saving.value = true
    failure.value = ''
    try {
      const result = await request<Profile>(profilePath, 'PUT', { revision: profile.value.revision, ...patch })
      accept(result, current)
      return current === epoch
    } catch (err) {
      if (current === epoch) failure.value = (err as Error).message
      return false
    } finally {
      if (current === epoch) saving.value = false
    }
  }
  async function load() {
    if (!identityUser.value || loading || saving.value || document.hidden) return
    const current = epoch
    loading = true
    try {
      const value = await request<Profile>(profilePath)
      if (current !== epoch) return
      accept(value, current)
      if (value.auto == null) {
        await waitForPreferenceSync()
        if (current === epoch && profile.value?.auto == null) {
          await change({ auto: preferences.autoTranslate === 'on' })
        }
      }
    } catch (err) {
      if (current === epoch) failure.value = (err as Error).message
    } finally {
      if (current === epoch) loading = false
    }
  }
  watch(() => identityUser.value?.id, () => {
    epoch++
    profile.value = undefined
    saving.value = loading = false
    failure.value = ''
    void load()
  }, { immediate: true })
  const timer = setInterval(load, 6000)
  window.addEventListener('focus', load)
  onBeforeUnmount(() => {
    epoch++
    clearInterval(timer)
    window.removeEventListener('focus', load)
  })
  return { profile, change, failure, saving, load }
}
