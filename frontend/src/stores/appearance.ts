import { defineStore } from 'pinia'
import { runThemeViewTransition, type ThemeTransitionOrigin } from '../utils/motionEngine'

export type ThemeId = 'obsidian' | 'emerald'
export type DensityMode = 'compact' | 'comfortable' | 'spacious'
export type FontScale = 'sm' | 'md' | 'lg' | 'xl'
export type CornerStyle = 'sharp' | 'rounded' | 'soft'
export type ReadingWidth = 'narrow' | 'standard' | 'wide'
export type ReadingFont = 'sans' | 'serif'

export interface ThemePreset {
  id: ThemeId
  name: string
  englishName: string
  mode: 'light' | 'dark'
  swatch: {
    topbar: string
    bg: string
    sidebar: string
    card: string
    accent: string
    ink: string
    line: string
  }
}

export interface AppearancePreferences {
  theme: ThemeId
  density: DensityMode
  fontScale: FontScale
  cornerStyle: CornerStyle
  readingWidth: ReadingWidth
  readingFont: ReadingFont
  ambientBg: boolean
  astroBackdrop: boolean
  astroMotion: boolean
  glassBlur: boolean
  surfaceShadows: boolean
  reducedMotion: boolean
}

export const THEME_PRESETS: readonly ThemePreset[] = [
  {
    id: 'obsidian',
    name: '深色',
    englishName: 'Dark',
    mode: 'dark',
    swatch: {
      topbar: '#011826',
      bg: '#011826',
      sidebar: '#051f30',
      card: '#0d2d42',
      accent: '#76c1e1',
      ink: '#e5f2fa',
      line: '#244358',
    },
  },
  {
    id: 'emerald',
    name: '浅色',
    englishName: 'Light',
    mode: 'light',
    swatch: {
      topbar: '#fbfdff',
      bg: '#eaf2f8',
      sidebar: '#f2f7fb',
      card: '#fbfdff',
      accent: '#145679',
      ink: '#102d42',
      line: '#d1e1ed',
    },
  },
] as const

export const APPEARANCE_STORAGE_KEY = 'astroagent.appearance.v1'
const STORAGE_KEY = APPEARANCE_STORAGE_KEY

export const DEFAULT_APPEARANCE: AppearancePreferences = {
  theme: 'obsidian',
  density: 'comfortable',
  fontScale: 'md',
  cornerStyle: 'rounded',
  readingWidth: 'standard',
  readingFont: 'sans',
  ambientBg: true,
  astroBackdrop: true,
  astroMotion: true,
  glassBlur: true,
  surfaceShadows: true,
  reducedMotion: false,
}

function isThemeId(value: unknown): value is ThemeId {
  return typeof value === 'string' && THEME_PRESETS.some(item => item.id === value)
}
export function loadSavedAppearance(): AppearancePreferences {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return { ...DEFAULT_APPEARANCE }
    const parsed = JSON.parse(raw) as Partial<AppearancePreferences>
    return {
      theme: isThemeId(parsed.theme) ? parsed.theme : DEFAULT_APPEARANCE.theme,
      density: parsed.density === 'compact' || parsed.density === 'comfortable' || parsed.density === 'spacious'
        ? parsed.density : DEFAULT_APPEARANCE.density,
      fontScale: parsed.fontScale === 'sm' || parsed.fontScale === 'md' || parsed.fontScale === 'lg' || parsed.fontScale === 'xl'
        ? parsed.fontScale : DEFAULT_APPEARANCE.fontScale,
      cornerStyle: parsed.cornerStyle === 'sharp' || parsed.cornerStyle === 'rounded' || parsed.cornerStyle === 'soft'
        ? parsed.cornerStyle : DEFAULT_APPEARANCE.cornerStyle,
      readingWidth: parsed.readingWidth === 'narrow' || parsed.readingWidth === 'standard' || parsed.readingWidth === 'wide'
        ? parsed.readingWidth : DEFAULT_APPEARANCE.readingWidth,
      readingFont: parsed.readingFont === 'sans' || parsed.readingFont === 'serif'
        ? parsed.readingFont : DEFAULT_APPEARANCE.readingFont,
      ambientBg: typeof parsed.ambientBg === 'boolean' ? parsed.ambientBg : DEFAULT_APPEARANCE.ambientBg,
      astroBackdrop: typeof parsed.astroBackdrop === 'boolean' ? parsed.astroBackdrop : DEFAULT_APPEARANCE.astroBackdrop,
      astroMotion: typeof parsed.astroMotion === 'boolean' ? parsed.astroMotion : DEFAULT_APPEARANCE.astroMotion,
      glassBlur: typeof parsed.glassBlur === 'boolean' ? parsed.glassBlur : DEFAULT_APPEARANCE.glassBlur,
      surfaceShadows: typeof parsed.surfaceShadows === 'boolean' ? parsed.surfaceShadows : DEFAULT_APPEARANCE.surfaceShadows,
      reducedMotion: typeof parsed.reducedMotion === 'boolean' ? parsed.reducedMotion : DEFAULT_APPEARANCE.reducedMotion,
    }
  } catch {
    return { ...DEFAULT_APPEARANCE }
  }
}

export function applyAppearanceToDom(prefs: AppearancePreferences) {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  const activeTheme = isThemeId(prefs.theme) ? prefs.theme : DEFAULT_APPEARANCE.theme
  const meta = THEME_PRESETS.find(item => item.id === activeTheme) ?? THEME_PRESETS[0]!
  root.dataset.theme = activeTheme
  root.dataset.themeMode = meta.mode
  root.dataset.density = prefs.density
  root.dataset.fontScale = prefs.fontScale
  root.dataset.radius = prefs.cornerStyle
  root.dataset.readingWidth = prefs.readingWidth
  root.dataset.readingFont = prefs.readingFont
  root.dataset.ambient = prefs.ambientBg ? 'on' : 'off'
  root.dataset.astroBackdrop = prefs.astroBackdrop ? 'on' : 'off'
  root.dataset.astroMotion = prefs.astroBackdrop && prefs.astroMotion && !prefs.reducedMotion ? 'on' : 'off'
  root.dataset.glass = prefs.glassBlur ? 'on' : 'off'
  root.dataset.shadows = prefs.surfaceShadows ? 'on' : 'off'
  root.dataset.motion = prefs.reducedMotion ? 'reduced' : 'normal'
}

function persistAppearance(prefs: AppearancePreferences) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs))
  } catch { /* Ignore storage quota or private mode restrictions. */ }
}

let initialized = false

export function initAppearance() {
  if (initialized || typeof window === 'undefined') return
  initialized = true
  applyAppearanceToDom(loadSavedAppearance())
}

export const useAppearance = defineStore('appearance', {
  state: (): AppearancePreferences => loadSavedAppearance(),
  getters: {
    resolvedTheme(): ThemeId {
      return this.theme
    },
    resolvedPreset(): ThemePreset {
      const id = this.resolvedTheme
      return THEME_PRESETS.find(item => item.id === id) ?? THEME_PRESETS[0]!
    },
    isDefault(): boolean {
      return (Object.keys(DEFAULT_APPEARANCE) as (keyof AppearancePreferences)[])
        .every(key => this[key] === DEFAULT_APPEARANCE[key])
    },
    isPerformanceMode(): boolean {
      return !this.astroBackdrop && !this.ambientBg && !this.glassBlur && !this.surfaceShadows && this.reducedMotion
    },
    activeEffectCount(): number {
      return [
        this.astroBackdrop,
        this.astroBackdrop && this.astroMotion && !this.reducedMotion,
        this.ambientBg,
        this.glassBlur,
        this.surfaceShadows,
        !this.reducedMotion,
      ].filter(Boolean).length
    },
  },
  actions: {
    apply() {
      const prefs: AppearancePreferences = {
        theme: this.theme,
        density: this.density,
        fontScale: this.fontScale,
        cornerStyle: this.cornerStyle,
        readingWidth: this.readingWidth,
        readingFont: this.readingFont,
        ambientBg: this.ambientBg,
        astroBackdrop: this.astroBackdrop,
        astroMotion: this.astroMotion,
        glassBlur: this.glassBlur,
        surfaceShadows: this.surfaceShadows,
        reducedMotion: this.reducedMotion,
      }
      persistAppearance(prefs)
      applyAppearanceToDom(prefs)
    },
    setTheme(id: ThemeId, origin?: ThemeTransitionOrigin) {
      if (this.resolvedTheme === id) return
      const commit = () => {
        this.theme = id
        this.apply()
      }
      if (origin !== undefined) {
        runThemeViewTransition(commit, origin)
      } else {
        commit()
      }
    },
    update<K extends keyof AppearancePreferences>(key: K, value: AppearancePreferences[K]) {
      ;(this as AppearancePreferences)[key] = value
      this.apply()
    },
    setPerformanceMode(enabled: boolean) {
      if (enabled) {
        this.astroBackdrop = false
        this.astroMotion = false
        this.ambientBg = false
        this.glassBlur = false
        this.surfaceShadows = false
        this.reducedMotion = true
      } else {
        this.astroBackdrop = true
        this.astroMotion = true
        this.ambientBg = true
        this.glassBlur = true
        this.surfaceShadows = true
        this.reducedMotion = false
      }
      this.apply()
    },
    resetDefaults() {
      Object.assign(this, DEFAULT_APPEARANCE)
      this.apply()
    },
  },
})
