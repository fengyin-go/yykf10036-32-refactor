/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  ticket?: string | null
  receipt?: Receipt | null
}

export type Receipt = {
  ticket: string
  module: string
  module_label: string
  action: string
  entry_id: number
  relic: string
  affected: string
  requirement: string
  status: string
  effective: boolean
  action_no: string | null
  stage: string
  registration_id: number | null
  message: string
  eligibility: EligibilityModule | null
  basis: EntryRow[]
  conflict: {
    type: string
    relic: string
    previous_stage: string
    observed_stages: string[]
    deregistered_at?: string
    affected: string
    resolved: boolean
    resolved_stage?: string
    operator_note?: string
  } | null
  resolution: string | null
  next_step: string | null
  created_at: string
  updated_at: string
}

export type EligibilityModule = {
  relic: string
  requirement: string
  requirement_label: string
  eligible: boolean
  stage: string
  observed_stages: string[]
  registration_id: number | null
  registered: boolean
  reason: string
  action: string
  affects: string
  module_label: string
}

export type RecheckItem = {
  relic: string
  registry_entry_id: number | null
  affects: string[]
  pending: number
  receipts: {
    ticket: string
    module: string
    module_label: string
    action: string
    entry_id: number
    affected: string
    status: string
    resolution: string
    stage: string
    message: string
    next_step: string
    observed_stages: string[]
    reason: string
  }[]
}

export type EligibilityResult = {
  relic: string
  registry_entry: EntryRow | null
  observed_stages: string[]
  modules: Record<'archive_doc' | 'insurance', EligibilityModule>
  rechecks: RecheckItem[]
  pending_receipts: Receipt[]
}

export type RecheckResult = {
  ok: boolean
  relic: string
  message: string
  restored_stage: string
  resolved: {
    ticket: string
    module: string
    module_label: string
    affected: string
    action: string
  }[]
}

export type PendingAction = {
  ticket: string
  module: string
  entryId: number
  entryLabel: string
  action: string
  createdAt: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
