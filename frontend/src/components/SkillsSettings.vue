<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { useSkills } from '../stores/skills'
import SkillDetailDialog from './SkillDetailDialog.vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'

const skillsStore = useSkills()
const { bi } = useI18n()
const detailDialog = ref<InstanceType<typeof SkillDetailDialog> | null>(null)
const notice = ref('')

const enabledCount = computed(() => skillsStore.skills.filter(s => s.enabled !== false).length)
const builtinToolCount = computed(() => skillsStore.tools.filter(t => t.source !== 'external_mcp').length)
const externalToolCount = computed(() => skillsStore.tools.filter(t => t.source === 'external_mcp').length)

function openSkillDetail(skillId: string) {
  void detailDialog.value?.openSkill(skillId)
}

function openToolsCatalog() {
  void detailDialog.value?.openTools()
}

async function toggleSkill(skillId: string, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  const current = new Set(skillsStore.preferences.disabled_skill_ids || [])
  if (checked) current.delete(skillId)
  else current.add(skillId)
  const ok = await skillsStore.updatePreferences({
    auto_match: true,
    disabled_skill_ids: Array.from(current),
  })
  if (ok) {
    const item = skillsStore.byId(skillId)
    notice.value = checked
      ? bi(`已启用技能「${item?.title || skillId}」。`, `Enabled skill "${item?.title || skillId}".`)
      : bi(`已停用技能「${item?.title || skillId}」。`, `Disabled skill "${item?.title || skillId}".`)
  }
}

onMounted(() => {
  void Promise.all([skillsStore.load(true), skillsStore.loadTools()])
})
</script>

<template>
  <div class="skills-settings">
    <SuccessToast v-model:message="notice" />
    <StatusNotice
      v-if="skillsStore.error"
      :title="bi('技能设置操作未完成', 'Skill Settings Action Failed')"
      :message="skillsStore.error"
      @dismiss="skillsStore.error = ''"
    />

    <section class="settings-group" aria-labelledby="skills-builtin-title">
      <div class="settings-group-head">
        <h3 id="skills-builtin-title">{{ bi('内置科研技能', 'Built-in Research Skills') }}</h3>
        <span class="ui-pill ui-pill-neutral">{{ bi(`已启用 ${enabledCount} / ${skillsStore.skills.length}`, `${enabledCount} / ${skillsStore.skills.length} Enabled`) }}</span>
      </div>

      <p class="small muted">
        {{ bi('对话默认由模型按需选择可用工具。此处的开关只影响能否手动选用该技能，不改变工具授权。', 'By default, the chat model selects from available tools. These switches control manual skill selection, not tool permissions.') }}
      </p>
      <p v-if="skillsStore.loading && !skillsStore.skills.length" class="settings-loading" role="status">
        {{ bi('正在读取技能目录…', 'Loading skills catalog…') }}
      </p>

      <div v-else class="skills-overview-list">
        <div v-for="skill in skillsStore.skills" :key="skill.id" class="settings-row skill-overview-row">
          <button
            type="button"
            class="skill-overview-main"
            @click="openSkillDetail(skill.id)"
          >
            <span class="skill-title-inline">
              <strong class="skill-overview-title">{{ skill.title }}</strong>
              <span class="ui-pill ui-pill-mono">v{{ skill.version }}</span>
              <span
                v-if="!skill.required_tools_available"
                class="ui-pill ui-pill-warning"
              >
                {{ bi('工具受限', 'Tools Limited') }}
              </span>
            </span>
            <span class="skill-overview-summary">{{ skill.description }}</span>
          </button>

          <div class="skill-overview-actions">
            <input
              class="settings-switch"
              type="checkbox"
              role="switch"
              :aria-label="bi(`启用技能 ${skill.title}`, `Enable skill ${skill.title}`)"
              :checked="skill.enabled !== false"
              :disabled="skillsStore.saving"
              @change="toggleSkill(skill.id, $event)"
            />
            <button
              type="button"
              class="skill-row-detail-btn"
              :aria-label="bi(`查看 ${skill.title} 详情`, `View ${skill.title} details`)"
              @click="openSkillDetail(skill.id)"
            >
              <span>{{ bi('详情', 'Details') }}</span>
              <span aria-hidden="true">›</span>
            </button>
          </div>
        </div>
      </div>
    </section>

    <section class="settings-group" aria-labelledby="skills-tools-entry-title">
      <div class="settings-group-head">
        <h3 id="skills-tools-entry-title">{{ bi('工具目录', 'Tool Catalog') }}</h3>
        <span class="ui-pill ui-pill-neutral">{{ bi(`${skillsStore.tools.length} 项可用`, `${skillsStore.tools.length} Available`) }}</span>
      </div>
      <div class="settings-row skill-overview-row">
        <button type="button" class="skill-overview-main" @click="openToolsCatalog">
          <strong class="skill-overview-title">{{ bi('查看当前获准工具目录与权限边界', 'View Approved Tools & Permission Boundaries') }}</strong>
          <span class="skill-overview-summary">
            {{ bi(`内置工具 ${builtinToolCount} 项`, `${builtinToolCount} built-in tools`) }}
            <template v-if="externalToolCount"> · {{ bi(`外部 MCP ${externalToolCount} 项`, `${externalToolCount} external MCP`) }}</template>
            <template v-else> · {{ bi('外部 MCP 未启用或暂无获准工具', 'External MCP disabled or no approved tools') }}</template>
          </span>
        </button>
        <button
          type="button"
          class="skill-row-detail-btn"
          @click="openToolsCatalog"
        >
          <span>{{ bi('查看全部', 'View All') }}</span>
          <span aria-hidden="true">›</span>
        </button>
      </div>
    </section>

    <SkillDetailDialog ref="detailDialog" />
  </div>
</template>

<style scoped>
.skills-overview-list {
  margin-top: 6px;
}

.skill-overview-row {
  gap: 14px;
  padding: 12px 0;
}

.skill-overview-main {
  flex: 1;
  min-width: 0;
  max-width: none;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 4px;
  padding: 4px 6px;
  margin: -4px -6px;
  border: 0;
  border-radius: var(--radius-control);
  background: transparent;
  box-shadow: none;
  text-align: left;
  color: inherit;
  cursor: pointer;
}

.skill-overview-main:hover {
  background: var(--hover-veil, var(--surface-subtle));
  transform: none;
  box-shadow: none;
}

.skill-title-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.skill-overview-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}

.skill-overview-summary {
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--muted);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow-wrap: anywhere;
  overflow: hidden;
}

.skill-overview-actions {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex: none;
}

.skill-row-detail-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  box-shadow: none;
  flex: none;
}

.skill-row-detail-btn:hover {
  color: var(--ink);
  border-color: var(--line-strong);
  background: var(--hover-veil, var(--surface-subtle));
  transform: none;
  box-shadow: none;
}
</style>
