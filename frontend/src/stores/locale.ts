import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { MESSAGES } from '../i18n/messages'
import { BRAND } from '../i18n/brand'

export type Locale = 'zh-CN' | 'en'
export const LOCALE_STORAGE_KEY = 'astroagent.locale.v1'

const currentLocale = ref<Locale>('zh-CN')
let initialized = false

function normalizeLocale(value: unknown): Locale {
  if (value === 'en' || value === 'en-US') return 'en'
  if (value === 'zh-CN' || value === 'zh') return 'zh-CN'
  return 'zh-CN'
}

export function loadSavedLocale(): Locale {
  try {
    const raw = localStorage.getItem(LOCALE_STORAGE_KEY)
    if (raw) return normalizeLocale(raw)
  } catch { /* Ignore storage unavailability */ }
  return 'zh-CN'
}

export function applyLocaleToDom(locale: Locale) {
  if (typeof document === 'undefined') return
  document.documentElement.lang = locale
  document.documentElement.dataset.locale = locale
  document.title = MESSAGES[locale]['app.title'] || (locale === 'en' ? BRAND.productNameEn : BRAND.productName)
}

export function persistLocale(locale: Locale) {
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, locale)
  } catch { /* Ignore storage quota or private mode restrictions */ }
}

export function initLocale(): Locale {
  if (!initialized && typeof window !== 'undefined') {
    initialized = true
    currentLocale.value = loadSavedLocale()
  }
  applyLocaleToDom(currentLocale.value)
  return currentLocale.value
}

export function setActiveLocale(locale: Locale) {
  const next = normalizeLocale(locale)
  currentLocale.value = next
  persistLocale(next)
  applyLocaleToDom(next)
}

export function activeLocale(): Locale {
  return currentLocale.value
}

export function translate(key: string, params?: Record<string, string | number>, locale: Locale = currentLocale.value): string {
  const table = MESSAGES[locale] || MESSAGES['zh-CN']
  let template = table[key] ?? MESSAGES['zh-CN'][key] ?? key
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      template = template.replaceAll(`{${k}}`, String(v))
    }
  }
  return template
}

export function bilingual(zh: string, en: string): string {
  return currentLocale.value === 'en' ? en : zh
}

const localeRef = computed<Locale>({
  get: () => currentLocale.value,
  set: (next: Locale) => setActiveLocale(next),
})
const isEnRef = computed(() => currentLocale.value === 'en')
const intlLocaleRef = computed(() => (currentLocale.value === 'en' ? 'en-US' : 'zh-CN'))

function toggleActiveLocale() {
  setActiveLocale(currentLocale.value === 'zh-CN' ? 'en' : 'zh-CN')
}

function translateCurrent(key: string, params?: Record<string, string | number>): string {
  return translate(key, params, currentLocale.value)
}

export const useLocale = defineStore('locale', () => ({
  locale: localeRef,
  isEn: isEnRef,
  intlLocale: intlLocaleRef,
  setLocale: setActiveLocale,
  toggleLocale: toggleActiveLocale,
  t: translateCurrent,
  bi: bilingual,
}))

export function useI18n() {
  return {
    locale: localeRef,
    isEn: isEnRef,
    intlLocale: intlLocaleRef,
    setLocale: setActiveLocale,
    toggleLocale: toggleActiveLocale,
    t: translateCurrent,
    bi: bilingual,
  }
}
