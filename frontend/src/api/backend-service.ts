import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EligibilityResult,
  EntryRow,
  OverviewResult,
  PageResult,
  Receipt,
  RecheckItem,
  RecheckResult,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  ticket?: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify(ticket ? { action, ticket } : { action }),
  })
  return await response.json()
}

/** 未收到结果的办理先在本地留底，重开页面后按 ticket 查证或原样重试。 */
export type PendingAction = {
  ticket: string
  module: string
  entryId: number
  entryLabel: string
  action: string
  createdAt: string
}

const PENDING_KEY = 'workbench.pending-actions'

export function loadPendingActions(): PendingAction[] {
  try {
    const raw = localStorage.getItem(PENDING_KEY)
    return raw ? (JSON.parse(raw) as PendingAction[]) : []
  } catch {
    return []
  }
}

export function savePendingAction(action: PendingAction): void {
  const rows = loadPendingActions().filter((row) => row.ticket !== action.ticket)
  rows.push(action)
  localStorage.setItem(PENDING_KEY, JSON.stringify(rows))
}

export function clearPendingAction(ticket: string): void {
  const rows = loadPendingActions().filter((row) => row.ticket !== ticket)
  localStorage.setItem(PENDING_KEY, JSON.stringify(rows))
}

/** 断线重试前，按预生成的 ticket 查这笔办理到底有没有落库。 */
export async function getReceipt(ticket: string): Promise<Receipt> {
  const response = await request(`/api/cross/receipts/${encodeURIComponent(ticket)}`)
  if (!response.ok) throw new Error('办理回执尚未生成')
  return await response.json()
}

export async function findReceipt(ticket: string): Promise<Receipt | null> {
  const response = await request(`/api/cross/receipts/${encodeURIComponent(ticket)}`)
  if (response.status === 404) return null
  if (!response.ok) throw new Error('办理回执读取失败')
  return await response.json()
}

export async function listReceipts(
  params: { relic?: string; module?: string } = {},
): Promise<{ receipts: Receipt[]; total: number }> {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, value]) => Boolean(value)) as [string, string][],
  ).toString()
  const response = await request(`/api/cross/receipts?${query}`)
  if (!response.ok) throw new Error('办理回执读取失败')
  return await response.json()
}

/** 登记条件兼容结论：同一份结论同时回答归档口径和投保口径，并带出补核事项。 */
export async function getEligibility(relic: string): Promise<EligibilityResult> {
  const response = await request(`/api/cross/registry-eligibility/${encodeURIComponent(relic)}`)
  if (!response.ok) throw new Error('登记条件读取失败')
  return await response.json()
}

export async function listRechecks(relic?: string): Promise<{ items: RecheckItem[]; total: number }> {
  const query = relic ? `?relic=${encodeURIComponent(relic)}` : ''
  const response = await request(`/api/cross/rechecks${query}`)
  if (!response.ok) throw new Error('补核事项读取失败')
  return await response.json()
}

export async function runRecheck(
  relic: string,
  reason = '',
  operator = '',
): Promise<RecheckResult> {
  const response = await request('/api/cross/rechecks', {
    method: 'POST',
    body: JSON.stringify({ relic, reason, operator }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
