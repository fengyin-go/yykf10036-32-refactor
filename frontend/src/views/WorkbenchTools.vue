<template>
  <section v-if="wanted" class="workspace-tools" :data-module="moduleKey" data-testid="workspace-tools">
    <header class="tools-head">
      <div>
        <h3>{{ panelTitle }}</h3>
        <p class="page-desc">{{ panelDesc }}</p>
      </div>
      <div class="page-actions">
        <label class="filter-item">
          <span>关联文物</span>
          <input
            v-model="relicInput"
            data-testid="eligibility-relic"
            placeholder="按文物名称核验登记条件"
            @keyup.enter="loadEligibility"
          />
        </label>
        <button class="btn" data-testid="eligibility-query" type="button" @click="loadEligibility">
          核验登记条件
        </button>
        <button class="btn ghost" data-testid="reload-receipts" type="button" @click="reloadReceipts">
          刷新办理回执
        </button>
      </div>
    </header>

    <!-- 登记条件兼容结论：同一份结论同时回答归档口径与投保口径 -->
    <section v-if="eligibility" class="tools-block" data-testid="eligibility-result">
      <p class="tools-summary">
        文物「{{ eligibility.relic }}」当前阶段：{{ stageText(eligibility.observed_stages) }}
      </p>
      <div class="tools-grid">
        <article
          v-for="key in (['archive_doc', 'insurance'] as const)"
          :key="key"
          class="tools-card"
          :data-module="key"
          :data-testid="`eligibility-${key}`"
          :data-eligible="String(eligibility.modules[key].eligible)"
        >
          <strong>{{ eligibility.modules[key].module_label }}（影响：{{ eligibility.modules[key].affects }}）</strong>
          <span class="badge" :class="eligibility.modules[key].eligible ? 'badge-ok' : 'badge-bad'">
            {{ eligibility.modules[key].eligible ? '可办理' : '不可办理' }}
          </span>
          <p class="tools-note">{{ eligibility.modules[key].reason }}</p>
          <p class="tools-note">
            口径：{{ eligibility.modules[key].requirement_label }}；动作：{{ eligibility.modules[key].action }}
          </p>
          <RouterLink
            v-if="!eligibility.modules[key].eligible"
            class="link"
            to="/relic_registry"
            :data-testid="`goto-registry-${key}`"
          >
            去文物登记补核（影响：{{ eligibility.modules[key].affects }}）
          </RouterLink>
        </article>
      </div>
    </section>

    <!-- 文物登记页：接续补核事项并标明影响投保还是归档 -->
    <section v-if="isRegistry" class="tools-block" data-testid="recheck-list">
      <h4>待补核事项</h4>
      <table class="tools-table">
        <thead>
          <tr><th>文物</th><th>影响</th><th>在途办理</th><th>当前说明</th><th>补核</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in rechecks" :key="item.relic" :data-testid="`recheck-${item.relic}`">
            <td>{{ item.relic }}</td>
            <td>
              <span v-for="affects in item.affects" :key="affects" class="badge badge-warn">
                影响{{ affects }}
              </span>
            </td>
            <td>
              <span v-for="receipt in item.receipts" :key="receipt.ticket" class="tools-note">
                {{ receipt.module_label }}·{{ receipt.action }}（{{ receipt.status }}，{{ receipt.resolution }}）
              </span>
            </td>
            <td class="tools-note">{{ item.receipts[0]?.next_step || '—' }}</td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`recheck-submit-${item.relic}`"
                @click="submitRecheck(item.relic)"
              >
                补核恢复
              </button>
            </td>
          </tr>
          <tr v-if="!rechecks.length">
            <td colspan="5" class="empty-state">暂无待补核事项</td>
          </tr>
        </tbody>
      </table>
      <p v-if="statusMessage" class="tools-note" data-testid="tools-message">{{ statusMessage }}</p>
    </section>

    <!-- 两处工作台：恢复一次未收到结果的办理 -->
    <section v-if="!isRegistry" class="tools-block" data-testid="receipt-recovery">
      <h4>未收到结果的办理</h4>
      <p class="page-desc">
        页面重开后会先按本地留底的 ticket 查证：已经落库的直接显示结果，查不到的原样重试。
      </p>
      <table class="tools-table" data-testid="pending-actions">
        <thead>
          <tr><th>回执编号</th><th>对象</th><th>查证结果</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr
            v-for="pending in pending"
            :key="pending.ticket"
            :data-testid="`pending-${pending.ticket}`"
          >
            <td>{{ pending.ticket }}</td>
            <td>{{ pending.entryLabel }} / {{ pending.action }}</td>
            <td>
              <span v-if="pending.probe" class="badge" :class="pending.probe.effective ? 'badge-ok' : 'badge-bad'">
                {{ pending.probe.status }}
              </span>
              <span v-else class="tools-note">结果未知</span>
              <span v-if="pending.probe?.action_no" class="tools-note">
                阶段 {{ pending.probe.stage || '—' }} / 编号 {{ pending.probe.action_no }}
              </span>
            </td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`recover-${pending.ticket}`"
                :disabled="busy"
                @click="recoverPending(pending)"
              >
                提交并查证
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`dismiss-${pending.ticket}`"
                @click="dismissPending(pending.ticket)"
              >
                已知悉
              </button>
            </td>
          </tr>
          <tr v-if="!pending.length">
            <td colspan="4" class="empty-state">没有遗留的办理</td>
          </tr>
        </tbody>
      </table>
      <p v-if="statusMessage" class="tools-note" data-testid="tools-message">{{ statusMessage }}</p>
    </section>

    <section v-if="!isRegistry" class="tools-block" data-testid="receipt-recovery-log">
      <h4>最近办理回执</h4>
      <p class="page-desc">
        断线后不必重猜：按回执核对哪笔真的办成，以及引用的真实登记阶段和动作编号。
      </p>
      <table class="tools-table">
        <thead>
          <tr>
            <th>回执编号</th><th>对象</th><th>结果</th><th>登记阶段</th><th>动作编号</th><th>说明</th><th>重试</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="receipt in receipts"
            :key="receipt.ticket"
            :data-testid="`receipt-${receipt.ticket}`"
            :data-status="receipt.status"
            :data-effective="String(receipt.effective)"
          >
            <td>{{ receipt.ticket }}</td>
            <td>{{ receipt.relic }} / {{ receipt.action }}</td>
            <td>
              <span :class="receipt.effective ? 'badge badge-ok' : 'badge badge-bad'">
                {{ receipt.status }}
              </span>
              <span v-if="receipt.resolution" class="badge badge-warn">{{ receipt.resolution }}</span>
            </td>
            <td>{{ receipt.stage || '—' }}</td>
            <td>{{ receipt.action_no || '—' }}</td>
            <td class="tools-note">
              {{ receipt.message }}
              <span v-if="receipt.conflict">
                （冲突：{{ receipt.conflict.type }}，注销前阶段：{{ receipt.conflict.previous_stage || '未标注' }}）
              </span>
              <span v-if="receipt.next_step"><br />{{ receipt.next_step }}</span>
            </td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`retry-${receipt.ticket}`"
                :disabled="busy"
                @click="retryReceipt(receipt)"
              >
                {{ receipt.status === '已办成' ? '按原回执复核' : '断线重试' }}
              </button>
            </td>
          </tr>
          <tr v-if="!receipts.length">
            <td colspan="7" class="empty-state">暂无办理回执</td>
          </tr>
        </tbody>
      </table>
      <p v-if="statusMessage" class="tools-note" data-testid="tools-message">{{ statusMessage }}</p>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  clearPendingAction,
  findReceipt,
  getEligibility,
  getReceipt,
  listReceipts,
  listRechecks,
  loadPendingActions,
  runAction,
  runRecheck,
} from '@/api/backend-service'
import type { EligibilityResult, PendingAction, Receipt, RecheckItem } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const emit = defineEmits<{ (event: 'changed'): void }>()

const relationalModules = ['archive_doc', 'insurance']
const isRegistry = computed(() => props.moduleKey === 'relic_registry')
const wanted = computed(() => isRegistry.value || relationalModules.includes(props.moduleKey))

const panelTitle = computed(() =>
  isRegistry.value ? '登记条件兼容与补核' : '断线恢复与登记条件核验',
)
const panelDesc = computed(() =>
  isRegistry.value
    ? '注销之后先看这里：补核恢复登记阶段，回写档案归档与保险登记的待办。'
    : '先核验这笔文物还能不能办理；断线后用回执确认上一次到底有没有办成。',
)

const relicInput = ref('')
const eligibility = ref<EligibilityResult | null>(null)
const rechecks = ref<RecheckItem[]>([])
const receipts = ref<Receipt[]>([])
const pending = ref<(PendingAction & { probe: Receipt | null })[]>([])
const statusMessage = ref('')
const busy = ref(false)

function stageText(stages: string[]): string {
  return stages.length ? stages.join('、') : '无登记记录'
}

async function loadEligibility() {
  const relic = relicInput.value.trim()
  if (!relic) {
    statusMessage.value = '请先填写关联文物名称'
    return
  }
  busy.value = true
  statusMessage.value = ''
  try {
    eligibility.value = await getEligibility(relic)
    if (isRegistry.value) await reloadRechecks()
  } catch (error) {
    statusMessage.value = error instanceof Error ? error.message : '登记条件读取失败'
  } finally {
    busy.value = false
  }
}

async function reloadRechecks() {
  try {
    const payload = await listRechecks(relicInput.value.trim() || undefined)
    rechecks.value = payload.items
  } catch (error) {
    statusMessage.value = error instanceof Error ? error.message : '补核事项读取失败'
  }
}

async function reloadReceipts() {
  if (isRegistry.value) return
  try {
    const payload = await listReceipts({ module: props.moduleKey })
    receipts.value = payload.receipts as Receipt[]
  } catch (error) {
    statusMessage.value = error instanceof Error ? error.message : '办理回执读取失败'
  }
}

/** 页面重开：本地留底的未决办理先逐条向后端查证，查得到就直接展示结果。 */
async function restorePending() {
  if (isRegistry.value) {
    pending.value = []
    return
  }
  const rows = loadPendingActions().filter((row) => row.module === props.moduleKey)
  const restored: (PendingAction & { probe: Receipt | null })[] = []
  for (const row of rows) {
    let probe: Receipt | null = null
    try {
      probe = await findReceipt(row.ticket)
    } catch {
      probe = null
    }
    restored.push({ ...row, probe })
  }
  pending.value = restored
}

async function recoverPending(item: PendingAction & { probe: Receipt | null }) {
  busy.value = true
  statusMessage.value = ''
  try {
    const result = await runAction(item.module, item.entryId, item.action, item.ticket)
    if (!result.receipt) throw new Error(result.message)
    const resolved = result.receipt
    pending.value = pending.value.map((row) =>
      row.ticket === item.ticket ? { ...row, probe: resolved } : row,
    )
    statusMessage.value = resolved.effective
      ? `回执 ${resolved.ticket} 已办成：阶段 ${resolved.stage || '—'}，动作编号 ${resolved.action_no || '—'}`
      : `回执 ${resolved.ticket} 未办成：${result.message}`
    // 服务端已给出定论（办成或明确拒绝），本地留底可以清掉；断线才保留。
    clearPendingAction(item.ticket)
    await reloadReceipts()
    emit('changed')
  } catch (error) {
    // 仍然连不上：保留本地留底，下次重开继续查证。
    statusMessage.value = error instanceof Error ? error.message : '查证失败，请稍后重试'
  } finally {
    busy.value = false
  }
}

function dismissPending(ticket: string) {
  clearPendingAction(ticket)
  pending.value = pending.value.filter((row) => row.ticket !== ticket)
}

async function submitRecheck(relic: string) {
  busy.value = true
  statusMessage.value = ''
  try {
    const result = await runRecheck(relic, '注销更正后补核', '文物主管')
    statusMessage.value = result.message
    relicInput.value = relic
    await loadEligibility()
    await reloadRechecks()
    emit('changed')
  } catch (error) {
    statusMessage.value = error instanceof Error ? error.message : '补核失败'
  } finally {
    busy.value = false
  }
}

async function retryReceipt(receipt: Receipt) {
  busy.value = true
  statusMessage.value = ''
  try {
    if (receipt.status === '已办成') {
      // 已办成不重办：只按 ticket 复核一次，确认引用的登记阶段与动作编号。
      const fresh = await getReceipt(receipt.ticket)
      statusMessage.value = `回执 ${fresh.ticket} 已办成：阶段 ${fresh.stage || '—'}，动作编号 ${fresh.action_no || '—'}`
      return
    }
    // 未办成沿用原 ticket 断线重试，服务端幂等，不会重复落库。
    const result = await runAction(receipt.module, receipt.entry_id, receipt.action, receipt.ticket)
    if (!result.receipt) throw new Error(result.message)
    statusMessage.value = result.receipt.effective
      ? `回执 ${result.receipt.ticket} 已办成：阶段 ${result.receipt.stage || '—'}，动作编号 ${result.receipt.action_no || '—'}`
      : `回执 ${result.receipt.ticket} 未办成：${result.message}`
    await reloadReceipts()
    emit('changed')
  } catch (error) {
    statusMessage.value = error instanceof Error ? error.message : '重试失败'
  } finally {
    busy.value = false
  }
}

async function refresh() {
  if (isRegistry.value) {
    await reloadRechecks()
  } else {
    await reloadReceipts()
    await restorePending()
  }
}

onMounted(refresh)
watch(() => props.moduleKey, refresh)
</script>
