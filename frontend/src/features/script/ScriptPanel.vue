<script setup lang="ts">
import { computed, provide, reactive, ref, watch } from 'vue'
import { AppstoreOutlined, ControlOutlined, ThunderboltOutlined } from '@ant-design/icons-vue'
import { GameBindingBlock } from '@auto-mas/blocks'
import {
  FieldLabelWithHint,
  PathPickerField,
  ScriptHardTimeoutField,
  ScriptRunLimitField,
  SectionCard,
  SwitchTile,
} from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { createOperationFeedback, operationFeedbackKey } from '../../shared/operationFeedback'
import { translatePanelLabel } from '../../shared/panelLabels'
import { selectPopupProps } from '../../shared/selectProps'
import type { Launchers, Value } from '../../shared/types'
import { zzzodRequests } from '../../shared/zzzodRequests'
import SlotManager from '../slot/SlotManager.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const feedback = createOperationFeedback(panel.notify)
provide(operationFeedbackKey, feedback)
const { working, error, run } = feedback
const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)
const config = panel.values
const { get } = zzzodRequests(panel)
const isSetup = computed(() => panel.target.kind === 'setup')
const fieldError = (group: string, field: string) => panel.fieldErrors.value[`${group}.${field}`]
const name = ref('')
const rootPath = computed(() => String(config.value.Info?.RootPath ?? ''))
const runCollapsed = ref(isSetup.value)
const launcherStatus = ref<'checking' | 'available' | 'missing' | 'check'>('check')

watch(
  () => config.value.Info?.Name,
  value => {
    name.value = String(value ?? '')
  },
  { immediate: true }
)

watch(
  [rootPath, isSetup],
  async ([path, setup], _, onCleanup) => {
    launcherStatus.value = 'check'
    if (!path || path === '.' || setup) return

    let stale = false
    onCleanup(() => {
      stale = true
    })
    launcherStatus.value = 'checking'
    try {
      const launchers = await get<Launchers>('launchers')
      if (!stale) {
        launcherStatus.value =
          launchers.original_available || launchers.integrated_available ? 'available' : 'missing'
      }
    } catch {
      if (!stale) launcherStatus.value = 'check'
    }
  },
  { immediate: true }
)

async function saveField(group: string, field: string, value: Value) {
  const result = await panel.saveConfig([{ group, field, value }], isSetup.value ? 'draft' : 'commit')
  if (!result.ok) throw new Error(result.message || t('saveFailed'))
}

function commitName() {
  if (name.value === String(config.value.Info?.Name ?? '')) return
  void run(() => saveField('Info', 'Name', name.value))
}

function selectRootPath() {
  void run(async () => {
    const { code, path } = await panel.pickPath({ mode: 'folder' })
    if (code) throw new Error(t('pickerUnavailable'))
    if (path && path !== rootPath.value) await saveField('Info', 'RootPath', path)
  })
}

const game = reactive({
  Enabled: false,
  LaunchBeforeTask: false,
  Arguments: '',
  WaitTime: 60,
  CloseOnFinish: true,
  AccountSwitch: '单实例切换',
})
const limits = reactive({
  HardTimeLimit: 120,
  ProxyTimesLimit: 0,
  RunTimesLimit: 3,
  RunTimeLimit: 40,
})

watch(
  [config, () => panel.configRevision.value],
  ([latest]) => {
    const gameFields = latest.Game ?? {}
    const runFields = latest.Run ?? {}
    game.Enabled = Boolean(gameFields.Enabled)
    game.LaunchBeforeTask = Boolean(gameFields.LaunchBeforeTask)
    game.Arguments = String(gameFields.Arguments ?? '')
    game.WaitTime = Number(gameFields.WaitTime ?? 60)
    game.CloseOnFinish = gameFields.CloseOnFinish !== false
    game.AccountSwitch = String(gameFields.AccountSwitch ?? '单实例切换')
    limits.HardTimeLimit = Number(runFields.HardTimeLimit ?? 120)
    limits.ProxyTimesLimit = Number(runFields.ProxyTimesLimit ?? 0)
    limits.RunTimesLimit = Number(runFields.RunTimesLimit ?? 3)
    limits.RunTimeLimit = Number(runFields.RunTimeLimit ?? 40)
  },
  { immediate: true, deep: true }
)

const accountSwitchOptions = computed(() => [
  { label: t('accountSwitchSingle'), value: '单实例切换', hint: t('accountSwitchSingleHint') },
  { label: t('accountSwitchMulti'), value: '多实例切换', hint: t('accountSwitchMultiHint') },
  { label: t('accountSwitchMas'), value: 'MAS切换', hint: t('accountSwitchMasHint'), disabled: true },
])

function commitGame(field: string, value: Value) {
  void run(() => saveField('Game', field, value))
}

function commitRun(field: string, value: Value) {
  void run(() => saveField('Run', field, value))
}

function commitArguments() {
  if (game.Arguments === String(config.value.Game?.Arguments ?? '')) return
  commitGame('Arguments', game.Arguments)
}

function commitWaitTime() {
  if (game.WaitTime === Number(config.value.Game?.WaitTime ?? 60)) return
  commitGame('WaitTime', game.WaitTime)
}

function commitAccountSwitch(value: unknown) {
  game.AccountSwitch = String(value)
  commitGame('AccountSwitch', game.AccountSwitch)
}


const replayHint = computed(() =>
  panel.groups.value.find(group => group.name === 'Run')?.hints.find(
    hint => hint.field === 'failure_replay_enabled'
  )
)
</script>

<template>
  <a-form layout="vertical" class="zzzod-panel">
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''" />

    <SectionCard :title="t('basicInfo')" :icon="AppstoreOutlined">
      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item
            :label="t('scriptName')"
            :help="fieldError('Info', 'Name')"
            :validate-status="fieldError('Info', 'Name') ? 'error' : undefined"
          >
            <a-input v-model:value="name" size="large" :disabled="disabled" @blur="commitName" />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item
            :help="fieldError('Info', 'RootPath')"
            :validate-status="fieldError('Info', 'RootPath') ? 'error' : undefined"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('installDirectory')"
                :hint="t('installDirectoryHint')"
                variant="form"
              />
            </template>
            <PathPickerField
              :model-value="rootPath"
              mode="folder"
              :placeholder="t('installDirectoryHint')"
              :pick-label="t('pickDirectory')"
              :disabled="disabled"
              @pick="selectRootPath"
            />
            <span v-if="rootPath && rootPath !== '.'" class="zzzod-control-hint" role="status">
              {{ t(`launcherProbe.${launcherStatus}`) }}
            </span>
          </a-form-item>
        </a-col>
      </a-row>
    </SectionCard>

    <GameBindingBlock :panel="panel" />

    <SectionCard :title="t('gameConfiguration')" :icon="ControlOutlined">
      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item>
            <template #label>
              <FieldLabelWithHint :text="t('accountSwitch')" :hint="t('accountSwitchHint')" variant="form" />
            </template>
            <a-select
              v-bind="selectPopupProps"
              style="width: 100%"
              :value="game.AccountSwitch"
              :options="accountSwitchOptions"
              :disabled="disabled"
              @change="commitAccountSwitch"
            >
              <template #option="{ label, hint }">
                <a-tooltip :title="hint" placement="right" :mouse-enter-delay="0.3">
                  <div>{{ label }}</div>
                </a-tooltip>
              </template>
            </a-select>
            <span class="zzzod-control-hint">
              {{ t('accountSwitch16x9ArgHint', { p0: '-screen-width 1920 -screen-height 1080' }) }}
            </span>
          </a-form-item>
        </a-col>
      </a-row>

      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item>
            <template #label>
              <FieldLabelWithHint
                :text="t('gameArguments')"
                :hint="t('gameArgumentsHint')"
                variant="form"
              />
            </template>
            <a-input
              v-model:value="game.Arguments"
              size="large"
              :placeholder="t('gameArgumentsPlaceholder')"
              :disabled="disabled || !game.Enabled"
              @blur="commitArguments"
              @press-enter="commitArguments"
            />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item>
            <template #label>
              <FieldLabelWithHint
                :text="t('startupWait')"
                :hint="t('startupWaitHint')"
                variant="form"
              />
            </template>
            <a-input-number
              v-model:value="game.WaitTime"
              :min="0"
              :max="9999"
              size="large"
              style="width: 100%"
              :disabled="disabled || !game.Enabled"
              @blur="commitWaitTime"
              @press-enter="commitWaitTime"
            />
          </a-form-item>
        </a-col>
      </a-row>

      <a-row :gutter="[24, 12]">
        <a-col :xs="24" :md="12">
          <SwitchTile
            v-model:checked="game.Enabled"
            :title="t('enableGameConfiguration')"
            :description="t('enableGameConfigurationHint')"
            :disabled="disabled"
            @change="commitGame('Enabled', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <SwitchTile
            v-model:checked="game.LaunchBeforeTask"
            :title="t('launchGameBeforeTask')"
            :description="t('launchBeforeTaskHint')"
            :disabled="disabled || !game.Enabled"
            @change="commitGame('LaunchBeforeTask', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <SwitchTile
            v-model:checked="game.CloseOnFinish"
            :title="t('closeGameOnFinish')"
            :description="t('closeGameOnFinishHint')"
            :disabled="disabled"
            @change="commitGame('CloseOnFinish', $event)"
          />
        </a-col>
      </a-row>
    </SectionCard>

    <SectionCard
      v-model:collapsed="runCollapsed"
      :title="t('runConfiguration')"
      :icon="ThunderboltOutlined"
      :collapsible="isSetup"
    >
      <ScriptHardTimeoutField
        v-model:value="limits.HardTimeLimit"
        @save="commitRun('HardTimeLimit', limits.HardTimeLimit)"
      />
      <a-row :gutter="24">
        <a-col :xs="24" :md="8">
          <ScriptRunLimitField
            v-model="limits.ProxyTimesLimit"
            kind="daily"
            :label="t('dailyLimit')"
            :hint="t('dailyLimitHint')"
            enhanced
            @save="commitRun('ProxyTimesLimit', limits.ProxyTimesLimit)"
          />
        </a-col>
        <a-col :xs="24" :md="8">
          <ScriptRunLimitField
            v-model="limits.RunTimesLimit"
            kind="retry"
            :label="t('retryLimit')"
            :hint="t('retryLimitHint')"
            enhanced
            @save="commitRun('RunTimesLimit', limits.RunTimesLimit)"
          />
        </a-col>
        <a-col :xs="24" :md="8">
          <ScriptRunLimitField
            v-model="limits.RunTimeLimit"
            kind="timeout"
            :label="t('runTimeout')"
            :hint="t('runTimeoutHint')"
            enhanced
            @save="commitRun('RunTimeLimit', limits.RunTimeLimit)"
          />
        </a-col>
      </a-row>
      <SwitchTile
        v-if="replayHint"
        :checked="config.Run?.failure_replay_enabled === true"
        :title="panel.t('script.config.Run.failure_replay_enabled.label')"
        :description="panel.t('script.config.Run.failure_replay_enabled.tip')"
        :disabled="disabled || !replayHint.editable"
        @change="commitRun('failure_replay_enabled', $event)"
      />
    </SectionCard>

    <SlotManager v-if="!isSetup" :panel="panel" />
  </a-form>
</template>

<style scoped>
.zzzod-control-hint {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: var(--ant-color-text-secondary);
}
</style>
