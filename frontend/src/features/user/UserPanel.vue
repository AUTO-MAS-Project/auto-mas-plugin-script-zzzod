<script setup lang="ts">
import { computed, onMounted, onScopeDispose, onUnmounted, provide, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { QuestionCircleOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { BasicInfoBlock, ConfigSourceBlock, GameBindingBlock, NotifyBlock, ScriptHooksBlock } from '@auto-mas/blocks'
import { FieldLabelWithHint, NoData, SectionCard } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translatePanelLabel } from '../../shared/panelLabels'
import type { Value, Option } from '../../shared/types'
import { createOperationFeedback, operationFeedbackKey } from '../../shared/operationFeedback'
import { zzzodRequests, type ZzzOdRequestError } from '../../shared/zzzodRequests'
import { selectPopupProps } from '../../shared/selectProps'
import type {
  CatalogItem,
  Instance,
  Launchers,
  NativeConfig,
  Task,
} from '../../shared/types'
import InstanceManager from './InstanceManager.vue'
import LaunchArgumentFields from './LaunchArgumentFields.vue'
import NativeAccountSection from './NativeAccountSection.vue'
import TaskBoard from './TaskBoard.vue'
import TeamSettings from './TeamSettings.vue'
import UserGame from './UserGame.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const { t: hostT } = useI18n()
const openConfigLabel = computed(() =>
  hostT('core.edit.openConfigWindow', {
    script: panel.scriptType?.value || panel.mount.pluginName,
  })
)

const t = (key: string, params?: Record<string, string | number>) => translatePanelLabel(panel, key, params)
const feedback = createOperationFeedback(panel.notify)
provide(operationFeedbackKey, feedback)
const { working, error, run, report } = feedback
const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)
const config = panel.values
const revision = panel.configRevision
const { userInstallation, get, post } = zzzodRequests(panel)

const scriptRoot = ref('')
let refreshVersion = 0
let instancesVersion = 0
let nativeVersion = 0
let refreshInFlight = 0
let nativeLoadInFlight = 0
let backgroundRefreshing = false
let pendingBackgroundRefresh = false
const instances = ref<Instance[]>([])
const launchers = ref<Launchers>()
const catalog = ref<CatalogItem[]>([])
const native = ref<NativeConfig>()
const nativeAccount = ref<Record<string, string>>({})
const nativeAccountBaseline = ref<Record<string, string>>({})
const nativeLaunchAdvanceBaseline = ref('')
const nativeScopeKey = ref('')
const loading = ref(true)
const nativeLoading = ref(false)
const nativeSaving = ref(false)
const taskDragging = ref(false)
const taskSyncToken = ref(0)
const importIdx = ref<string>()
const importLoading = ref(false)
const reloadHint = ref(false)
const importRevision = ref(0)
const launchArgsOpen = ref<string[]>([])

const nativeMode = computed(() => config.value.info?.mode === 'native')
const hasRoot = computed(() => Boolean(scriptRoot.value))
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
const taskDescription = computed(() => {
  const labels = {
    openConfig: openConfigLabel.value,
    management: hostT('core.edit.configurationManagement'),
  }
  return nativeMode.value
    ? t('directTasksDesc', labels)
    : t('oneDragonDesc', { ...labels, actions: hostT('core.edit.configSourceActions') })
})
const instanceOptions = computed<Option[]>(() =>
  instances.value.map(item => ({
    label: `${String(item.idx).padStart(2, '0')} - ${item.name}`,
    value: String(item.idx),
  }))
)
const importOptions = computed(() =>
  instanceOptions.value.filter(item => Number(item.value) !== native.value?.instanceIdx)
)
const selectedInstanceValue = computed(() => {
  const idx = native.value?.instanceIdx
  return idx === undefined ? undefined : String(idx)
})
const afterDoneOptions = computed(() => [
  { value: '无', label: t('afterDoneNone') },
  { value: '关闭游戏', label: t('afterDoneCloseGame') },
  { value: '关机', label: t('afterDoneShutdown') },
])
const instanceRunOptions = computed(() => [
  { value: '仅运行当前', label: t('instanceRunCurrent') },
  { value: '全部实例', label: t('instanceRunAll') },
])
const launchersUsable = computed(() => ({
  smart: Boolean(launchers.value?.original_available || launchers.value?.integrated_available),
  original: Boolean(launchers.value?.original_available),
  integrated: Boolean(launchers.value?.integrated_available),
}))
const launcherOptions = computed(() => [
  {
    label: t('launcherAuto'),
    value: '自动',
    disabled: !launchersUsable.value.smart,
    hint: t('launcherAutoHint'),
  },
  {
    label: t('launcherOriginal'),
    value: '原始',
    disabled: !launchersUsable.value.original,
    hint: t('launcherOriginalHint'),
  },
  {
    label: t('launcherIntegrated'),
    value: '集成',
    disabled: !launchersUsable.value.integrated,
    hint: t('launcherIntegratedHint'),
  },
])
const launchArgs = computed(() => native.value?.launchArgs ?? null)
const afterDoneValue = computed(() =>
  nativeMode.value ? String(native.value?.afterDone ?? '无') : String(config.value.OneDragon?.AfterDone ?? '关闭游戏')
)
const launchArgumentOn = computed(() =>
  nativeMode.value
    ? Boolean(launchArgs.value?.launch_argument)
    : Boolean(config.value.Game?.LaunchArgument)
)
const taskScope = computed(() =>
  JSON.stringify([
    scriptRoot.value,
    config.value.info?.mode,
    native.value?.instanceIdx,
    importRevision.value,
  ])
)
type SavedAppEntry = { app_id: string; enabled: boolean }

function parseSavedAppList(): SavedAppEntry[] | null {
  let raw: unknown
  try {
    raw = JSON.parse(String(config.value.OneDragon?.AppList || '[]'))
  } catch (cause) {
    if (cause instanceof SyntaxError) return null
    throw cause
  }
  if (!Array.isArray(raw) || raw.some(item => typeof item?.app_id !== 'string')) return null
  const deduped: SavedAppEntry[] = []
  const seen = new Set<string>()
  for (const item of raw) {
    const app_id = item.app_id.trim()
    if (!app_id || seen.has(app_id)) continue
    seen.add(app_id)
    deduped.push({ app_id, enabled: Boolean(item.enabled) })
  }
  return deduped
}

const taskList = computed<Task[] | null>(() => {
  if (nativeMode.value) {
    return (native.value?.tasks ?? []).map(task => ({
      app_id: task.app_id,
      app_name: task.app_name,
      enabled: task.enabled,
      configurable: task.configurable,
      jump: task.jump,
    }))
  }
  const apps = parseSavedAppList()
  if (apps === null) return null
  const defaultBook = new Map(
    catalog.value.filter(item => item.default_group).map(item => [item.app_id, item])
  )
  const saved = new Set(apps.map(item => item.app_id))
  return [
    ...catalog.value
      .filter(item => item.default_group && !saved.has(item.app_id))
      .map(item => ({
        app_id: item.app_id,
        app_name: item.app_name,
        enabled: false,
        configurable: item.configurable,
        jump: item.jump,
      })),
    ...apps
      .filter(item => defaultBook.has(item.app_id))
      .map(item => {
        const meta = defaultBook.get(item.app_id)!
        return {
          app_id: item.app_id,
          app_name: meta.app_name || item.app_id,
          enabled: item.enabled,
          configurable: meta.configurable,
          jump: meta.jump,
        }
      }),
  ]
})

watch(launchArgumentOn, on => {
  launchArgsOpen.value = on ? ['launch-args'] : []
})

// 配置源切换（独立 <-> 原生）即时生效，无需重新打开页面。
watch(
  () => String(config.value.info?.mode ?? ''),
  (base, previous) => {
    if (!hasRoot.value) return
    if (base === 'native' && previous !== 'native') {
      if (native.value) return
      void run(async () => {
        if (!instances.value.length) await loadInstances()
        const selected = pickNativeInstance(instances.value)
        if (selected === undefined) {
          applyNative(undefined, { preserveAccountDraft: false, preserveLaunchDraft: false })
          return
        }
        await loadNative(selected, { preserveAccountDraft: false, preserveLaunchDraft: false })
      })
      return
    }
    if (base !== 'native' && previous === 'native') {
      nativeVersion++
      applyNative(undefined, { preserveAccountDraft: false, preserveLaunchDraft: false })
    }
  }
)

function selectLaunchArgsPanel(key: string | number | Array<string | number>) {
  launchArgsOpen.value = (Array.isArray(key) ? key : [key]).map(item => String(item))
}

function getNative(instanceIdx: number) {
  return get<NativeConfig>('native-config', { instanceIdx })
}

function pickNativeInstance(items: Instance[]): number | undefined {
  return (
    items.find(item => item.idx === native.value?.instanceIdx)?.idx ??
    items.find(item => item.active)?.idx ??
    items[0]?.idx
  )
}

type ApplyNativeOptions = {
  preserveAccountDraft?: boolean
  preserveLaunchDraft?: boolean
  rootPath?: string
}

function applyNative(data: NativeConfig | undefined, options: ApplyNativeOptions = {}) {
  const {
    preserveAccountDraft = true,
    preserveLaunchDraft = true,
    rootPath = scriptRoot.value,
  } = options
  const nextScopeKey = data === undefined ? '' : `${rootPath}#${data.instanceIdx}`
  const sameScope =
    data !== undefined && nativeScopeKey.value !== '' && nativeScopeKey.value === nextScopeKey
  const incoming: Record<string, string> = {}
  for (const field of data?.account ?? []) {
    if (field.value !== null) incoming[field.key] = field.value
  }
  if (sameScope && preserveAccountDraft) {
    const merged: Record<string, string> = {}
    for (const key of Object.keys(incoming)) {
      const currentVal = nativeAccount.value[key]
      const baseVal = nativeAccountBaseline.value[key]
      merged[key] =
        currentVal !== undefined && currentVal !== baseVal ? currentVal : incoming[key]
    }
    nativeAccount.value = merged
  } else {
    nativeAccount.value = { ...incoming }
  }
  nativeAccountBaseline.value = incoming

  const incomingAdvance = data?.launchArgs?.launch_argument_advance ?? ''
  const currentAdvance = native.value?.launchArgs?.launch_argument_advance
  const nextData =
    sameScope &&
    preserveLaunchDraft &&
    data?.launchArgs &&
    currentAdvance !== undefined &&
    currentAdvance !== nativeLaunchAdvanceBaseline.value
      ? {
          ...data,
          launchArgs: {
            ...data.launchArgs,
            launch_argument_advance: currentAdvance,
          },
        }
      : data
  nativeLaunchAdvanceBaseline.value = incomingAdvance
  nativeScopeKey.value = nextScopeKey
  native.value = nextData
}

async function loadInstances() {
  const version = ++instancesVersion
  const [instanceData, launcherData, catalogData] = await Promise.all([
    get<{ data: Instance[] }>('instances'),
    get<Launchers>('launchers'),
    get<{ data: CatalogItem[] }>('catalog'),
  ])
  if (version !== instancesVersion) return false
  instances.value = instanceData.data
  launchers.value = launcherData
  catalog.value = catalogData.data
  return true
}

async function loadNative(instanceIdx: number, options: ApplyNativeOptions = {}) {
  const version = ++nativeVersion
  nativeLoadInFlight++
  nativeLoading.value = true
  try {
    const data = await getNative(instanceIdx)
    if (version === nativeVersion) applyNative(data, options)
  } finally {
    nativeLoadInFlight = Math.max(0, nativeLoadInFlight - 1)
    nativeLoading.value = nativeLoadInFlight > 0
  }
}

async function refresh() {
  const version = ++refreshVersion
  refreshInFlight++
  loading.value = true
  try {
    const { rootPath } = await userInstallation()
    if (version !== refreshVersion) return
    scriptRoot.value = rootPath
    if (!rootPath) {
      instancesVersion++
      nativeVersion++
      instances.value = []
      catalog.value = []
      applyNative(undefined, {
        preserveAccountDraft: false,
        preserveLaunchDraft: false,
        rootPath: '',
      })
      reloadHint.value = false
      return
    }
    const applied = await loadInstances()
    if (!applied || version !== refreshVersion) return
    if (!nativeMode.value || !instances.value.length) {
      applyNative(undefined, {
        preserveAccountDraft: false,
        preserveLaunchDraft: false,
        rootPath,
      })
    } else {
      const selected = pickNativeInstance(instances.value)
      if (selected !== undefined) {
        await loadNative(selected, {
          preserveAccountDraft: true,
          preserveLaunchDraft: true,
          rootPath,
        })
      }
    }
    if (version === refreshVersion) reloadHint.value = false
  } catch (cause) {
    if (version === refreshVersion) report(cause)
  } finally {
    refreshInFlight = Math.max(0, refreshInFlight - 1)
    loading.value = refreshInFlight > 0
  }
}

const backgroundSyncBlocked = computed(() =>
  Boolean(
    loading.value ||
      nativeLoading.value ||
      nativeSaving.value ||
      working.value ||
      disabled.value ||
      taskDragging.value ||
      panel.nativeSessionActive?.value
  )
)

async function refreshNativeInBackground() {
  if (!nativeMode.value || !hasRoot.value) return
  if (backgroundSyncBlocked.value || backgroundRefreshing) {
    pendingBackgroundRefresh = true
    return
  }
  backgroundRefreshing = true
  pendingBackgroundRefresh = false
  const instVer = ++instancesVersion
  const natVer = ++nativeVersion
  const rootPath = scriptRoot.value
  try {
    const [instanceData, catalogData] = await Promise.all([
      get<{ data: Instance[] }>('instances'),
      get<{ data: CatalogItem[] }>('catalog'),
    ])
    if (
      instVer !== instancesVersion ||
      natVer !== nativeVersion ||
      !nativeMode.value ||
      backgroundSyncBlocked.value
    ) {
      if (backgroundSyncBlocked.value) pendingBackgroundRefresh = true
      return
    }
    instances.value = instanceData.data
    catalog.value = catalogData.data
    const selected = pickNativeInstance(instanceData.data)
    if (selected === undefined) {
      applyNative(undefined, {
        preserveAccountDraft: false,
        preserveLaunchDraft: false,
        rootPath,
      })
      return
    }
    const data = await getNative(selected)
    if (natVer !== nativeVersion || !nativeMode.value || backgroundSyncBlocked.value) {
      if (backgroundSyncBlocked.value) pendingBackgroundRefresh = true
      return
    }
    applyNative(data, {
      preserveAccountDraft: true,
      preserveLaunchDraft: true,
      rootPath,
    })
  } catch {
    // 后台聚焦刷新静默容错，避免打断当前编辑。
  } finally {
    backgroundRefreshing = false
    if (pendingBackgroundRefresh && !backgroundSyncBlocked.value) {
      void refreshNativeInBackground()
    }
  }
}

function onTaskDragging(active: boolean) {
  taskDragging.value = active
}

function selectInstance(next: unknown) {
  void run(() =>
    loadNative(Number(next), { preserveAccountDraft: false, preserveLaunchDraft: false })
  )
}

async function updateInstances(items: Instance[], added?: number) {
  instances.value = items
  const selected =
    added ??
    items.find(item => item.idx === native.value?.instanceIdx)?.idx ??
    items.find(item => item.active)?.idx ??
    items[0]?.idx
  if (selected === undefined || selected === native.value?.instanceIdx) return
  await loadNative(selected, { preserveAccountDraft: false, preserveLaunchDraft: false })
}

function clearDeletedInstance(idx: number) {
  if (native.value?.instanceIdx === idx) {
    applyNative(undefined, { preserveAccountDraft: false, preserveLaunchDraft: false })
  }
}

function isCurrentNativeScope(version: number, rootPath: string, instanceIdx: number) {
  return (
    version === nativeVersion &&
    scriptRoot.value === rootPath &&
    native.value?.instanceIdx === instanceIdx
  )
}

function persistNative(
  patch: object,
  options: ApplyNativeOptions = {},
  onError?: (cause: unknown, isCurrent: boolean) => boolean | void
) {
  const instanceIdx = native.value?.instanceIdx
  if (instanceIdx === undefined) return Promise.resolve()
  const version = ++nativeVersion
  const rootPath = scriptRoot.value
  return post<NativeConfig>('native-config/save', { instanceIdx, ...patch })
    .then(data => {
      if (isCurrentNativeScope(version, rootPath, instanceIdx)) {
        applyNative(data, { ...options, rootPath })
      }
    })
    .catch(cause => {
      const current = isCurrentNativeScope(version, rootPath, instanceIdx)
      if (onError?.(cause, current) === true) return
      throw cause
    })
}

function saveNative(patch: object, options: ApplyNativeOptions = {}) {
  void run(() => persistNative(patch, options))
}

function saveNativeAccount() {
  void run(async () => {
    nativeSaving.value = true
    try {
      const changed: Record<string, string> = {}
      for (const [key, value] of Object.entries(nativeAccount.value)) {
        if (value !== nativeAccountBaseline.value[key]) changed[key] = value
      }
      await persistNative(
        { account: changed },
        { preserveAccountDraft: false, preserveLaunchDraft: true }
      )
      panel.notify('success', t('nativeSaved'))
    } finally {
      nativeSaving.value = false
    }
  })
}

function saveNativeLaunchField(key: string, value: string | boolean) {
  saveNative(
    { launchArgs: { [key]: value } },
    {
      preserveAccountDraft: true,
      preserveLaunchDraft: key !== 'launch_argument_advance',
    }
  )
}

function mergeNativeTasks(tasks: Task[]) {
  const existing = new Map((native.value?.tasks ?? []).map(task => [task.app_id, task]))
  return tasks.map(task => {
    const source = existing.get(task.app_id)
    return {
      app_id: task.app_id,
      app_name: task.app_name,
      enabled: task.enabled,
      default_group: source?.default_group ?? true,
      configurable: task.configurable ?? source?.configurable,
      jump: task.jump ?? source?.jump,
      priority: source?.priority ?? null,
    }
  })
}

function replaceActiveSlots(
  allApps: SavedAppEntry[],
  activeIds: Set<string>,
  ordered: SavedAppEntry[]
) {
  const next = allApps.map(item => ({ ...item }))
  const activeIndices: number[] = []
  for (let i = 0; i < next.length; i++) {
    if (activeIds.has(next[i].app_id)) activeIndices.push(i)
  }
  for (let i = 0; i < activeIndices.length; i++) {
    next[activeIndices[i]] = ordered[i]
  }
  return next
}

async function saveIndependentAppList(next: SavedAppEntry[]) {
  const result = await panel.saveConfig(
    [{ group: 'OneDragon', field: 'AppList', value: JSON.stringify(next) }],
    'commit'
  )
  if (!result.ok) throw new Error(result.message || t('saveFailed'))
}

function toggleTask(payload: { app_id: string; enabled: boolean }) {
  if (!nativeMode.value) {
    const allApps = parseSavedAppList()
    if (allApps === null) return
    const existingIndex = allApps.findIndex(item => item.app_id === payload.app_id)
    if (existingIndex >= 0) {
      const next = allApps.map((item, idx) =>
        idx === existingIndex ? { ...item, enabled: payload.enabled } : item
      )
      void run(() =>
        saveIndependentAppList(next).catch(cause => {
          taskSyncToken.value++
          throw cause
        })
      )
      return
    }
    if (!payload.enabled) return
    const registeredIds = new Set(
      catalog.value.filter(item => item.default_group).map(item => item.app_id)
    )
    const activeIds = new Set<string>([payload.app_id])
    for (const item of allApps) {
      if (registeredIds.has(item.app_id)) activeIds.add(item.app_id)
    }
    const targetEntry: SavedAppEntry = { app_id: payload.app_id, enabled: true }
    const orderedActive = [
      targetEntry,
      ...allApps.filter(item => activeIds.has(item.app_id)),
    ]
    const next = replaceActiveSlots([...allApps, targetEntry], activeIds, orderedActive)
    void run(() =>
      saveIndependentAppList(next).catch(cause => {
        taskSyncToken.value++
        throw cause
      })
    )
    return
  }
  if (!native.value) return
  const prevTasks = native.value.tasks
  native.value = {
    ...native.value,
    tasks: prevTasks.map(item =>
      item.app_id === payload.app_id ? { ...item, enabled: payload.enabled } : item
    ),
  }
  void run(() =>
    persistNative({ taskToggle: payload }, {}, (_cause, isCurrent) => {
      if (!isCurrent) return true
      if (native.value) native.value = { ...native.value, tasks: prevTasks }
      taskSyncToken.value++
      pendingBackgroundRefresh = true
    })
  )
}

function reorderTasks(payload: { tasks: Task[]; expectedOrder: string[] }) {
  const { tasks, expectedOrder } = payload
  const orderedIds = tasks.map(task => task.app_id)
  if (!nativeMode.value) {
    const currentVisibleOrder = (taskList.value ?? []).map(item => item.app_id)
    if (
      currentVisibleOrder.length !== expectedOrder.length ||
      currentVisibleOrder.some((id, idx) => id !== expectedOrder[idx])
    ) {
      taskSyncToken.value++
      return
    }
    const allApps = parseSavedAppList()
    if (allApps === null) return
    const existingMap = new Map(allApps.map(item => [item.app_id, item]))
    const withNew = [...allApps]
    const ordered: SavedAppEntry[] = []
    for (const app_id of orderedIds) {
      const existing = existingMap.get(app_id)
      if (existing) {
        ordered.push({ ...existing })
      } else {
        const entry: SavedAppEntry = { app_id, enabled: false }
        ordered.push(entry)
        withNew.push({ ...entry })
      }
    }
    const visibleIds = new Set(orderedIds)
    const next = replaceActiveSlots(withNew, visibleIds, ordered)
    void run(() =>
      saveIndependentAppList(next).catch(cause => {
        taskSyncToken.value++
        throw cause
      })
    )
    return
  }
  if (!native.value) return
  const prevTasks = native.value.tasks
  const rootPath = scriptRoot.value
  native.value = { ...native.value, tasks: mergeNativeTasks(tasks) }
  void run(() =>
    persistNative(
      { taskOrder: orderedIds, expectedTaskOrder: expectedOrder },
      {},
      (cause, isCurrent) => {
        if (!isCurrent) return true
        const err = cause as ZzzOdRequestError<NativeConfig>
        if (err?.code === 409 && err.data && Array.isArray(err.data.tasks)) {
          applyNative(err.data, {
            preserveAccountDraft: true,
            preserveLaunchDraft: true,
            rootPath,
          })
          taskSyncToken.value++
          panel.notify('warning', err.message)
          return true
        }
        if (native.value) native.value = { ...native.value, tasks: prevTasks }
        taskSyncToken.value++
        pendingBackgroundRefresh = true
      }
    )
  )
}

function setNativeAccountValue(key: string, value: string) {
  nativeAccount.value = { ...nativeAccount.value, [key]: value }
}

function saveGame(field: string, value: Value) {
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'Game', field: field, value: value }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}

function saveGameScreenSize(value: string) {
  saveGame('ScreenSize', value)
}

function saveGameFullScreen(value: string) {
  saveGame('FullScreen', value)
}

function saveGamePopupWindow(value: boolean) {
  saveGame('PopupWindow', value)
}

function saveGameDx12(value: boolean) {
  saveGame('Dx12', value)
}

function saveGameMonitor(value: string) {
  saveGame('Monitor', value)
}

function saveGameAdvancedArguments(value: string) {
  saveGame('LaunchArgumentAdvance', value)
}

function saveAfterDone(next: unknown) {
  const value = String(next ?? '')
  if (nativeMode.value) {
    saveNative({ afterDone: value })
    return
  }
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'OneDragon', field: 'AfterDone', value: value }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}

function saveInstanceRunMode(next: unknown) {
  const value = String(next ?? '')
  void run(async () => {
    await post('instances/run-mode', { instanceRun: value })
    if (native.value) native.value = { ...native.value, instanceRun: value }
  })
}

function saveLauncherMode(next: unknown) {
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'info', field: 'launcher_mode', value: String(next ?? '自动') }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}

function saveLaunchArgument(raw: unknown) {
  const value = Boolean(raw)
  if (nativeMode.value) {
    saveNativeLaunchField('launch_argument', value)
    return
  }
  void run(async () => {
    const result = await panel.saveConfig([{ group: 'Game', field: 'LaunchArgument', value: value }], 'commit')
    if (!result.ok) throw new Error(result.message || t('saveFailed'))
  })
}

function importConfig() {
  const source = importIdx.value
  if (source === undefined) return
  void run(async () => {
    if (!(await panel.confirm({ message: t('importConfirmDesc'), danger: true })).confirmed) return
    importLoading.value = true
    try {
      const previousRevision = revision.value
      await post('import', { instanceIdx: Number(source) })
      importIdx.value = undefined
      importRevision.value++
      reloadHint.value = revision.value === previousRevision
      await refresh()
      panel.notify('success', t('importSuccess'))
    } finally {
      importLoading.value = false
    }
  })
}

refresh()

// 宿主「配置恢复」成功后会回读配置：账号/原生数据都从后端重拉，避免旧表单值写回。
onScopeDispose(
  panel.onConfigReloaded(() => {
    void refresh()
  })
)

watch(backgroundSyncBlocked, (blocked, wasBlocked) => {
  if (wasBlocked && !blocked && pendingBackgroundRefresh) {
    void refreshNativeInBackground()
  }
})

watch(
  () => Boolean(panel.nativeSessionActive?.value),
  (active, previous) => {
    if (previous && !active && nativeMode.value) {
      void refreshNativeInBackground()
    }
  }
)

function onWindowFocus() {
  void refreshNativeInBackground()
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') {
    void refreshNativeInBackground()
  }
}

onMounted(() => {
  window.addEventListener('focus', onWindowFocus)
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  window.removeEventListener('focus', onWindowFocus)
  document.removeEventListener('visibilitychange', onVisibilityChange)
})
</script>

<template>
  <div class="zzzod-page">
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''" />

    <a-alert v-if="!hasRoot && !loading" type="info" show-icon :message="t('rootPathRequired')" />

    <BasicInfoBlock :panel="panel">
      <ConfigSourceBlock
        :panel="panel"
        embedded
        :show-actions="true"
        :show-quick-config="false"
        :options="configModeOptions"
        :alert-message="configModeAlert"
        :base-binding="{ group: 'info', field: 'mode' }"
      />

      <template v-if="hasRoot">
        <a-form-item v-if="nativeMode">
          <a-tooltip :title="t('openNativeConfigHint')">
            <a-button
              type="primary"
              ghost
              :disabled="disabled || loading || nativeLoading || panel.nativeSessionActive?.value"
              :loading="panel.nativeSessionLoading?.value"
              @click="panel.startNativeSession?.()"
            >
              <template #icon><SettingOutlined /></template>
              {{ openConfigLabel }}
            </a-button>
          </a-tooltip>
        </a-form-item>
        <a-row :gutter="24">
          <a-col v-if="nativeMode" :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint
                  :text="t('directInstanceRun')"
                  :hint="t('directInstanceRunHint')"
                  variant="form"
                />
              </template>
              <a-select
                v-bind="selectPopupProps"
                :value="native?.instanceRun ?? '全部实例'"
                :options="instanceRunOptions"
                size="large"
                style="width: 100%"
                :disabled="disabled || nativeLoading"
                @change="saveInstanceRunMode"
              />
            </a-form-item>
          </a-col>
          <a-col v-else :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint
                  :text="t('quickImport')"
                  :hint="t('importConfigHint')"
                  variant="form"
                />
              </template>
              <a-space-compact block size="large">
                <a-select
                  v-bind="selectPopupProps"
                  v-model:value="importIdx"
                  class="zzzod-import-select"
                  :options="importOptions"
                  size="large"
                  :placeholder="t('importPlaceholder')"
                  :loading="loading"
                  :disabled="disabled"
                  allow-clear
                />
                <a-button
                  size="large"
                  :loading="importLoading"
                  :disabled="disabled || importIdx === undefined"
                  @click="importConfig"
                >
                  {{ t('import') }}
                </a-button>
              </a-space-compact>
            </a-form-item>
          </a-col>
          <a-col :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <span class="zzzod-form-label">{{ t('launcherMode') }}</span>
              </template>
              <a-select
                v-bind="selectPopupProps"
                :value="String(config.info?.launcher_mode ?? '自动')"
                size="large"
                style="width: 100%"
                :loading="loading"
                :disabled="disabled"
                :options="launcherOptions"
                @change="saveLauncherMode"
              >
                <template #option="{ label, hint }">
                  <a-tooltip :title="hint">
                    <span class="zzzod-launcher-option">{{ label }}</span>
                  </a-tooltip>
                </template>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>

        <template v-if="nativeMode">
          <InstanceManager :panel="panel"
            :instances="instances"
            :update-instances="updateInstances"
            :selected="native?.instanceIdx"
            :deleted="clearDeletedInstance"
            :disabled="loading"
          />

          <a-row :gutter="24">
            <a-col :xs="24" :md="12">
              <a-form-item>
                <template #label>
                  <FieldLabelWithHint
                    :text="t('directInstance')"
                    :hint="t('directInstanceHint')"
                    variant="form"
                  />
                </template>
                <a-select
                  v-bind="selectPopupProps"
                  :value="selectedInstanceValue"
                  :options="instanceOptions"
                  size="large"
                  style="width: 100%"
                  :placeholder="t('directPickInstance')"
                  :loading="nativeLoading"
                  :disabled="disabled"
                  @change="selectInstance"
                />
              </a-form-item>
            </a-col>
          </a-row>

          <a-alert type="info" show-icon :message="t('directBindAlert')" />

          <NativeAccountSection :panel="panel"
            :fields="native?.account ?? []"
            :values="nativeAccount"
            :loading="nativeLoading"
            :saving="nativeSaving"
            :selected="native?.instanceIdx ?? null"
            :disabled="disabled"
            @update:value="setNativeAccountValue"
            @save="saveNativeAccount"
          />
        </template>

        <UserGame :panel="panel" v-else :disabled="loading || disabled" />

        <a-row :gutter="24">
          <a-col :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint :text="t('afterDone')" :hint="t('afterDoneHint')" variant="form" />
              </template>
              <a-select
                v-bind="selectPopupProps"
                :value="afterDoneValue"
                :options="afterDoneOptions"
                size="large"
                style="width: 100%"
                :loading="nativeLoading"
                :disabled="disabled"
                @change="saveAfterDone"
              />
            </a-form-item>
          </a-col>
        </a-row>
      </template>
    </BasicInfoBlock>

    <GameBindingBlock :panel="panel" />

    <a-form v-if="hasRoot" layout="vertical" class="zzzod-panel">
      <SectionCard variant="plain" :title="t('launchArgsTitle')">
        <template #actions>
          <a-tooltip :title="t('launchArgsSwitchHint')">
            <QuestionCircleOutlined class="zzzod-help-icon" />
          </a-tooltip>
          <a-switch
            :checked="launchArgumentOn"
            :disabled="disabled || nativeLoading"
            @change="saveLaunchArgument"
          />
        </template>
        <p class="zzzod-section-desc">{{ t('launchArgsDesc') }}</p>
        <a-collapse :active-key="launchArgsOpen" :bordered="false" @change="selectLaunchArgsPanel">
          <a-collapse-panel key="launch-args" :header="t('launchArgsDetail')">
            <a-spin :spinning="nativeLoading">
              <template v-if="nativeMode">
                <LaunchArgumentFields :panel="panel"
                  v-if="launchArgs"
                  v-model:screen-size="launchArgs.screen_size"
                  v-model:full-screen="launchArgs.full_screen"
                  v-model:popup-window="launchArgs.popup_window"
                  v-model:dx12="launchArgs.dx12"
                  v-model:monitor="launchArgs.monitor"
                  v-model:advanced-arguments="launchArgs.launch_argument_advance"
                  :disabled="disabled || !launchArgs.launch_argument"
                  @save-screen-size="saveNativeLaunchField('screen_size', $event)"
                  @save-full-screen="saveNativeLaunchField('full_screen', $event)"
                  @save-popup-window="saveNativeLaunchField('popup_window', $event)"
                  @save-dx12="saveNativeLaunchField('dx12', $event)"
                  @save-monitor="saveNativeLaunchField('monitor', $event)"
                  @save-advanced-arguments="saveNativeLaunchField('launch_argument_advance', $event)"
                />
                <NoData v-else :description="t('directPickInstanceFirst')" />
              </template>
              <LaunchArgumentFields :panel="panel"
                v-else
                :screen-size="String(config.Game?.ScreenSize ?? '1920x1080')"
                :full-screen="String(config.Game?.FullScreen ?? '0')"
                :popup-window="Boolean(config.Game?.PopupWindow)"
                :dx12="Boolean(config.Game?.Dx12)"
                :monitor="String(config.Game?.Monitor ?? '1')"
                :advanced-arguments="String(config.Game?.LaunchArgumentAdvance ?? '')"
                :disabled="disabled || !launchArgumentOn"
                @save-screen-size="saveGameScreenSize"
                @save-full-screen="saveGameFullScreen"
                @save-popup-window="saveGamePopupWindow"
                @save-dx12="saveGameDx12"
                @save-monitor="saveGameMonitor"
                @save-advanced-arguments="saveGameAdvancedArguments"
              />
            </a-spin>
          </a-collapse-panel>
        </a-collapse>
      </SectionCard>

      <SectionCard variant="plain">
        <a-alert v-if="reloadHint" type="info" show-icon :message="t('importReload')" />
        <TaskBoard :panel="panel"
          v-if="taskList"
          :key="'tasks' + taskScope"
          :tasks="taskList"
          :description="taskDescription"
          :instance-idx="native?.instanceIdx"
          :disabled="loading || disabled"
          :sync-token="taskSyncToken"
          @toggle="toggleTask"
          @reorder="reorderTasks"
          @dragging="onTaskDragging"
        />
        <a-alert v-else type="error" show-icon :message="t('appListInvalid')" />
        <TeamSettings
          :panel="panel"
          v-if="!nativeMode || native"
          :key="'teams' + taskScope"
          :instance-idx="nativeMode ? native?.instanceIdx : undefined"
          :disabled="loading || disabled"
        />
      </SectionCard>
    </a-form>

    <a-spin v-else-if="loading" />

    <ScriptHooksBlock :panel="panel" />
    <NotifyBlock :panel="panel" />
  </div>
</template>
