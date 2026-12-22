import type { PluginPanelValue } from '@auto-mas/host'

export type Value = PluginPanelValue
export type Option = { label: string; value: string; builtin?: boolean }

export type Instance = {
  idx: number
  name: string
  active: boolean
  active_in_od: boolean
  force_login_before_run: boolean
}

export type Task = {
  app_id: string
  app_name: string
  enabled: boolean
  configurable?: boolean
  jump?: boolean
}

export type CatalogItem = {
  app_id: string
  app_name: string
  default_group: boolean
  configurable?: boolean
  jump?: boolean
  priority: number | null
}

export type NativeTask = CatalogItem & { enabled: boolean }

export type NativeLaunchArgs = {
  launch_argument: boolean
  screen_size: string
  full_screen: string
  popup_window: boolean
  dx12: boolean
  monitor: string
  launch_argument_advance: string
}

export type NativeAccountField = {
  key: string
  title: string
  value: string | null
  options: Option[]
}

export type NativeConfig = {
  instanceIdx: number
  instanceName: string
  account: NativeAccountField[]
  tasks: NativeTask[]
  instanceRun: string
  afterDone: string
  launchArgs: NativeLaunchArgs | null
}

export type TaskConfigField = {
  field: string
  title: string
  type: 'select' | 'bool' | 'number' | 'team' | 'plan_list'
  value: Value | Plan[]
  options: Option[]
  columns?: PlanColumn[]
  newItem?: Plan
}

export type Condition = { field: string; value: string; not?: boolean }

export type PlanColumn = {
  field: string
  title: string
  type: 'cascade' | 'select' | 'number' | 'team'
  options?: Option[]
  showWhen?: Condition | Condition[]
}

export type Plan = Record<string, Value>

export type Category = {
  name: string
  label: string
  mission_types: { name: string; display: string; missions: { name: string; display: string }[] }[]
}

export type Team = { idx: number; name: string; autoBattle: string; agents: string[] }

export type TeamConfig = { teams: Team[]; autoBattle: Option[]; agentOptions: Option[] }

export type Slot = {
  idx: number
  kind: 'native' | 'mas' | 'orphan'
  has_dir: boolean
  size: number
  owners: { scriptId: string; userId: string; scriptName: string; userName: string; base: string }[]
}

export type RecycleEntry = {
  slot: number
  ts: string
  kind: 'slot' | 'mas'
  files: number
  size: number
  path: string
}

export type ScriptContext = {
  rootPath: string
  users: Option[]
}

export type Launchers = {
  original_available: boolean
  integrated_available: boolean
}
