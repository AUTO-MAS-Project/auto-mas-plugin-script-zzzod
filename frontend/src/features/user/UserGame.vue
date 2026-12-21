<script setup lang="ts">
import { inject, computed, ref, watch } from 'vue'
import { FieldLabelWithHint } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translatePanelLabel } from '../../shared/panelLabels'
import type { Value } from '../../shared/types'
import { operationFeedbackKey } from '../../shared/operationFeedback'
import FieldInput from './FieldInput.vue'

const props = defineProps<{ panel: PluginPanelContext; disabled?: boolean }>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const feedback = inject(operationFeedbackKey)
if (!feedback) throw new Error('Missing ZZZ-OD operation feedback')
const { run } = feedback
const config = panel.values
const fieldError = (group: string, field: string) => panel.fieldErrors.value[group + '.' + field]

const regions = computed(() =>
  ['cn', 'cn_b', 'us', 'eu', 'asia', 'twhkmo'].map(value => ({
    value,
    label: t('region.' + value),
  }))
)
const languages = computed(() =>
  ['cn', 'en'].map(value => ({ value, label: t('language.' + value) }))
)
const isBilibili = computed(() => String(config.value.game_options?.game_region ?? '') === 'cn_b')

const accountDraft = ref(String(config.value.info?.id ?? ''))
const passwordDraft = ref(String(config.value.info?.password ?? ''))

watch(
  () => [config.value.info?.id ?? '', config.value.info?.password ?? ''],
  ([nextAccount, nextPassword]) => {
    accountDraft.value = String(nextAccount)
    passwordDraft.value = String(nextPassword)
  }
)

function persist(field: string, value: Value) {
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'game_options', field: field, value: value }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}

function commitAccount() {
  if (accountDraft.value === String(config.value.info?.id ?? '')) return
  const value = accountDraft.value
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'info', field: 'id', value: value }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}

function commitPassword() {
  if (passwordDraft.value === String(config.value.info?.password ?? '')) return
  const value = passwordDraft.value
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'info', field: 'password', value: value }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}
</script>

<template>
  <a-row :gutter="24">
    <a-col :xs="24" :md="12">
      <FieldInput :panel="panel"
        :label="t('gameRegion')"
        :value="config.game_options?.game_region ?? ''"
        :error="fieldError('game_options', 'game_region')"
        :options="regions"
        :disabled="props.disabled"
        @change="persist('game_region', $event)"
      />
    </a-col>
    <a-col :xs="24" :md="12">
      <FieldInput :panel="panel"
        :label="t('gameLanguage')"
        :value="config.game_options?.game_language ?? ''"
        :error="fieldError('game_options', 'game_language')"
        :options="languages"
        :disabled="props.disabled"
        @change="persist('game_language', $event)"
      />
    </a-col>
  </a-row>

  <a-row :gutter="24">
    <a-col :xs="24" :md="12">
      <a-form-item
        :validate-status="fieldError('info', 'id') ? 'error' : undefined"
        :help="fieldError('info', 'id')"
      >
        <template #label>
          <FieldLabelWithHint :text="t('account')" :hint="t('accountHint')" variant="form" />
        </template>
        <a-input
          v-model:value="accountDraft"
          size="large"
          autocomplete="off"
          :placeholder="t('accountPlaceholder')"
          :disabled="props.disabled"
          @blur="commitAccount"
          @press-enter="commitAccount"
        />
      </a-form-item>
    </a-col>
    <a-col :xs="24" :md="12">
      <a-form-item
        :validate-status="fieldError('info', 'password') ? 'error' : undefined"
        :help="fieldError('info', 'password')"
      >
        <template #label>
          <FieldLabelWithHint :text="t('password')" :hint="t('passwordHint')" variant="form" />
        </template>
        <a-input-password
          v-model:value="passwordDraft"
          size="large"
          autocomplete="off"
          :placeholder="t('passwordPlaceholder')"
          :disabled="props.disabled"
          @blur="commitPassword"
          @press-enter="commitPassword"
        />
      </a-form-item>
    </a-col>
  </a-row>

  <a-row v-if="isBilibili" :gutter="24">
    <a-col :xs="24" :md="12">
      <FieldInput :panel="panel"
        :label="t('bilibiliAccount')"
        :value="config.game_options?.bilibili_account_name ?? ''"
        :error="fieldError('game_options', 'bilibili_account_name')"
        :disabled="props.disabled"
        @change="persist('bilibili_account_name', $event)"
      />
    </a-col>
  </a-row>
</template>
