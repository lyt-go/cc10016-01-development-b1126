<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <template v-if="meta.key === 'migration_track'">
              <button
                class="link"
                type="button"
                :data-testid="`evidence-${row.id}`"
                @click="showEvidence(row)"
              >
                证据视图
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`verify-${row.id}`"
                @click="submitVerify(row)"
              >
                提交验证
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`history-${row.id}`"
                @click="showHistory(row)"
              >
                验证历史
              </button>
            </template>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <section v-if="evidence" class="panel" data-testid="evidence-panel">
      <h3>证据视图：{{ evidence.追踪个体 }}（按定位批次核定疑点）</h3>
      <p>
        路线状态：{{ evidence.路线状态 }}；已验证距离：{{ evidence.已验证距离 }} 公里
      </p>
      <article v-for="segment in evidence.片段" :key="segment.片段" class="panel-block">
        <h4>
          {{ segment.片段 }}（{{ segment.时段 }}）
          <span class="tag">{{ segment.具备证据 ? '具备证据' : '缺证据' }}</span>
        </h4>
        <p>定位批次：{{ segment.批次.join('、') || '—' }}；片段距离：{{ segment.片段距离 }} 公里</p>
        <table class="data-table">
          <thead>
            <tr><th>记录ID</th><th>记录时间</th><th>经纬度</th><th>定位批次</th><th>数据来源</th><th>佐证标记</th></tr>
          </thead>
          <tbody>
            <tr v-for="record in segment.记录" :key="record.id">
              <td>{{ record.id }}</td>
              <td>{{ record['记录时间'] }}</td>
              <td>{{ record['经纬度'] }}</td>
              <td>{{ record['定位批次'] }}</td>
              <td>{{ record['数据来源'] }}</td>
              <td>{{ record['佐证标记'] || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </article>
      <p v-if="evidence.断点.length">
        断点：
        <span v-for="gap in evidence.断点" :key="gap.断点时段" class="tag warn">
          {{ gap.断点时段 }}（缺{{ gap.缺点数 }}点）
        </span>
      </p>
      <p v-if="evidence.排除记录.length">
        排除记录（不拼入本路线）：
        <span v-for="item in evidence.排除记录" :key="item.id" class="tag">
          #{{ item.id }} {{ item['记录时间'] }}（{{ item.原因 }}）
        </span>
      </p>
      <p v-if="evidence.处置单.length">
        关联处置单：
        <span v-for="order in evidence.处置单" :key="order.处置单号" class="tag">
          {{ order.处置单号 }}（{{ order.status }}）
        </span>
      </p>
    </section>

    <section v-if="receipt" class="panel" data-testid="verify-receipt">
      <h3>验证回执：{{ receipt.追踪个体 }}</h3>
      <p>
        本次签认距离：<strong>{{ receipt.本次签认距离 }} 公里</strong>
        （{{ receipt.本次签认片段.join('、') || '无新签认片段' }}）；
        累计已验证：{{ receipt.累计已验证距离 }} 公里
      </p>
      <p>可继续办理范围：{{ receipt.可继续办理范围 }}</p>
      <p>接下来该补：{{ receipt.接下来该补 }}</p>
      <table class="data-table">
        <thead>
          <tr><th>候选片段</th><th>时段</th><th>定位批次</th><th>片段距离</th><th>本次签认</th><th>说明</th></tr>
        </thead>
        <tbody>
          <tr v-for="segment in receipt.候选片段" :key="segment.片段">
            <td>{{ segment.片段 }}</td>
            <td>{{ segment.时段 }}</td>
            <td>{{ segment.批次.join('、') }}</td>
            <td>{{ segment.片段距离 }} 公里</td>
            <td>{{ segment.本次签认 ? `是（${segment.本次签认距离} 公里）` : '否' }}</td>
            <td>{{ segment.说明 }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="receipt.待补断点.length">
        待补断点：
        <span v-for="gap in receipt.待补断点" :key="gap.断点时段" class="tag warn">
          {{ gap.断点时段 }}（缺{{ gap.缺点数 }}点，{{ gap.补采状态 }}）
        </span>
        <span v-if="receipt.上传中补采点">；上传中补采点：{{ receipt.上传中补采点 }}</span>
      </p>
      <p v-if="receipt.重复证据忽略">重复证据忽略：{{ receipt.重复证据忽略 }} 份（不增加已验证距离）</p>
    </section>

    <section v-if="history" class="panel" data-testid="history-panel">
      <h3>验证历史：{{ history.追踪个体 }}（查证用）</h3>
      <p>累计已验证距离：{{ history.累计已验证距离 }} 公里</p>
      <article v-for="entry in history.历史" :key="entry.序号" class="panel-block">
        <h4>
          第{{ entry.序号 }}次验证（{{ entry.时间 }}，{{ entry.操作人 }}）
          签认 {{ entry.本次签认距离 }} 公里
        </h4>
        <table class="data-table">
          <thead>
            <tr><th>记录ID</th><th>记录时间</th><th>经纬度</th><th>定位批次</th><th>佐证标记</th></tr>
          </thead>
          <tbody>
            <tr v-for="record in entry.采用记录" :key="record.id">
              <td>{{ record.id }}</td>
              <td>{{ record['记录时间'] }}</td>
              <td>{{ record['经纬度'] }}</td>
              <td>{{ record['定位批次'] }}</td>
              <td>{{ record['佐证标记'] || '—' }}</td>
            </tr>
            <tr v-if="!entry.采用记录.length">
              <td colspan="5" class="empty-state">本次无新签认记录（重复证据忽略 {{ entry.重复证据忽略 }} 份）</td>
            </tr>
          </tbody>
        </table>
      </article>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchTrackEvidence,
  fetchTrackVerificationHistory,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  verifyTrack,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const evidence = ref<any>(null)
const receipt = ref<any>(null)
const history = ref<any>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  const params: Record<string, string> = {}
  for (const spec of meta.actionParams?.[action] ?? []) {
    const value = window.prompt(spec.label, spec.default ?? '')
    if (value === null) return
    params[spec.name] = value
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action, params)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function showEvidence(row: EntryRow) {
  errorMessage.value = ''
  receipt.value = null
  history.value = null
  try {
    evidence.value = await fetchTrackEvidence(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '证据视图读取失败'
  }
}

async function submitVerify(row: EntryRow) {
  errorMessage.value = ''
  const orderNo = window.prompt('处置单号（留空自动匹配最新已受理处置单）', '')
  if (orderNo === null) return
  const operator = window.prompt('研究员姓名', '')
  if (operator === null) return
  try {
    receipt.value = await verifyTrack(Number(row.id), {
      order_no: orderNo || undefined,
      operator,
      role: '研究员',
    })
    evidence.value = null
    history.value = null
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '验证提交失败'
  }
}

async function showHistory(row: EntryRow) {
  errorMessage.value = ''
  evidence.value = null
  receipt.value = null
  try {
    history.value = await fetchTrackVerificationHistory(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '验证历史读取失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
