<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from '../stores/locale'
import {
  THEME_PRESETS,
  useAppearance,
  type CornerStyle,
  type DensityMode,
  type FontScale,
  type ReadingFont,
  type ReadingWidth,
} from '../stores/appearance'

const appearance = useAppearance()
const { bi } = useI18n()

function presetName(preset: (typeof THEME_PRESETS)[number]) {
  return bi(preset.name, preset.englishName)
}

const densityOptions = computed<{ value: DensityMode; label: string }[]>(() => [
  { value: 'compact', label: bi('紧凑', 'Compact') },
  { value: 'comfortable', label: bi('标准', 'Standard') },
  { value: 'spacious', label: bi('舒展', 'Spacious') },
])

const fontScaleOptions = computed<{ value: FontScale; label: string }[]>(() => [
  { value: 'sm', label: bi('小 92%', 'Small 92%') },
  { value: 'md', label: bi('标准', 'Default') },
  { value: 'lg', label: bi('大 108%', 'Large 108%') },
  { value: 'xl', label: bi('特大 115%', 'XL 115%') },
])

const cornerOptions = computed<{ value: CornerStyle; label: string }[]>(() => [
  { value: 'sharp', label: bi('利落', 'Sharp') },
  { value: 'rounded', label: bi('圆润', 'Rounded') },
  { value: 'soft', label: bi('柔和', 'Soft') },
])

const readingWidthOptions = computed<{ value: ReadingWidth; label: string }[]>(() => [
  { value: 'narrow', label: bi('聚焦 760px', 'Narrow 760px') },
  { value: 'standard', label: bi('标准 880px', 'Standard 880px') },
  { value: 'wide', label: bi('宽幅 1120px', 'Wide 1120px') },
])

const readingFontOptions = computed<{ value: ReadingFont; label: string }[]>(() => [
  { value: 'sans', label: bi('现代无衬线', 'Modern Sans') },
  { value: 'serif', label: bi('学术衬线', 'Academic Serif') },
])

</script>

<template>
  <div class="appearance-settings">
<section class="settings-group" aria-labelledby="appearance-themes-heading">
      <h3 id="appearance-themes-heading">{{ bi('主题', 'Theme') }}</h3>

      <div class="appearance-theme-grid" role="radiogroup" :aria-label="bi('选择主题配色', 'Select color theme')">
        <button
          v-for="preset in THEME_PRESETS"
          :key="preset.id"
          type="button"
          class="theme-card"
          role="radio"
          :aria-checked="appearance.resolvedTheme === preset.id"
          :class="{ 'is-active': appearance.resolvedTheme === preset.id }"
          @click="appearance.setTheme(preset.id, $event)"
        >
          <div
            class="theme-mockup"
            aria-hidden="true"
            :style="{ background: preset.swatch.bg, borderColor: preset.swatch.line }"
          >
            <div class="theme-mockup-topbar" :style="{ background: preset.swatch.topbar }">
              <span class="theme-mockup-dot" :style="{ background: preset.swatch.accent }" />
              <span class="theme-mockup-bar" />
              <span class="theme-mockup-pill" />
            </div>
            <div class="theme-mockup-body">
              <div class="theme-mockup-sidebar" :style="{ background: preset.swatch.sidebar, borderColor: preset.swatch.line }">
                <span :style="{ background: preset.swatch.accent, opacity: 0.32 }" />
                <span :style="{ background: preset.swatch.ink, opacity: 0.14 }" />
                <span :style="{ background: preset.swatch.ink, opacity: 0.1 }" />
              </div>
              <div class="theme-mockup-main" :style="{ background: preset.swatch.card, borderColor: preset.swatch.line }">
                <div class="theme-mockup-pills">
                  <span :style="{ background: preset.swatch.accent }" />
                  <span :style="{ background: preset.swatch.ink, opacity: 0.16 }" />
                </div>
                <div class="theme-mockup-lines">
                  <span :style="{ background: preset.swatch.ink, opacity: 0.24 }" />
                  <span :style="{ background: preset.swatch.ink, opacity: 0.13 }" />
                </div>
              </div>
            </div>
          </div>

          <strong class="theme-card-label">{{ presetName(preset) }}</strong>
          <span v-if="appearance.resolvedTheme === preset.id" class="theme-check-badge" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>
          </span>
        </button>
      </div>
</section>

    <section class="settings-group" aria-labelledby="appearance-layout-heading">
      <h3 id="appearance-layout-heading">{{ bi('版面密度与阅读排版', 'Layout Density & Typography') }}</h3>

      <div class="settings-row appearance-control-row">
        <div>
          <h4>{{ bi('界面密度', 'Interface Density') }}</h4>
          <p>{{ bi('紧凑模式适合查看高密度 Gaia 星表与粒子表；舒展模式增加呼吸留白。', 'Compact fits dense catalogs and particle tables; Spacious adds breathing room.') }}</p>
        </div>
        <div class="ui-segmented" role="group" :aria-label="bi('界面密度', 'Interface density')">
          <button
            v-for="opt in densityOptions"
            :key="opt.value"
            type="button"
            :aria-pressed="appearance.density === opt.value"
            @click="appearance.update('density', opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="settings-row appearance-control-row">
        <div>
          <h4>{{ bi('阅读字号缩放', 'Font Scale') }}</h4>
          <p>{{ bi('等比调整全局文字与公式阅读字号，兼顾小屏笔记本与 4K 显示器。', 'Scale text and math formulas proportionally across laptops and 4K monitors.') }}</p>
        </div>
        <div class="ui-segmented" role="group" :aria-label="bi('阅读字号缩放', 'Font scale')">
          <button
            v-for="opt in fontScaleOptions"
            :key="opt.value"
            type="button"
            :aria-pressed="appearance.fontScale === opt.value"
            @click="appearance.update('fontScale', opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="settings-row appearance-control-row">
        <div>
          <h4>{{ bi('边角风格', 'Corner Style') }}</h4>
          <p>{{ bi('调整面板、卡片、输入框与按钮的圆角气质。', 'Customize border radius across panels, cards, inputs, and buttons.') }}</p>
        </div>
        <div class="ui-segmented" role="group" :aria-label="bi('边角风格', 'Corner style')">
          <button
            v-for="opt in cornerOptions"
            :key="opt.value"
            type="button"
            :aria-pressed="appearance.cornerStyle === opt.value"
            @click="appearance.update('cornerStyle', opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="settings-row appearance-control-row">
        <div>
          <h4>{{ bi('对话与正文阅读列宽', 'Reading Column Width') }}</h4>
          <p>{{ bi('宽幅模式便于阅读包含宽表格、长公式和脚本的模型回答。', 'Wide layout helps when reading wide tables, equations, and scripts.') }}</p>
        </div>
        <div class="ui-segmented" role="group" :aria-label="bi('正文阅读列宽', 'Reading column width')">
          <button
            v-for="opt in readingWidthOptions"
            :key="opt.value"
            type="button"
            :aria-pressed="appearance.readingWidth === opt.value"
            @click="appearance.update('readingWidth', opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="settings-row appearance-control-row">
        <div>
          <h4>{{ bi('长文阅读字体', 'Reading Font') }}</h4>
          <p>{{ bi('使用本机已安装字体，在现代无衬线与传统学术衬线间切换，不请求外部字体服务。', 'Switch between local sans-serif and academic serif fonts without remote font requests.') }}</p>
        </div>
        <div class="ui-segmented" role="group" :aria-label="bi('长文阅读字体', 'Reading font')">
          <button
            v-for="opt in readingFontOptions"
            :key="opt.value"
            type="button"
            :aria-pressed="appearance.readingFont === opt.value"
            @click="appearance.update('readingFont', opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>
    </section>

    <section class="settings-group" aria-labelledby="appearance-surface-heading">
      <div class="settings-group-head">
        <div>
          <h3 id="appearance-surface-heading">{{ bi('视觉质感与性能控制', 'Visual Effects & Performance') }}</h3>
          <p class="small muted">{{ bi('所有可能影响 GPU 渲染、合成层或电量消耗的视觉特效均支持独立开关，也可一键切换轻量性能模式。', 'Toggle GPU-intensive visual layers independently or enable one-click Performance Mode.') }}</p>
        </div>
        <div class="appearance-perf-actions">
          <button
            type="button"
            class="appearance-perf-btn"
            @click="appearance.setPerformanceMode(!appearance.isPerformanceMode)"
          >
            {{ appearance.isPerformanceMode ? bi('恢复全部视觉质感', 'Restore All Effects') : bi('一键性能模式', 'Performance Mode') }}
          </button>
        </div>
      </div>

      <label class="settings-row settings-switch-row">
        <div>
          <h4 class="appearance-effect-title">{{ bi('天文背景元素', 'Celestial Backdrop') }} <span class="appearance-perf-tag">SVG</span></h4>
          <p>{{ bi('在页面整体背景呈现天球轨道、星座连线与星点，自动适配当前主题；关闭后直接卸载矢量背景层并恢复纯面板底面。', 'Render theme-adaptive orbits, constellations, and stars behind workspaces.') }}</p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :checked="appearance.astroBackdrop"
          @change="appearance.update('astroBackdrop', ($event.target as HTMLInputElement).checked)"
        />
      </label>

      <label class="settings-row settings-switch-row appearance-sub-switch" :class="{ 'is-muted': !appearance.astroBackdrop || appearance.reducedMotion }">
        <div>
          <h4 class="appearance-effect-title">{{ bi('背景动态效果', 'Backdrop Motion') }} <span class="appearance-perf-tag">{{ bi('持续动画', 'Motion') }}</span></h4>
          <p>
            {{ bi('开启轨道公转、星点呼吸与流星微光；关闭后保留静止星图并释放合成层。', 'Enable orbital motion and starlight breathing; turn off for a static sky.') }}
            <template v-if="appearance.astroBackdrop && appearance.reducedMotion">{{ bi('（已开启“减少界面动效”，当前已暂停）', ' (Paused while Reduced Motion is on)') }}</template>
          </p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :checked="appearance.astroMotion"
          :disabled="!appearance.astroBackdrop || appearance.reducedMotion"
          @change="appearance.update('astroMotion', ($event.target as HTMLInputElement).checked)"
        />
      </label>

      <label class="settings-row settings-switch-row">
        <div>
          <h4 class="appearance-effect-title">{{ bi('柔和背景氛围', 'Ambient Gradients') }} <span class="appearance-perf-tag">{{ bi('渐变绘制', 'Gradients') }}</span></h4>
          <p>{{ bi('工作区外层画布与银河光晕呈现多点径向色彩过渡；关闭后切换为纯净单色底，减少大面积渐变重绘。', 'Multi-point radial gradients across the outer canvas; disable for solid backgrounds.') }}</p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :checked="appearance.ambientBg"
          @change="appearance.update('ambientBg', ($event.target as HTMLInputElement).checked)"
        />
      </label>

      <label class="settings-row settings-switch-row">
        <div>
          <h4 class="appearance-effect-title">{{ bi('毛玻璃模糊效果', 'Frosted Glass Blur') }} <span class="appearance-perf-tag">backdrop-filter</span></h4>
          <p>{{ bi('为顶栏、侧栏、悬浮输入舱、下拉菜单、提示气泡与弹窗遮罩启用实时背景模糊；关闭后全局零 backdrop-filter 开销。', 'Enable real-time blur on topbars, sidebars, menus, and dialogs.') }}</p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :checked="appearance.glassBlur"
          @change="appearance.update('glassBlur', ($event.target as HTMLInputElement).checked)"
        />
      </label>

      <label class="settings-row settings-switch-row">
        <div>
          <h4 class="appearance-effect-title">{{ bi('物理光影与扩散阴影', 'Physical Shadows & Sheen') }} <span class="appearance-perf-tag">{{ bi('阴影光栅', 'Shadows') }}</span></h4>
          <p>{{ bi('为卡片、导航栏、输入舱与弹窗呈现多层扩散阴影、顶部 1px 物理内高光及微光扫线；关闭后切换为极简平面边框以降低绘制开销。', 'Multi-layered diffused shadows and 1px specular highlights; disable for flat borders.') }}</p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :checked="appearance.surfaceShadows"
          @change="appearance.update('surfaceShadows', ($event.target as HTMLInputElement).checked)"
        />
      </label>

      <label class="settings-row settings-switch-row">
        <div>
          <h4 class="appearance-effect-title">{{ bi('减少界面动效', 'Reduce Motion') }} <span class="appearance-perf-tag">{{ bi('过渡动画', 'Transitions') }}</span></h4>
          <p>{{ bi('关闭全部界面过渡、微光骨架屏、进度闪光、悬停与按压缩放动画，同时始终尊重系统级减弱动态设置。', 'Disable UI transitions, shimmer skeletons, and hover scaling while respecting OS settings.') }}</p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :checked="appearance.reducedMotion"
          @change="appearance.update('reducedMotion', ($event.target as HTMLInputElement).checked)"
        />
      </label>
    </section>
  </div>
</template>

<style scoped>
.appearance-settings {
  display: grid;
  gap: 0;
}

.appearance-sub-switch > div {
  padding-left: 14px;
  border-left: 2px solid color-mix(in srgb, var(--accent) 28%, var(--line));
}

.appearance-sub-switch.is-muted > div {
  opacity: 0.58;
}

.appearance-perf-actions {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.appearance-perf-btn {
  min-height: 32px;
  padding: 5px 12px;
  font-size: 12.5px;
  font-weight: 550;
}

.appearance-effect-title {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.appearance-perf-tag {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 7px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line);
  background: var(--surface-tint);
  color: var(--ink-tertiary, var(--muted));
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1;
}

.appearance-theme-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin: 14px 0 6px;
}

.theme-card {
  position: relative;
  display: grid;
  gap: 10px;
  align-content: start;
  padding: 12px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-card);
  background: var(--sf-pointer-spotlight), var(--specular-spot), var(--surface-glass-card);
  box-shadow: var(--shadow-card);
  color: var(--ink);
  text-align: left;
  cursor: pointer;
  transition:
    --sf-spot-alpha 260ms var(--ease-out),
    transform var(--duration-fast) var(--ease-out),
    border-color var(--duration-fast) var(--ease-out),
    box-shadow var(--duration-fast) var(--ease-out),
    background-color var(--duration-fast) var(--ease-out);
}

.theme-card:hover {
  transform: translateY(-2.5px);
  border-color: color-mix(in srgb, var(--accent) 48%, var(--line-strong));
  box-shadow: var(--shadow-card-hover);
}

.theme-card:active {
  transform: scale(0.98);
}

.theme-card.is-active {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 20%, transparent), var(--shadow-card);
}

.theme-mockup {
  display: grid;
  gap: 5px;
  padding: 6px;
  border: 1px solid transparent;
  border-radius: 9px;
  height: 82px;
  box-sizing: border-box;
  transition: transform 240ms var(--ease-out);
}

.theme-card:hover .theme-mockup {
  transform: translateY(-1.5px) scale(1.012);
}

.theme-mockup-topbar {
  display: flex;
  align-items: center;
  gap: 5px;
  height: 15px;
  padding: 0 6px;
  border-radius: 5px;
}

.theme-mockup-dot {
  width: 6px;
  height: 6px;
  border-radius: 2px;
  flex: none;
}

.theme-mockup-bar {
  width: 28px;
  height: 4px;
  border-radius: 99px;
  background: rgb(255 255 255 / 55%);
}

.theme-mockup-pill {
  margin-left: auto;
  width: 20px;
  height: 6px;
  border-radius: 99px;
  background: rgb(255 255 255 / 26%);
}

.theme-mockup-body {
  display: grid;
  grid-template-columns: 30% minmax(0, 1fr);
  gap: 5px;
  min-height: 0;
  flex: 1;
}

.theme-mockup-sidebar,
.theme-mockup-main {
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 5px;
  display: grid;
  align-content: start;
  gap: 4px;
}

.theme-mockup-sidebar span {
  height: 5px;
  border-radius: 99px;
}

.theme-mockup-pills {
  display: flex;
  gap: 4px;
}

.theme-mockup-pills span {
  width: 26px;
  height: 6px;
  border-radius: 99px;
}

.theme-mockup-lines {
  display: grid;
  gap: 4px;
  margin-top: 3px;
}

.theme-mockup-lines span {
  height: 5px;
  border-radius: 99px;
}

.theme-mockup-lines span:last-child {
  width: 72%;
}

.theme-card-label {
  font-size: var(--r2-label);
  font-weight: 600;
  color: var(--ink);
}

.theme-check-badge {
  position: absolute;
  top: 15px;
  right: 15px;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 999px;
  background: var(--accent);
  color: var(--button-primary-ink, #fff);
  box-shadow: 0 2px 8px rgb(0 0 0 / 24%);
  animation: theme-badge-pop 280ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)) backwards;
}

@keyframes theme-badge-pop {
  from { opacity: 0; transform: scale(0.45); }
  to { opacity: 1; transform: scale(1); }
}

.theme-check-badge svg {
  width: 13px;
  height: 13px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2.5;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.appearance-control-row {
  flex-wrap: wrap;
  gap: 12px 20px;
}

.appearance-control-row > .ui-segmented {
  max-width: 100%;
  flex: 0 1 auto;
}


@media (max-width: 640px) {
  .appearance-theme-grid {
    gap: 8px;
  }
  .theme-card { padding: 8px; }
  .theme-mockup { height: 72px; }
}
</style>
