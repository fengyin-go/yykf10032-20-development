<template>
  <section class="order-panel" data-testid="order-spare-panel">
    <header class="panel-head">
      <div>
        <h3>维修单配件申领</h3>
        <p class="panel-desc">
          维修派单凭选件凭据申请实际配件；已占用的批次不会给后一张工单重复出库。
        </p>
      </div>
      <button class="btn ghost" type="button" @click="collapsed = !collapsed">
        {{ collapsed ? '展开' : '收起' }}
      </button>
    </header>

    <template v-if="!collapsed">
      <form class="filter-bar" @submit.prevent="load">
        <label class="filter-item">
          <span>维修单 id</span>
          <input v-model="repairOrderId" data-testid="order-id" placeholder="如 9" />
        </label>
        <label class="filter-item">
          <span>选件凭据</span>
          <input v-model="credentialId" data-testid="order-credential" placeholder="选件后自动带出，可手填" />
        </label>
        <label class="filter-item">
          <span>办理方式</span>
          <select v-model="mode" data-testid="order-mode">
            <option value="hold">确认留用</option>
            <option value="claim">正式领用</option>
          </select>
        </label>
        <label class="filter-item">
          <span>数量</span>
          <input v-model="quantity" data-testid="order-quantity" placeholder="默认按申请数量" />
        </label>
        <button class="btn primary" data-testid="load-order" type="submit">读取本单申领</button>
        <button class="btn" data-testid="submit-order-claim" type="button" @click="submit">
          提交办理
        </button>
      </form>

      <p v-if="message" class="panel-note" data-testid="order-message">{{ message }}</p>
      <p v-if="errorMessage" class="error-text" data-testid="order-error">{{ errorMessage }}</p>

      <div v-if="selections.length" class="selection-list">
        <span class="selection-title">本单选件凭据</span>
        <button
          v-for="selection in selections"
          :key="selection.id"
          class="credential-chip"
          type="button"
          :data-testid="`use-credential-${selection.凭据号}`"
          @click="credentialId = selection.凭据号"
        >
          {{ selection.凭据号 }} · {{ selection.批次号 }} · {{ selection.状态 }}
        </button>
      </div>

      <table class="data-table compact-table">
        <thead>
          <tr>
            <th>申领单号</th><th>批次</th><th>数量</th><th>办理方式</th><th>办理状态</th><th>说明</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="claim in claims"
            :key="claim.id"
            :data-testid="`order-claim-${claim.id}`"
            :data-claim-state="claim.办理状态"
          >
            <td>{{ claim.申领单号 }}</td>
            <td>{{ claim.批次号 }}</td>
            <td>{{ claim.数量 }}</td>
            <td>{{ claim.办理方式 }}</td>
            <td>{{ claim.办理状态 }}</td>
            <td>{{ claim.备注说明 }}</td>
          </tr>
          <tr v-if="!claims.length">
            <td colspan="6" class="empty-state">这张维修单还没有申领记录</td>
          </tr>
        </tbody>
      </table>
    </template>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import {
  listOrderClaims,
  listOrderSelections,
  submitClaim,
  type ClaimMode,
  type PartClaim,
  type SelectionCredential,
} from '@/api/spare-allocation'

const collapsed = ref(false)
const repairOrderId = ref('')
const credentialId = ref('')
const mode = ref<ClaimMode>('hold')
const quantity = ref('')
const claims = ref<PartClaim[]>([])
const selections = ref<SelectionCredential[]>([])
const message = ref('')
const errorMessage = ref('')

async function submit() {
  errorMessage.value = ''
  try {
    const id = Number(repairOrderId.value)
    if (!Number.isInteger(id) || id <= 0) throw new Error('请先填写有效的维修单 id')
    if (!credentialId.value.trim()) throw new Error('请先选择或填写本单的选件凭据')
    const parsedQuantity = quantity.value.trim() ? Number(quantity.value) : undefined
    const response = await submitClaim(id, credentialId.value.trim(), mode.value, {
      quantity: Number.isFinite(parsedQuantity) ? parsedQuantity : undefined,
    })
    message.value = response.message
    if (!response.ok) errorMessage.value = response.message
    await load()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交失败'
  }
}

async function load() {
  errorMessage.value = ''
  try {
    const id = Number(repairOrderId.value)
    if (!Number.isInteger(id) || id <= 0) throw new Error('请先填写有效的维修单 id')
    claims.value = await listOrderClaims(id)
    selections.value = await listOrderSelections(id)
    if (!credentialId.value && selections.value.length) {
      credentialId.value = selections.value[0].凭据号
    }
    message.value = `维修单 ${id} 共 ${claims.value.length} 条申领记录`
  } catch (error) {
    claims.value = []
    selections.value = []
    errorMessage.value = error instanceof Error ? error.message : '维修单申领读取失败'
  }
}

defineExpose({ load, credentialId, repairOrderId })
</script>

<style scoped>
.order-panel {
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
.compact-table th, .compact-table td { padding: 6px 8px; }
.selection-list { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0; }
.selection-title { font-size: 12px; color: var(--muted); }
.credential-chip {
  border: 1px solid var(--border);
  background: #f8fafc;
  border-radius: 12px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
</style>
