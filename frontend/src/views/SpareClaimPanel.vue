<template>
  <section class="claim-panel" data-testid="claim-detail-panel">
    <header class="panel-head">
      <div>
        <h3>配件申领详情</h3>
        <p class="panel-desc">
          核对哪件配件已分给维修单、哪项仍在等待释放，并可在原单继续换领符合规格的批次。
        </p>
      </div>
      <button class="btn ghost" type="button" @click="collapsed = !collapsed">
        {{ collapsed ? '展开' : '收起' }}
      </button>
    </header>

    <template v-if="!collapsed">
      <form class="filter-bar" @submit.prevent="load">
        <label class="filter-item">
          <span>维修单 id（可选）</span>
          <input v-model="repairOrderId" data-testid="claim-order-id" placeholder="如 9" />
        </label>
        <button class="btn primary" data-testid="load-claims" type="submit">查看申领</button>
      </form>

      <p v-if="message" class="panel-note" data-testid="claim-message">{{ message }}</p>
      <p v-if="errorMessage" class="error-text" data-testid="claim-error">{{ errorMessage }}</p>

      <table class="data-table compact-table">
        <thead>
          <tr>
            <th>申领单号</th><th>维修单</th><th>班组</th><th>批次</th><th>数量</th>
            <th>办理方式</th><th>办理状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="claim in claims"
            :key="claim.id"
            :data-testid="`claim-row-${claim.id}`"
            :data-claim-state="claim.办理状态"
          >
            <td>{{ claim.申领单号 }}</td>
            <td>{{ claim.维修单 }}</td>
            <td>{{ claim.维修班组 }}</td>
            <td>{{ claim.批次号 }}</td>
            <td>{{ claim.数量 }}</td>
            <td>{{ claim.办理方式 }}</td>
            <td>{{ claim.办理状态 }}</td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`claim-detail-${claim.id}`"
                @click="openDetail(claim.id)"
              >
                详情
              </button>
              <button
                v-if="claim.办理状态 !== '已出库' && claim.办理状态 !== '已释放'"
                class="link"
                type="button"
                :data-testid="`release-claim-${claim.id}`"
                @click="release(claim.id)"
              >
                释放
              </button>
            </td>
          </tr>
          <tr v-if="!claims.length">
            <td colspan="8" class="empty-state">暂无申领记录</td>
          </tr>
        </tbody>
      </table>

      <div v-if="detail" class="detail-box" data-testid="claim-detail">
        <h4>{{ detail.申领单号 }} · {{ detail.办理状态 }}</h4>
        <dl class="detail-grid">
          <dt>维修单</dt><dd>{{ detail.维修单 }}（{{ detail.维修班组 }}）</dd>
          <dt>配件</dt><dd>{{ detail.配件名称 }} / {{ detail.规格型号 }}</dd>
          <dt>批次</dt><dd>{{ detail.批次号 }}</dd>
          <dt>分配结果</dt><dd data-testid="claim-allocation">{{ detail.分配结果 }}</dd>
          <dt>后续处理</dt><dd data-testid="claim-next-step">{{ detail.后续处理 }}</dd>
          <dt>批次剩余可用</dt><dd>{{ detail.批次剩余可用 }}</dd>
          <dt>说明</dt><dd>{{ detail.备注说明 }}</dd>
        </dl>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import {
  getClaim,
  listClaims,
  listOrderClaims,
  releaseClaim,
  type PartClaim,
} from '@/api/spare-allocation'

const collapsed = ref(false)
const repairOrderId = ref('')
const claims = ref<PartClaim[]>([])
const detail = ref<PartClaim | null>(null)
const message = ref('')
const errorMessage = ref('')

async function load() {
  errorMessage.value = ''
  detail.value = null
  try {
    const id = repairOrderId.value.trim()
    claims.value = id ? await listOrderClaims(Number(id)) : await listClaims()
    message.value = `共 ${claims.value.length} 条申领记录`
  } catch (error) {
    claims.value = []
    errorMessage.value = error instanceof Error ? error.message : '申领记录读取失败'
  }
}

async function openDetail(claimId: number) {
  errorMessage.value = ''
  try {
    detail.value = await getClaim(claimId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '申领详情读取失败'
  }
}

async function release(claimId: number) {
  errorMessage.value = ''
  try {
    const response = await releaseClaim(claimId)
    message.value = response.message
    if (!response.ok) errorMessage.value = response.message
    await load()
    await openDetail(claimId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '释放失败'
  }
}
</script>

<style scoped>
.claim-panel {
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
.detail-box { margin-top: 10px; padding: 10px 12px; border: 1px dashed var(--border); border-radius: 8px; }
.detail-box h4 { margin: 0 0 8px; font-size: 14px; }
.detail-grid { display: grid; grid-template-columns: 110px 1fr; gap: 6px 12px; margin: 0; }
.detail-grid dt { font-size: 12px; color: var(--muted); }
.detail-grid dd { margin: 0; font-size: 13px; }
</style>
