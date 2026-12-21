<script setup lang="ts">
import { computed } from 'vue'
import { ConfigSourceBlock } from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translatePanelLabel } from '../../shared/panelLabels'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = (key: string) => translatePanelLabel(panel, key)
const nativeMode = computed(() => panel.values.value.info?.mode === 'native')
const configModeOptions = computed(() => [
  {
    value: 'shared',
    title: t('configModeShared'),
    description: t('configModeSharedDesc'),
    icon: 'database' as const,
    disabled: true,
    disabledReason: t('scriptModeDisabled'),
  },
  {
    value: 'independent',
    title: t('configModeIndependent'),
    description: t('configModeIndependentDesc'),
    icon: 'database' as const,
  },
  {
    value: 'native',
    title: t('configModeNative'),
    description: t('configModeNativeDesc'),
    icon: 'setting' as const,
  },
])
const configModeAlert = computed(() =>
  nativeMode.value ? t('configSourceDirectAlert') : t('configSourceUserAlert')
)
</script>

<template>
  <ConfigSourceBlock
    :panel="panel"
    embedded
    :show-actions="true"
    :show-quick-config="false"
    :options="configModeOptions"
    :alert-message="configModeAlert"
    :base-binding="{ group: 'info', field: 'mode' }"
  />
</template>
