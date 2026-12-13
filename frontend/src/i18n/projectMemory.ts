import { computed } from 'vue'
import type { UiSelectOption } from '../components/UiSelect.vue'
import { bilingual as bi } from '../stores/locale'

export const memoryScopeOptions = computed<UiSelectOption<'project_only' | 'project_and_global'>[]>(() => [
  {
    value: 'project_and_global',
    label: bi('默认记忆', 'Default Memory'),
    description: bi(
      '项目内对话可参考本项目的记忆，也可使用你账户中的全局记忆。',
      'Chats in this project can use its saved memories as well as your account-wide memories.',
    ),
  },
  {
    value: 'project_only',
    label: bi('项目专属记忆', 'Project-Only Memory'),
    description: bi(
      '项目内对话只参考本项目保存的记忆，不使用账户中的全局记忆。',
      'Chats in this project use only memories saved here, not your account-wide memories.',
    ),
  },
])

export function memoryScopeLabel(scope?: string | null) {
  const [standard, exclusive] = memoryScopeOptions.value
  return (scope === 'project_only' ? exclusive : standard).label
}
