<script setup lang="ts">
import { selectPopupProps } from '../../shared/selectProps'
import { computed, inject } from 'vue'
import { QuestionCircleOutlined } from '@ant-design/icons-vue'
import { NoData, PathPickerField } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translatePanelLabel } from '../../shared/panelLabels'
import { operationFeedbackKey } from '../../shared/operationFeedback'
import { pickGameExecutable } from '../../shared/gameExecutable'
import type { NativeAccountField } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext
  fields: NativeAccountField[]
  values: Record<string, string>
  loading: boolean
  saving: boolean
  selected: number | null
  disabled?: boolean
}>()
const emit = defineEmits<{
  'update:value': [key: string, value: string]
  save: []
}>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const feedback = inject(operationFeedbackKey)
if (!feedback) throw new Error('Missing ZZZ-OD operation feedback')
const { run } = feedback

// The native editor and the managed-account editor describe the same game
// fields. Reuse their catalogs; preserve unknown future native fields and values.
function nativeLabel(field: NativeAccountField) {
  const key: Record<string, string> = {
    account: 'panel.account', password: 'panel.password', bilibili_account_name: 'panel.bilibiliAccount',
    game_region: 'panel.gameRegion', game_language: 'panel.gameLanguage', game_path: 'panel.gameExecutablePath',
  }
  return key[field.key] ? panel.t(key[field.key]) : field.title
}

function nativeOptions(field: NativeAccountField) {
  const group = field.key === 'game_language' ? 'language' : field.key === 'game_region' ? 'region' : null
  return group ? field.options.map(option => {
    const key = 'panel.' + group + '.' + option.value
    const label = panel.t(key)
    return label && label !== key ? { ...option, label } : option
  }) : field.options
}

const isRequired = (key: string) => {
  if (props.values.game_region === 'cn_b') return key === 'bilibili_account_name'
  return key === 'account' || key === 'password'
}

const canSave = computed(() => props.selected !== null && !props.loading && !props.disabled)

function chooseGamePath() {
  void run(async () => {
    const path = await pickGameExecutable(panel)
    if (path) emit('update:value', 'game_path', path)
  })
}

function update(key: string, value: unknown) {
  emit('update:value', key, value == null ? '' : String(value))
}
</script>

<template>
  <a-spin :spinning="loading">
    <template v-if="selected !== null">
      <a-row :gutter="24">
        <a-col v-for="field in fields" :key="field.key" :xs="24" :md="12">
          <a-form-item>
            <template #label>
              <span class="zzzod-form-label">
                <span v-if="isRequired(field.key)" class="zzzod-required-mark" aria-hidden="true">
                  *
                </span>
                {{ nativeLabel(field) }}
                <a-tooltip v-if="isRequired(field.key)" :title="t('accountRequiredTip')">
                  <QuestionCircleOutlined class="zzzod-help-icon" />
                </a-tooltip>
              </span>
            </template>

            <PathPickerField
              v-if="field.key === 'game_path'"
              :model-value="values[field.key] ?? ''"
              mode="file"
              :placeholder="t('gamePathPlaceholder')"
              :pick-label="t('browse')"
              :disabled="disabled"
              @pick="chooseGamePath"
            />

            <a-input-password
              v-else-if="field.key === 'password'"
              :value="values[field.key] ?? ''"
              size="large"
              :placeholder="t('passwordPlaceholder')"
              :disabled="disabled"
              @update:value="(value: unknown) => update(field.key, value)"
            />

            <a-select
              v-bind="selectPopupProps"
              v-else-if="field.options.length"
              :value="values[field.key] ?? undefined"
              :options="nativeOptions(field)"
              size="large"
              style="width: 100%"
              :disabled="disabled"
              @change="(value: unknown) => update(field.key, value)"
            />

            <a-input
              v-else
              :value="values[field.key] ?? ''"
              size="large"
              :disabled="disabled"
              @update:value="(value: unknown) => update(field.key, value)"
            />
          </a-form-item>
        </a-col>
      </a-row>

      <div class="zzzod-native-save-row">
        <a-button type="primary" size="large" :loading="saving" :disabled="!canSave" @click="emit('save')">
          {{ t('saveSettings') }}
        </a-button>
      </div>
    </template>

    <NoData v-else :description="t('directPickInstanceFirst')" />
  </a-spin>
</template>
