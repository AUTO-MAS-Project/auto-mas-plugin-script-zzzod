<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ClearOutlined, ReloadOutlined } from '@ant-design/icons-vue'
import { AppModal, NoData, SectionCard } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translatePanelLabel } from '../../shared/panelLabels'
import { createOperationFeedback } from '../../shared/operationFeedback'
import { zzzodRequests } from '../../shared/zzzodRequests'
import { selectPopupProps } from '../../shared/selectProps'
import type { Option, RecycleEntry, ScriptContext, Slot } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const { working, error, run } = createOperationFeedback(panel.notify)
const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)
const revision = panel.configRevision
const { scriptContext, get, post } = zzzodRequests(panel)
const locked = computed(() => panel.locked.value)

const collapsed = ref(true)
const tab = ref<'slots' | 'recycle'>('slots')
const slots = ref<Slot[]>([])
const recycle = ref<RecycleEntry[]>([])
const users = ref<Option[]>([])
const slotsLoading = ref(false)
const recycleLoading = ref(false)
let slotListVersion = 0
let recycleListVersion = 0
const restoreOpen = ref(false)
const restoring = ref(false)
const restoreEntry = ref<RecycleEntry>()
const restoreMode = ref<'existing' | 'new'>('existing')
const restoreUser = ref<string>()
const restoreName = ref('')
const desktop = (window as Window & {
  electronAPI?: { openFile?: (path: string) => Promise<{ success: boolean; error?: string }> }
}).electronAPI

const orphanCount = computed(() => slots.value.filter(slot => slot.kind === 'orphan').length)
const busy = computed(() => working.value || slotsLoading.value || recycleLoading.value)
const recycleTab = computed(
  () => `${t('recycleTab')}${recycle.value.length ? ` (${recycle.value.length})` : ''}`
)
const restoreTargetHint = computed(() => {
  const entry = restoreEntry.value
  if (!entry) return ''
  return t('recycleRestoreTargetHint', { slot: pad(entry.slot), ts: formatArchiveTs(entry.ts) })
})
const restoreOverwriteHint = computed(() => {
  if (restoreMode.value !== 'existing' || !restoreUser.value) return ''
  const target = slots.value.find(slot =>
    slot.owners.some(owner => owner.scriptId === panel.target.scriptId && owner.userId === restoreUser.value)
  )
  return target ? t('recycleRestoreOverwriteHint', { slot: pad(target.idx) }) : ''
})
const restoreSubmitDisabled = computed(
  () =>
    disabled.value ||
    working.value ||
    (restoreMode.value === 'existing' ? !restoreUser.value : !restoreName.value.trim())
)

const slotKindKey: Record<Slot['kind'], string> = {
  native: 'slotKindNative',
  mas: 'slotKindLeased',
  orphan: 'slotKindOrphan',
}
const slotKindColor: Record<Slot['kind'], string> = {
  native: 'default',
  mas: 'processing',
  orphan: 'warning',
}

const slotRows = computed(() =>
  slots.value.map(slot => ({
    idx: pad(slot.idx),
    kind: slot.kind,
    kindLabel: t(slotKindKey[slot.kind]),
    kindColor: slotKindColor[slot.kind],
    conflict: slot.kind === 'native' && slot.owners.length > 0,
    owner: slot.owners.map(item => `${item.scriptName} / ${item.userName}`).join(', ') || '–',
    dir: t(slot.has_dir ? 'slotHasDir' : 'slotNoDir'),
    size: formatBytes(slot.size),
  }))
)

const recycleRows = computed(() =>
  recycle.value.map(entry => ({
    key: entry.path,
    slot: pad(entry.slot),
    kind: entry.kind,
    kindLabel: t(entry.kind === 'mas' ? 'recycleKindMas' : 'recycleKindSlot'),
    time: formatArchiveTs(entry.ts),
    files: entry.files,
    size: formatBytes(entry.size),
    restorable: entry.kind === 'slot',
    entry,
  }))
)

const slotColumns = computed(() => [
  { title: t('slotColIdx'), dataIndex: 'idx', key: 'idx', width: 84 },
  { title: t('slotColKind'), dataIndex: 'kind', key: 'kind', width: 180 },
  { title: t('slotColOwner'), dataIndex: 'owner', key: 'owner' },
  { title: t('slotColDir'), dataIndex: 'dir', key: 'dir', width: 88 },
  { title: t('slotColSize'), dataIndex: 'size', key: 'size', width: 108 },
])

const recycleColumns = computed(() => [
  { title: t('recycleColSlot'), dataIndex: 'slot', key: 'slot', width: 84 },
  { title: t('recycleColKind'), dataIndex: 'kindLabel', key: 'kindLabel', width: 120 },
  { title: t('recycleColTime'), dataIndex: 'time', key: 'time', width: 168 },
  { title: t('recycleColFiles'), dataIndex: 'files', key: 'files', width: 88 },
  { title: t('recycleColSize'), dataIndex: 'size', key: 'size', width: 108 },
  { title: t('recycleColOps'), dataIndex: 'restorable', key: 'restorable', width: 120 },
])

function pad(idx: number) {
  return String(idx).padStart(2, '0')
}

function formatBytes(size: number) {
  if (size < 1024) return `${size} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = size / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${value.toFixed(1)} ${units[unit]}`
}

function formatArchiveTs(ts: string) {
  const matched = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/.exec(ts)
  if (!matched) return ts
  const [, year, month, day, hour, minute, second] = matched
  return `${year}-${month}-${day} ${hour}:${minute}:${second}`
}

async function loadSlots() {
  const version = ++slotListVersion
  slotsLoading.value = true
  try {
    const result = await get<{ data: Slot[] }>('slots')
    if (version === slotListVersion) slots.value = result.data
  } finally {
    if (version === slotListVersion) slotsLoading.value = false
  }
}

async function loadRecycle() {
  const version = ++recycleListVersion
  recycleLoading.value = true
  try {
    const result = await get<{ data: RecycleEntry[] }>('recycle')
    if (version === recycleListVersion) recycle.value = result.data
  } finally {
    if (version === recycleListVersion) recycleLoading.value = false
  }
}

function refresh() {
  void run(async () => {
    await Promise.all([loadSlots(), loadRecycle()])
  })
}

function cleanOrphans() {
  void run(async () => {
    if (!(await panel.confirm({ message: t('slotsCleanConfirm', { count: orphanCount.value }), danger: true })).confirmed) return
    const result = await post<{ data: number[] }>('slots/clean')
    panel.notify('success', t('slotsCleanDone', { count: result.data.length }))
    await Promise.all([loadSlots(), loadRecycle()])
  })
}

function clearRecycle() {
  void run(async () => {
    const size = formatBytes(recycle.value.reduce((total, entry) => total + entry.size, 0))
    if (!(await panel.confirm({ message: t('recycleClearConfirm', { count: recycle.value.length, size }), danger: true })).confirmed)
      return
    const result = await post<{ data: number }>('recycle/clear')
    closeRestore()
    panel.notify('success', t('recycleClearDone', { count: result.data }))
    await Promise.all([loadSlots(), loadRecycle()])
  })
}

function openRestore(entry: RecycleEntry) {
  void run(async () => {
    users.value = (await scriptContext<ScriptContext>()).users
    restoreMode.value = users.value.length ? 'existing' : 'new'
    restoreUser.value = undefined
    restoreName.value = t('recycleRestoreNewUserNameDefault')
    restoreEntry.value = entry
    restoreOpen.value = true
  })
}

async function openRecycleFolder(entry: RecycleEntry) {
  if (!desktop?.openFile) return
  try {
    const result = await desktop.openFile(entry.path)
    if (!result.success) panel.notify('error', result.error || t('recycleOpenFailed'))
  } catch {
    panel.notify('error', t('recycleOpenFailed'))
  }
}

function closeRestore() {
  restoreOpen.value = false
  restoreEntry.value = undefined
}

function submitRestore() {
  const entry = restoreEntry.value
  if (!entry || restoreSubmitDisabled.value) return
  void run(async () => {
    restoring.value = true
    try {
      await post('recycle/restore', {
        slot: entry.slot,
        ts: entry.ts,
        ...(restoreMode.value === 'existing'
          ? { targetUser: restoreUser.value }
          : { newUserName: restoreName.value.trim() }),
      })
    } finally {
      restoring.value = false
    }
    closeRestore()
    panel.notify('success', t('recycleRestoreDone'))
    await Promise.all([loadSlots(), loadRecycle()])
  })
}

let loadedRevision: number | undefined
watch([collapsed, revision, working], ([isCollapsed, currentRevision, inFlight]) => {
  if (isCollapsed) {
    loadedRevision = undefined
  } else if (!inFlight && loadedRevision !== currentRevision) {
    loadedRevision = currentRevision
    refresh()
  }
})
</script>

<template>
  <SectionCard v-model:collapsed="collapsed" variant="plain" collapsible :title="t('slotsManage')">
    <a-typography-paragraph type="secondary">{{ t('slotsManageHint') }}</a-typography-paragraph>
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''" />
    <a-alert v-if="locked" type="info" show-icon :message="t('configLocked')" />
    <div class="slot-manage-actions">
      <a-space :size="8">
        <a-button size="small" :loading="slotsLoading" :disabled="busy" @click="refresh">
          <template #icon><ReloadOutlined /></template>
          {{ t('slotsRefresh') }}
        </a-button>
        <a-button
          size="small"
          danger
          :loading="slotsLoading"
          :disabled="disabled || busy || !orphanCount"
          @click="cleanOrphans"
        >
          <template #icon><ClearOutlined /></template>
          {{ t('slotsClean') }}
        </a-button>
      </a-space>
    </div>

    <a-tabs v-model:activeKey="tab" size="small">
      <a-tab-pane key="slots" :tab="t('slotTabSlots')">
        <a-table
          size="small"
          row-key="idx"
          :columns="slotColumns"
          :data-source="slotRows"
          :loading="slotsLoading"
          :pagination="false"
        >
          <template #emptyText>
            <NoData :description="t('slotEmpty')" />
          </template>
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'kind'">
              <a-tag :color="record.kindColor">{{ record.kindLabel }}</a-tag>
              <a-tooltip v-if="record.conflict" :title="t('slotNativeConflictHint')">
                <a-tag color="warning" class="slot-conflict-tag">
                  {{ t('slotNativeConflict') }}
                </a-tag>
              </a-tooltip>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="recycle" :tab="recycleTab">
        <div class="slot-manage-hint-row">
          <a-typography-text type="secondary" class="slot-manage-hint">
            {{ t('recycleHint') }}
          </a-typography-text>
          <a-button
            size="small"
            danger
            :loading="recycleLoading"
            :disabled="disabled || busy || !recycle.length"
            @click="clearRecycle"
          >
            <template #icon><ClearOutlined /></template>
            {{ t('recycleClear') }}
          </a-button>
        </div>
        <a-table
          size="small"
          row-key="key"
          :columns="recycleColumns"
          :data-source="recycleRows"
          :loading="recycleLoading"
          :pagination="false"
        >
          <template #emptyText>
            <NoData :description="t('recycleEmpty')" />
          </template>
          <template #bodyCell="{ column, record }">
            <a-space v-if="column.key === 'restorable'" :size="4">
              <a-button
                v-if="desktop?.openFile"
                type="link"
                size="small"
                @click="openRecycleFolder(record.entry)"
              >
                {{ t('recycleOpen') }}
              </a-button>
              <a-button
                v-if="record.restorable"
                type="link"
                size="small"
                :disabled="disabled || busy"
                @click="openRestore(record.entry)"
              >
                {{ t('recycleRestore') }}
              </a-button>
            </a-space>
          </template>
        </a-table>
      </a-tab-pane>
    </a-tabs>

    <AppModal
      v-model:open="restoreOpen"
      size="sm"
      :title="t('recycleRestore')"
      :ok-text="t('recycleRestore')"
      :cancel-text="t('cancel')"
      :ok-disabled="restoreSubmitDisabled"
      :submitting="restoring"
      @ok="submitRestore"
    >
      <a-typography-paragraph type="secondary">{{ restoreTargetHint }}</a-typography-paragraph>
      <a-radio-group v-model:value="restoreMode" class="restore-mode">
        <a-radio value="existing" :disabled="!users.length">
          {{ t('recycleRestoreToUser') }}
        </a-radio>
        <a-radio value="new">{{ t('recycleRestoreToNewUser') }}</a-radio>
      </a-radio-group>
      <a-select
        v-bind="selectPopupProps"
        v-if="restoreMode === 'existing'"
        v-model:value="restoreUser"
        class="restore-mode-target"
        show-search
        option-filter-prop="label"
        :options="users"
        :placeholder="t('recycleRestoreUserPlaceholder')"
        :disabled="disabled"
      />
      <a-input
        v-else
        v-model:value="restoreName"
        class="restore-mode-target"
        :maxlength="32"
        :placeholder="t('recycleRestoreNewUserName')"
        :disabled="disabled"
      />
      <a-typography-text v-if="restoreOverwriteHint" type="warning" class="restore-target-hint">
        {{ restoreOverwriteHint }}
      </a-typography-text>
    </AppModal>
  </SectionCard>
</template>

<style scoped>
.restore-target-hint {
  display: block;
  margin-top: 8px;
  font-size: 12px;
}
</style>
