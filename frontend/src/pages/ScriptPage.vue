<script setup lang="ts">
import { DeclarativeGroup, GameBindingBlock } from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import SlotManager from '../features/slot/SlotManager.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
</script>

<template>
  <a-flex vertical :gap="32">
    <DeclarativeGroup :panel="panel" :groups="['info']" />
    <GameBindingBlock :panel="panel" />
    <DeclarativeGroup :panel="panel" :groups="['run']" />
    <SlotManager v-if="panel.target.kind !== 'setup'" :panel="panel" />
  </a-flex>
</template>
