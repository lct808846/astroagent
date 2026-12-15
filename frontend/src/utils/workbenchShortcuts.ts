export const shortcutDefaults = {
  sendKey: ['Enter'],
  focusKey: ['/'],
  settingsKey: ['Ctrl+,'],
  projectKey: ['Ctrl+Alt+N'],
  stopKey: ['Escape'],
  searchKey: ['Ctrl+K'],
  sidebarKey: ['Ctrl+B'],
  newChatKey: ['Alt+N'],
  resultsKey: ['Alt+R'],
  uploadKey: ['Alt+U'],
  sourcesKey: ['Alt+P'],
  topKey: ['Alt+K'],
  bottomKey: ['Alt+J'],
} as const
export type Shortcut = keyof typeof shortcutDefaults
export const shortcutKeys = Object.keys(shortcutDefaults) as Shortcut[]
export function isShortcut(key: string): key is Shortcut {
  return Object.hasOwn(shortcutDefaults, key)
}

export function keyCombination(event: KeyboardEvent) {
  const key = event.key === ' ' ? 'Space' : event.key.length === 1 ? event.key.toUpperCase() : event.key
  if (['Control', 'Meta', 'Shift', 'Alt', 'AltGraph', 'Dead', 'Unidentified'].includes(key)) return ''
  return [event.ctrlKey && 'Ctrl', event.altKey && 'Alt', event.shiftKey && 'Shift', event.metaKey && 'Meta', key]
    .filter(Boolean).join('+')
}

export function validShortcut(action: Shortcut, value: string) {
  if (value === 'Escape') return action === 'stopKey'
  if (value === 'off') return action !== 'sendKey'
  if (value === 'Enter') return action === 'sendKey'
  if (/^(Ctrl|Meta)\+(T|W|N|R|L|P|S|Shift\+[TNW])$/.test(value) || ['F5','F11','F12','Alt+F4','Alt+ArrowLeft','Alt+ArrowRight'].includes(value)) return false
  if (value === 'Shift+Enter' || /^(Ctrl|Meta)\+[ACVXYZ]$/.test(value)) return false
  if (!/^(Ctrl\+)?(Alt\+)?(Shift\+)?(Meta\+)?([!-~]|F(?:[1-9]|1\d|2[0-4])|Arrow(?:Up|Down|Left|Right)|Home|End|PageUp|PageDown|Enter|Space|Insert)$/.test(value)) return false
  const modified = /^(Ctrl|Alt|Meta|Shift\+Meta)\+/.test(value)
  if (action === 'sendKey') return modified
  return modified || value.length === 1 || /^F\d+$/.test(value)
}
