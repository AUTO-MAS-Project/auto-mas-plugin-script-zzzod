<script setup lang="ts">
import { inject, computed, ref, watch } from 'vue'
import { SettingOutlined } from '@ant-design/icons-vue'
import { AppModal } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { taskOptions, taskTitle, translatePanelLabel } from '../../shared/panelLabels'
import { operationFeedbackKey } from '../../shared/operationFeedback'
import { zzzodRequests } from '../../shared/zzzodRequests'
import type { Value } from '../../shared/types'
import { selectPopupProps } from '../../shared/selectProps'
import PlanList from './PlanList.vue'
import type { Category, Plan, Task, TaskConfigField } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext; task: Task; instanceIdx?: number; disabled: boolean }>()
const open = defineModel<boolean>('open', { required: true })
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const feedback = inject(operationFeedbackKey)
if (!feedback) throw new Error('Missing ZZZ-OD operation feedback')
const { report, run } = feedback
const { get, post } = zzzodRequests(panel)

const target = () => ({ appId: props.task.app_id, instanceIdx: props.instanceIdx })

const fields = ref<TaskConfigField[]>()
const categories = ref<Category[]>([])
const loading = ref(false)
const submitting = ref(false)
const selectDropdownOpen = ref(false)

const planField = computed(() => fields.value?.find(field => field.type === 'plan_list'))
const otherFields = computed(() => fields.value?.filter(field => field.type !== 'plan_list') ?? [])
const planDraft = computed<Plan[]>({
  get: () => {
    const value = planField.value?.value
    return Array.isArray(value) ? value : []
  },
  set: value => {
    if (planField.value) planField.value.value = value
  },
})
const popoverOpen = computed(() => open.value && !!fields.value && !planField.value)

watch(open, async (active, _, onCleanup) => {
  if (!active) {
    fields.value = undefined
    loading.value = false
    selectDropdownOpen.value = false
    return
  }

  let current = true
  onCleanup(() => { current = false })
  loading.value = true
  try {
    const selected = target()
    const { fields: loaded } = await get<{ fields: TaskConfigField[] }>('app-config', selected)
    if (!current) return
    if (loaded.some(field => field.type === 'plan_list')) {
      const options = await get<{ trainCategories: Category[] }>('options', {
        appId: props.task.app_id,
      })
      if (!current) return
      categories.value = options.trainCategories
    }
    fields.value = loaded
  } catch (cause) {
    if (!current) return
    report(cause)
    open.value = false
  } finally {
    if (current) loading.value = false
  }
})

function setFieldValue(field: TaskConfigField, value: Value) {
  if (submitting.value || field.value === value) return
  if (field.type === 'number' && (typeof value !== 'number' || !Number.isFinite(value))) return
  field.value = value
}

function changePopover(active: boolean) {
  if (planField.value || submitting.value || (!active && selectDropdownOpen.value) || (active && (props.disabled || loading.value))) return
  open.value = active
}

async function submit() {
  const draft = fields.value
  if (!draft || props.disabled || submitting.value) return
  submitting.value = true
  try {
    await run(async () => {
      const values = Object.fromEntries(draft.map(field => [
        field.field,
        field.type === 'plan_list' ? planDraft.value.map(({ __key, ...plan }) => plan) : field.value,
      ]))
      await post('app-config/save', { ...target(), values })
      open.value = false
      panel.notify('success', t('taskConfigSaved'))
    })
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <a-popover :open="popoverOpen" trigger="click" placement="top" @open-change="changePopover">
    <template #content>
      <div class="zzzod-task-fields">
        <div v-for="field in otherFields" :key="field.field" class="zzzod-task-field">
          <span>{{ taskTitle(panel, field.title) }}</span>
          <a-switch
            v-if="field.type === 'bool'"
            size="small"
            :checked="field.value === true"
            :aria-label="taskTitle(panel, field.title)"
            :disabled="disabled || submitting"
            @change="(value: unknown) => setFieldValue(field, Boolean(value))"
          />
          <a-input-number
            v-else-if="field.type === 'number'"
            size="small"
            class="zzzod-task-number"
            :value="field.value as number"
            :aria-label="taskTitle(panel, field.title)"
            :disabled="disabled || submitting"
            @change="(value: number | null) => setFieldValue(field, value)"
          />
          <a-select
            v-bind="selectPopupProps"
            v-else
            size="small"
            class="zzzod-task-select"
            :value="field.value == null ? undefined : String(field.value)"
            :options="taskOptions(panel, field.options)"
            :aria-label="taskTitle(panel, field.title)"
            :disabled="disabled || submitting"
            @dropdown-visible-change="(visible: boolean) => { selectDropdownOpen = visible }"
            @change="(value: unknown) => setFieldValue(field, String(value))"
          />
        </div>
        <div class="zzzod-task-actions">
          <a-button size="small" :disabled="submitting" @click="changePopover(false)">
            {{ t('cancel') }}
          </a-button>
          <a-button
            size="small"
            type="primary"
            :disabled="disabled && !submitting"
            :loading="submitting"
            @click="submit"
          >
            {{ t('save') }}
          </a-button>
        </div>
      </div>
    </template>
    <a-button
      size="small"
      type="text"
      class="zzzod-cap-gear"
      :title="t('taskSettings')"
      :aria-label="t('taskSettings')"
      :disabled="disabled"
      :loading="loading"
    >
      <template #icon><SettingOutlined /></template>
    </a-button>
  </a-popover>

  <AppModal
    v-if="planField"
    v-model:open="open"
    size="lg"
    :title="`${task.app_name} · ${t('taskSettings')}`"
    :submitting="submitting"
    :mask-closable="false"
    :ok-text="t('save')"
    :cancel-text="t('cancel')"
    :ok-disabled="disabled"
    @ok="submit"
  >
    <div class="zzzod-plan-modal">
      <p class="zzzod-plan-hint">{{ t('taskPlanHint') }}</p>
      <PlanList
        :panel="panel"
        v-model="planDraft"
        :columns="planField.columns ?? []"
        :new-item="planField.newItem ?? {}"
        :categories="categories"
        :disabled="disabled || submitting"
      />
      <div v-for="field in otherFields" :key="field.field" class="zzzod-task-field">
        <span>{{ taskTitle(panel, field.title) }}</span>
        <a-switch
          v-if="field.type === 'bool'"
          :checked="field.value === true"
          :aria-label="taskTitle(panel, field.title)"
          :disabled="disabled || submitting"
          @change="(value: unknown) => setFieldValue(field, Boolean(value))"
        />
        <a-input-number
          v-else-if="field.type === 'number'"
          class="zzzod-task-number"
          :value="field.value as number"
          :aria-label="taskTitle(panel, field.title)"
          :disabled="disabled || submitting"
          @change="(value: number | null) => setFieldValue(field, value)"
        />
        <a-select
          v-bind="selectPopupProps"
          v-else
          class="zzzod-task-select"
          :value="field.value == null ? undefined : String(field.value)"
          :options="taskOptions(panel, field.options)"
          :aria-label="taskTitle(panel, field.title)"
          :disabled="disabled || submitting"
          @change="(value: unknown) => setFieldValue(field, String(value))"
        />
      </div>
    </div>
  </AppModal>
</template>

<style scoped>
.zzzod-task-fields,
.zzzod-plan-modal {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.zzzod-task-field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.zzzod-task-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.zzzod-task-number {
  width: 100px;
}

.zzzod-task-select {
  min-width: 150px;
}

.zzzod-plan-modal {
  gap: 12px;
}

.zzzod-plan-hint {
  margin: 0;
  color: var(--ant-color-text-secondary);
}
</style>
