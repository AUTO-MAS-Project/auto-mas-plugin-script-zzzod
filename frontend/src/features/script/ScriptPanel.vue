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
const rootPath = computed(() => String(config.value.info?.root_path ?? ''))
const runCollapsed = ref(isSetup.value)
const launcherStatus = ref<'checking' | 'available' | 'missing' | 'check'>('check')

watch(
  () => config.value.info?.name,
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
  if (name.value === String(config.value.info?.name ?? '')) return
  void run(() => saveField('info', 'name', name.value))
}

function selectRootPath() {
  void run(async () => {
    const { code, path } = await panel.pickPath({ mode: 'folder' })
    if (code) throw new Error(t('pickerUnavailable'))
    if (path && path !== rootPath.value) await saveField('info', 'root_path', path)
  })
}

const game = reactive({
  enabled: false,
  launch_before_task: false,
  arguments: '',
  wait_time: 60,
  close_on_finish: true,
  account_switch: '单实例切换',
})
const limits = reactive({
  hard_time_limit: 120,
  proxy_times_limit: 0,
  run_times_limit: 3,
  run_time_limit: 40,
})

watch(
  [config, () => panel.configRevision.value],
  ([latest]) => {
    const gameFields = latest.game_options ?? {}
    const runFields = latest.run ?? {}
    game.enabled = Boolean(gameFields.enabled)
    game.launch_before_task = Boolean(gameFields.launch_before_task)
    game.arguments = String(gameFields.arguments ?? '')
    game.wait_time = Number(gameFields.wait_time ?? 60)
    game.close_on_finish = gameFields.close_on_finish !== false
    game.account_switch = String(gameFields.account_switch ?? '单实例切换')
    limits.hard_time_limit = Number(runFields.hard_time_limit ?? 120)
    limits.proxy_times_limit = Number(runFields.proxy_times_limit ?? 0)
    limits.run_times_limit = Number(runFields.run_times_limit ?? 3)
    limits.run_time_limit = Number(runFields.run_time_limit ?? 40)
  },
  { immediate: true, deep: true }
)

const accountSwitchOptions = computed(() => [
  { label: t('accountSwitchSingle'), value: '单实例切换', hint: t('accountSwitchSingleHint') },
  { label: t('accountSwitchMulti'), value: '多实例切换', hint: t('accountSwitchMultiHint') },
  { label: t('accountSwitchMas'), value: 'MAS切换', hint: t('accountSwitchMasHint'), disabled: true },
])

function commitGame(field: string, value: Value) {
  void run(() => saveField('game_options', field, value))
}

function commitRun(field: string, value: Value) {
  void run(() => saveField('run', field, value))
}

function commitArguments() {
  if (game.arguments === String(config.value.game_options?.arguments ?? '')) return
  commitGame('arguments', game.arguments)
}

function commitWaitTime() {
  if (game.wait_time === Number(config.value.game_options?.wait_time ?? 60)) return
  commitGame('wait_time', game.wait_time)
}

function commitAccountSwitch(value: unknown) {
  game.account_switch = String(value)
  commitGame('account_switch', game.account_switch)
}


const replayHint = computed(() =>
  panel.groups.value.find(group => group.name === 'run')?.hints.find(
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
            :help="fieldError('info', 'name')"
            :validate-status="fieldError('info', 'name') ? 'error' : undefined"
          >
            <a-input v-model:value="name" size="large" :disabled="disabled" @blur="commitName" />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item
            :help="fieldError('info', 'root_path')"
            :validate-status="fieldError('info', 'root_path') ? 'error' : undefined"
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
              :value="game.account_switch"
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
              v-model:value="game.arguments"
              size="large"
              :placeholder="t('gameArgumentsPlaceholder')"
              :disabled="disabled || !game.enabled || !game.launch_before_task"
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
              v-model:value="game.wait_time"
              :min="0"
              :max="9999"
              size="large"
              style="width: 100%"
              :disabled="disabled || !game.enabled"
              @blur="commitWaitTime"
              @press-enter="commitWaitTime"
            />
          </a-form-item>
        </a-col>
      </a-row>

      <a-row :gutter="[24, 12]">
        <a-col :xs="24" :md="12">
          <SwitchTile
            v-model:checked="game.enabled"
            :title="t('enableGameConfiguration')"
            :description="t('enableGameConfigurationHint')"
            :disabled="disabled"
            @change="commitGame('enabled', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <SwitchTile
            v-model:checked="game.launch_before_task"
            :title="t('launchGameBeforeTask')"
            :description="t('launchBeforeTaskHint')"
            :disabled="disabled || !game.enabled"
            @change="commitGame('launch_before_task', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <SwitchTile
            v-model:checked="game.close_on_finish"
            :title="t('closeGameOnFinish')"
            :description="t('closeGameOnFinishHint')"
            :disabled="disabled"
            @change="commitGame('close_on_finish', $event)"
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
        v-model:value="limits.hard_time_limit"
        @save="commitRun('hard_time_limit', limits.hard_time_limit)"
      />
      <a-row :gutter="24">
        <a-col :xs="24" :md="8">
          <ScriptRunLimitField
            v-model="limits.proxy_times_limit"
            kind="daily"
            :label="t('dailyLimit')"
            :hint="t('dailyLimitHint')"
            enhanced
            @save="commitRun('proxy_times_limit', limits.proxy_times_limit)"
          />
        </a-col>
        <a-col :xs="24" :md="8">
          <ScriptRunLimitField
            v-model="limits.run_times_limit"
            kind="retry"
            :label="t('retryLimit')"
            :hint="t('retryLimitHint')"
            enhanced
            @save="commitRun('run_times_limit', limits.run_times_limit)"
          />
        </a-col>
        <a-col :xs="24" :md="8">
          <ScriptRunLimitField
            v-model="limits.run_time_limit"
            kind="timeout"
            :label="t('runTimeout')"
            :hint="t('runTimeoutHint')"
            enhanced
            @save="commitRun('run_time_limit', limits.run_time_limit)"
          />
        </a-col>
      </a-row>
      <SwitchTile
        v-if="replayHint"
        :checked="config.run?.failure_replay_enabled === true"
        :title="panel.t('script.config.run.failure_replay_enabled.label')"
        :description="panel.t('script.config.run.failure_replay_enabled.tip')"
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
