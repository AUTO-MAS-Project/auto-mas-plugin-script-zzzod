<script setup lang="ts">
import { selectPopupProps } from '../../shared/selectProps'
import { computed } from 'vue'
import draggable from 'vuedraggable'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons-vue'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { taskOptions, taskTitle, translatePanelLabel } from '../../shared/panelLabels'
import type { Option, Value } from '../../shared/types'
import type { Category, Plan, PlanColumn } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext; columns: PlanColumn[]; newItem: Plan; categories: Category[]; disabled?: boolean }>()
const model = defineModel<Plan[]>({ required: true })
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
let nextKey = 0
const plans = computed({
  get: () => {
    for (const plan of model.value) plan.__key ??= 'plan-' + nextKey++
    return model.value
  },
  set: value => { model.value = value },
})

function selectValue(plan: Plan, column: PlanColumn) {
  const value = plan[column.field]
  return value == null ? undefined : String(value)
}

function numberValue(plan: Plan, column: PlanColumn) {
  const value = plan[column.field]
  return value == null ? null : Number(value)
}

const categoryOf = (plan: Plan) =>
  props.categories.find(category => category.name === plan.category_name)
const missionTypeOf = (plan: Plan) =>
  categoryOf(plan)?.mission_types.find(type => type.name === plan.mission_type_name)

function optionsFor(column: PlanColumn, plan: Plan): Option[] | undefined {
  if (column.type !== 'cascade') return taskOptions(panel, column.options ?? [])
  if (column.field === 'mission_type_name') {
    return (categoryOf(plan)?.mission_types ?? []).map(item => ({
      value: item.name,
      label: item.display,
    }))
  }
  if (column.field === 'mission_name') {
    return (missionTypeOf(plan)?.missions ?? []).map(item => ({
      value: item.name,
      label: item.display,
    }))
  }
  return props.categories.map(item => ({ value: item.name, label: item.label }))
}

function visibleColumns(plan: Plan) {
  return props.columns.filter(column => {
    if (column.type === 'cascade' && !optionsFor(column, plan)?.length) return false
    const conditions = Array.isArray(column.showWhen)
      ? column.showWhen
      : column.showWhen
        ? [column.showWhen]
        : []
    return conditions.every(
      ({ field, value, not }) => (String(plan[field] ?? '') === value) !== !!not
    )
  })
}

function update(plan: Plan, field: string, value: Value) {
  plan[field] = value
  if (field === 'category_name') {
    plan.mission_type_name = categoryOf(plan)?.mission_types[0]?.name ?? ''
  }
  if (field === 'category_name' || field === 'mission_type_name') {
    plan.mission_name = missionTypeOf(plan)?.missions[0]?.name ?? null
  }
}

function remove(index: number) {
  plans.value = plans.value.filter((_, item) => item !== index)
}

function add() {
  plans.value = [...plans.value, { ...props.newItem, run_times: 0, __key: 'plan-' + nextKey++ }]
}
</script>

<template>
  <div class="plan-editor">
    <draggable
      v-model="plans"
      item-key="__key"
      handle=".plan-drag-handle"
      :animation="200"
      :disabled="disabled"
      class="plan-list"
    >
      <template #item="{ element: plan, index }">
        <div class="plan-item">
          <span
            class="plan-drag-handle"
            :title="t('dragSortHint')"
            :aria-label="t('dragSortHint')"
          >
            <span class="drag-dots" aria-hidden="true"></span>
          </span>
          <div class="plan-fields">
            <div v-for="col in visibleColumns(plan)" :key="col.field" class="plan-field">
              <span class="plan-field-label">{{ taskTitle(panel, col.title) }}</span>
              <a-select
                v-bind="selectPopupProps"
                v-if="col.type !== 'number'"
                :value="selectValue(plan, col)"
                :options="optionsFor(col, plan)"
                size="small"
                class="plan-field-control"
                :disabled="disabled"
                @change="(value: unknown) => update(plan, col.field, String(value))"
              />
              <a-input-number
                v-else
                :value="numberValue(plan, col)"
                size="small"
                class="plan-field-control"
                :disabled="disabled"
                @change="(value: number | null) => update(plan, col.field, value)"
              />
            </div>
          </div>
          <div class="plan-item-side">
            <span class="plan-run-times">
              {{ t('planRunTimes', { count: Number(plan.run_times) || 0 }) }}
            </span>
            <a-button
              size="small"
              type="text"
              class="plan-delete"
              :aria-label="t('planDelete')"
              :disabled="disabled"
              @click="remove(index)"
            >
              <template #icon><DeleteOutlined /></template>
            </a-button>
          </div>
        </div>
      </template>
    </draggable>

    <a-button size="small" type="dashed" block class="plan-add" :disabled="disabled" @click="add">
      <template #icon><PlusOutlined /></template>
      {{ t('planAdd') }}
    </a-button>
  </div>
</template>

<style scoped>
.plan-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.plan-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.plan-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-fill-quaternary);
}

.plan-drag-handle {
  cursor: grab;
  padding: 6px 2px;
  color: var(--ant-color-text-quaternary);
  display: inline-flex;
  align-items: center;
}

.plan-drag-handle:hover {
  color: var(--ant-color-text-secondary);
}

.drag-dots {
  display: inline-block;
  width: 8px;
  height: 12px;
  background-image: radial-gradient(circle, currentColor 1px, transparent 1.2px);
  background-size: 4px 4px;
}

.plan-fields {
  flex: 1;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  min-width: 0;
}

.plan-field {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.plan-field-label {
  font-size: 12px;
  color: var(--ant-color-text-secondary);
  white-space: nowrap;
}

.plan-field-control {
  min-width: 120px;
}

.plan-item-side {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
}

.plan-run-times {
  font-size: 12px;
  color: var(--ant-color-text-tertiary);
  white-space: nowrap;
}

/* 删除按钮：深红低透明，悬停全透明度（项目约定） */
.plan-delete {
  color: var(--ant-color-error);
  opacity: 0.75;
}

.plan-delete:hover {
  opacity: 1;
  color: var(--ant-color-error);
}

.plan-add {
  margin-top: 2px;
}
</style>
