import type { PluginPanelContext } from '@auto-mas/host'

export function translatePanelLabel(
  panel: PluginPanelContext,
  key: string,
  params?: Record<string, string | number>
) {
  const full = 'panel.' + key
  const translated = panel.t(full, params)
  return translated && translated !== full ? translated : key
}

// Only adapter-owned metadata has a catalog entry. Account/preset names and
// values passed back to OneDragon must never pass through translation.
export function taskTitle(panel: PluginPanelContext, title: string) {
  const key = 'panel.taskMetadata.' + title
  const label = panel.t(key)
  return label && label !== key ? label : title
}

export function taskOptions(panel: PluginPanelContext, options: import('./types').Option[]) {
  return options.map(option => option.builtin
    ? { ...option, label: taskTitle(panel, option.label) }
    : option)
}
