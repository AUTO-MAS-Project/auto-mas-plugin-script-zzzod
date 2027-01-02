<script setup lang="ts">
import { inject, computed, ref } from 'vue'
import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons-vue'
import { AppModal, FieldLabelWithHint } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translatePanelLabel } from '../../shared/panelLabels'
import { operationFeedbackKey } from '../../shared/operationFeedback'
import { zzzodRequests } from '../../shared/zzzodRequests'
import type { Instance } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext
  instances: Instance[]
  updateInstances: (instances: Instance[], added?: number) => Promise<void>
  selected?: number
  deleted?: (idx: number) => void
  disabled?: boolean
}>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const feedback = inject(operationFeedbackKey)
if (!feedback) throw new Error('Missing ZZZ-OD operation feedback')
const { working, run } = feedback
const panelDisabled = computed(() => panel.locked.value || panel.busy.value || working.value)
const { post } = zzzodRequests(panel)
const isDisabled = computed(() => Boolean(props.disabled || panelDisabled.value))
const addOpen = ref(false)
const renameOpen = ref(false)
const renameTarget = ref<Instance>()
const name = ref('')

function applyInstances(items: Instance[], added?: number) {
  return props.updateInstances(items, added)
}

function openAdd() {
  name.value = ''
  addOpen.value = true
}

function openRename(instance: Instance) {
  renameTarget.value = instance
  name.value = instance.name
  renameOpen.value = true
}

function add() {
  const trimmed = name.value.trim()
  if (!trimmed) return
  void run(async () => {
    const result = await post<{ data: Instance[] }>('instances/add', { name: trimmed })
    const added = result.data.find(
      instance => !props.instances.some(previous => previous.idx === instance.idx)
    )
    name.value = ''
    addOpen.value = false
    await applyInstances(result.data, added?.idx)
  })
}

function rename() {
  const target = renameTarget.value
  const trimmed = name.value.trim()
  if (!target || !trimmed) return
  void run(async () => {
    const result = await post<{ data: Instance[] }>('instances/rename', {
      instanceIdx: target.idx,
      name: trimmed,
    })
    renameOpen.value = false
    renameTarget.value = undefined
    await applyInstances(result.data)
  })
}

function remove(instance: Instance) {
  void run(async () => {
    const label = `${String(instance.idx).padStart(2, '0')} - ${instance.name}`
    if (!(await panel.confirm({ message: t('deleteInstanceConfirm', { inst: label }), danger: true })).confirmed) return
    const result = await post<{ data: Instance[] }>('instances/delete', {
      instanceIdx: instance.idx,
    })
    props.deleted?.(instance.idx)
    await applyInstances(result.data)
  })
}

function setActive(instance: Instance) {
  void run(async () => {
    const result = await post<{ data: Instance[] }>('instances/set-active', {
      instanceIdx: instance.idx,
    })
    await applyInstances(result.data)
  })
}

function toggleActiveInOd(instance: Instance, value: boolean) {
  void run(async () => {
    const result = await post<{ data: Instance[] }>('instances/active-in-od', {
      instanceIdx: instance.idx,
      activeInOd: value,
    })
    await applyInstances(result.data)
  })
}

function toggleForceLogin(instance: Instance, value: boolean) {
  void run(async () => {
    const result = await post<{ data: Instance[] }>('instances/force-login', {
      instanceIdx: instance.idx,
      forceLogin: value,
    })
    await applyInstances(result.data)
  })
}
</script>

<template>
  <div class="zzzod-instance-manage">
    <div class="zzzod-actions">
      <a-typography-text type="secondary">{{ t('instancesManageHint') }}</a-typography-text>
      <a-button type="primary" size="small" :loading="working" :disabled="isDisabled" @click="openAdd">
        <template #icon><PlusOutlined /></template>
        {{ t('addInstance') }}
      </a-button>
    </div>

    <div v-if="instances.length" class="zzzod-scroll-list">
      <div
        v-for="instance in instances"
        :key="instance.idx"
        class="zzzod-instance-row"
        :class="{ 'is-selected': instance.idx === selected }"
      >
        <div class="zzzod-instance-info">
          <span class="zzzod-instance-name" :title="`${String(instance.idx).padStart(2, '0')} - ${instance.name}`">
            {{ String(instance.idx).padStart(2, '0') }} - {{ instance.name }}
          </span>
          <a-tooltip v-if="instance.active" :title="t('instanceActiveTagHint')">
            <a-tag color="processing">{{ t('instanceActiveTag') }}</a-tag>
          </a-tooltip>
          <a-tooltip v-else :title="t('setInstanceActive')">
            <a-tag class="zzzod-instance-tag-set" @click="setActive(instance)">
              {{ t('instanceSetActiveTag') }}
            </a-tag>
          </a-tooltip>
        </div>
        <div class="zzzod-instance-ops">
          <span class="zzzod-instance-switch-label">{{ t('instanceRunAllSwitch') }}</span>
          <a-tooltip :title="t('instanceActiveInOd')">
            <a-switch
              size="small"
              :checked="instance.active_in_od"
              :disabled="isDisabled"
              @change="(checked: unknown) => toggleActiveInOd(instance, Boolean(checked))"
            />
          </a-tooltip>
          <span class="zzzod-instance-switch-label">{{ t('instanceForceLoginSwitch') }}</span>
          <a-tooltip :title="t('instanceForceLoginHint')">
            <a-switch
              size="small"
              :checked="instance.force_login_before_run"
              :disabled="isDisabled"
              @change="(checked: unknown) => toggleForceLogin(instance, Boolean(checked))"
            />
          </a-tooltip>
          <a-divider type="vertical" />
          <a-tooltip :title="t('renameInstance')">
            <a-button size="small" type="text" :aria-label="t('renameInstance')" @click="openRename(instance)">
              <template #icon><EditOutlined /></template>
            </a-button>
          </a-tooltip>
          <a-tooltip :title="t('deleteInstance')">
            <a-button
              size="small"
              type="text"
              danger
              :aria-label="t('deleteInstance')"
              @click="remove(instance)"
            >
              <template #icon><DeleteOutlined /></template>
            </a-button>
          </a-tooltip>
        </div>
      </div>
    </div>
    <a-alert v-else type="info" show-icon :message="t('instanceEmpty')" />
  </div>

  <AppModal
    v-model:open="addOpen"
    size="sm"
    :title="t('addInstance')"
    :ok-text="t('addInstance')"
    :cancel-text="t('cancel')"
    :submitting="working"
    @ok="add"
  >
    <a-form layout="vertical">
      <a-form-item>
        <template #label>
          <FieldLabelWithHint :text="t('instanceName')" :hint="t('instanceNameHint')" variant="form" />
        </template>
        <a-input
          v-model:value="name"
          size="large"
          :placeholder="t('instanceNamePlaceholder')"
          :disabled="working"
          @press-enter="add"
        />
      </a-form-item>
    </a-form>
  </AppModal>

  <AppModal
    v-model:open="renameOpen"
    size="sm"
    :title="t('renameInstance')"
    :ok-text="t('renameInstance')"
    :cancel-text="t('cancel')"
    :submitting="working"
    @ok="rename"
  >
    <a-form layout="vertical">
      <a-form-item>
        <template #label>
          <FieldLabelWithHint :text="t('instanceName')" :hint="t('instanceNameHint')" variant="form" />
        </template>
        <a-input
          v-model:value="name"
          size="large"
          :placeholder="t('instanceNamePlaceholder')"
          :disabled="working"
          @press-enter="rename"
        />
      </a-form-item>
    </a-form>
  </AppModal>
</template>
