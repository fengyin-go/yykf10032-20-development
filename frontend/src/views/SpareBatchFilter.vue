<template>
  <section class="spare-panel" data-testid="spare-match-panel">
    <header class="panel-head">
      <div>
        <h3>适配批次筛选</h3>
        <p class="panel-desc">
          输入维修单 id，按设备与配件原规格检索可用替代批次；已停用或规格不符的批次不会出现在结果中。
        </p>
      </div>
      <button class="btn ghost" type="button" @click="collapsed = !collapsed">
        {{ collapsed ? '展开' : '收起' }}
      </button>
    </header>

    <template v-if="!collapsed">
      <form class="filter-bar" @submit.prevent="screen">
        <label class="filter-item">
          <span>维修单 id</span>
          <input v-model="form.repairOrderId" data-testid="match-order-id" placeholder="如 9" />
        </label>
        <label class="filter-item">
          <span>设备编号</span>
          <input v-model="form.equipment" data-testid="match-equipment" placeholder="如 M-7" />
        </label>
        <label class="filter-item">
          <span>原规格</span>
          <input v-model="form.spec" data-testid="match-spec" placeholder="如 6305" />
        </label>
        <label class="filter-item">
          <span>配件名称</span>
          <input v-model="form.name" data-testid="match-name" placeholder="如 6305轴承" />
        </label>
        <button class="btn primary" data-testid="screen-batches" type="submit">筛选适配批次</button>
      </form>

      <p v-if="panelMessage" class="panel-note" data-testid="match-message">{{ panelMessage }}</p>
      <p v-if="errorMessage" class="error-text" data-testid="match-error">{{ errorMessage }}</p>

      <div v-if="result" class="panel-meta">
        <span data-testid="match-order">维修单 {{ result.repair_order.id }} · {{ result.repair_order.维修班组 }}</span>
        <span data-testid="match-application">
          原申请：{{ result.application.配件名称 }} / {{ result.application.规格型号 }} ·
          {{ result.application.设备编号 }} · {{ result.application.办理状态 }}
        </span>
      </div>

      <table v-if="result" class="data-table compact-table">
        <thead>
          <tr>
            <th>批次号</th><th>配件名称</th><th>设备</th><th>规格</th><th>批次状态</th>
            <th>现有</th><th>已占用</th><th>可用</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="batch in result.items"
            :key="batch.id"
            :data-testid="`batch-row-${batch.id}`"
            :data-batch="batch.批次号"
            :data-available="batch.可用数量"
          >
            <td>{{ batch.批次号 }}</td>
            <td>{{ batch.配件名称 }}</td>
            <td>{{ batch.适用设备 }}</td>
            <td>{{ batch.规格型号 }}</td>
            <td>{{ batch.批次状态 }}</td>
            <td>{{ batch.现有数量 }}</td>
            <td>{{ batch.已占用数量 }}</td>
            <td>{{ batch.可用数量 }}</td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`select-batch-${batch.id}`"
                @click="select(batch)"
              >
                选定并生成凭据
              </button>
            </td>
          </tr>
          <tr v-if="!result.items.length">
            <td colspan="9" class="empty-state">没有符合设备与原规格的可用批次</td>
          </tr>
        </tbody>
      </table>

      <div v-if="credential" class="credential-box" data-testid="credential-box">
        <div>
          <span class="credential-label">选件凭据</span>
          <strong data-testid="credential-code">{{ credential.凭据号 }}</strong>
        </div>
        <div class="credential-detail">
          维修单 {{ credential.维修单 }} · {{ credential.配件名称 }} / {{ credential.规格型号 }} ·
          批次 {{ credential.批次号 }} · 状态 {{ credential.状态 }}
        </div>
        <div class="page-actions">
          <button class="btn" data-testid="hold-claim" type="button" @click="claim('hold')">
            确认留用
          </button>
          <button class="btn primary" data-testid="formal-claim" type="button" @click="claim('claim')">
            正式领用
          </button>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import {
  screenBatches,
  selectBatch,
  submitClaim,
  type BatchScreenResult,
  type ClaimMode,
  type SelectionCredential,
} from '@/api/spare-allocation'

const collapsed = ref(false)
const form = reactive({ repairOrderId: '', equipment: '', spec: '', name: '' })
const result = ref<BatchScreenResult | null>(null)
const credential = ref<SelectionCredential | null>(null)
const panelMessage = ref('')
const errorMessage = ref('')

function orderId(): number {
  const id = Number(form.repairOrderId)
  if (!Number.isInteger(id) || id <= 0) throw new Error('请先填写有效的维修单 id')
  return id
}

function filters() {
  return { equipment: form.equipment, spec: form.spec, name: form.name }
}

async function refresh() {
  result.value = await screenBatches(orderId(), filters())
  panelMessage.value = result.value.message
}

async function screen() {
  errorMessage.value = ''
  credential.value = null
  try {
    await refresh()
  } catch (error) {
    result.value = null
    errorMessage.value = error instanceof Error ? error.message : '筛选失败'
  }
}

async function select(batch: { id: number }) {
  errorMessage.value = ''
  try {
    const response = await selectBatch(orderId(), batch.id, filters())
    if (!response.ok || !response.entry) throw new Error(response.message)
    credential.value = response.entry
    panelMessage.value = response.message
    await refresh()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '生成凭据失败'
  }
}

async function claim(mode: ClaimMode) {
  if (!credential.value) return
  errorMessage.value = ''
  try {
    const response = await submitClaim(orderId(), credential.value.凭据号, mode)
    panelMessage.value = response.message
    if (!response.ok) {
      errorMessage.value = response.message
    }
    // 保留当前选件凭据，便于留用确认后继续办理正式领用。
    await refresh()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交失败'
  }
}
</script>

<style scoped>
.spare-panel {
  margin: 12px 0;
  padding: 12px 14px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.panel-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.panel-head h3 { margin: 0; font-size: 15px; }
.panel-desc { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
.panel-note { font-size: 12px; color: var(--brand); }
.panel-meta { display: flex; flex-wrap: wrap; gap: 16px; margin: 8px 0; font-size: 12px; color: var(--muted); }
.compact-table th, .compact-table td { padding: 6px 8px; }
.credential-box { margin-top: 10px; padding: 10px 12px; border: 1px dashed var(--brand); border-radius: 8px; }
.credential-label { color: var(--muted); font-size: 12px; margin-right: 8px; }
.credential-detail { margin: 6px 0 8px; font-size: 12px; color: var(--muted); }
</style>
