import { request } from './client'
import type { ActionResult } from '@/data/types'

/** 适配批次候选：只包含设备与规格匹配、且仍有可用数量的批次。 */
export type SpareBatchCandidate = {
  id: number
  配件编号: string
  配件名称: string
  适用设备: string
  规格型号: string
  批次号: string
  批次状态: string
  现有数量: number
  已占用数量: number
  已出库数量: number
  可用数量: number
  存放位置: string
  占用工单: string | number
}

export type BatchScreenResult = {
  repair_order: { id: number; 维修班组: string; 维修人员: string }
  application: {
    设备编号: string
    配件名称: string
    规格型号: string
    申请数量: number
    办理状态: string
  }
  items: SpareBatchCandidate[]
  total: number
  message: string
}

export type SelectionCredential = {
  id: number
  凭据号: string
  维修单: number
  维修单号: string
  维修班组: string
  设备编号: string
  配件名称: string
  规格型号: string
  配件编号: string
  批次号: string
  可用数量: number
  选件数量: number
  状态: string
}

export type PartClaim = {
  id: number
  申领单号: string
  维修单: number
  维修单号: string
  维修班组: string
  设备编号: string
  配件名称: string
  规格型号: string
  配件编号: string
  批次号: string
  数量: number
  办理方式: string
  办理状态: string
  选件凭据: string
  备注说明: string
  分配结果?: string
  后续处理?: string
  批次剩余可用?: number
  批次现有数量?: number
}

export type ClaimMode = 'hold' | 'claim'

export async function screenBatches(
  repairOrderId: number,
  filters: { equipment?: string; spec?: string; name?: string } = {},
): Promise<BatchScreenResult> {
  const query = new URLSearchParams({ repair_order_id: String(repairOrderId) })
  for (const [key, value] of Object.entries(filters)) {
    if (value) query.set(key, value)
  }
  const response = await request(`/api/spare_part/batches?${query.toString()}`)
  if (!response.ok) throw new Error('适配批次筛选失败')
  return await response.json()
}

export async function selectBatch(
  repairOrderId: number,
  partId: number,
  filters: { equipment?: string; spec?: string; name?: string } = {},
): Promise<ActionResult & { entry: SelectionCredential | null }> {
  const response = await request('/api/spare_part/batches/select', {
    method: 'POST',
    body: JSON.stringify({
      repair_order_id: repairOrderId,
      part_id: partId,
      ...filters,
    }),
  })
  return await response.json()
}

export async function listOrderSelections(repairOrderId: number): Promise<SelectionCredential[]> {
  const response = await request(`/api/repair_order/${repairOrderId}/spare-selections`)
  if (!response.ok) throw new Error('选件凭据读取失败')
  return await response.json()
}

export async function submitClaim(
  repairOrderId: number,
  credentialId: string,
  mode: ClaimMode,
  options: { partId?: number; quantity?: number } = {},
): Promise<ActionResult & { entry: PartClaim | null }> {
  const response = await request(`/api/repair_order/${repairOrderId}/spare-claims`, {
    method: 'POST',
    body: JSON.stringify({
      credential_id: credentialId,
      mode,
      part_id: options.partId,
      quantity: options.quantity,
    }),
  })
  return await response.json()
}

export async function listOrderClaims(repairOrderId: number): Promise<PartClaim[]> {
  const response = await request(`/api/repair_order/${repairOrderId}/spare-claims`)
  if (!response.ok) throw new Error('申领记录读取失败')
  return await response.json()
}

export async function listClaims(state?: string): Promise<PartClaim[]> {
  const query = state ? `?status=${encodeURIComponent(state)}` : ''
  const response = await request(`/api/part-claim${query}`)
  if (!response.ok) throw new Error('申领列表读取失败')
  return await response.json()
}

export async function getClaim(claimId: number): Promise<PartClaim> {
  const response = await request(`/api/part-claim/${claimId}`)
  if (!response.ok) throw new Error('申领详情读取失败')
  return await response.json()
}

export async function releaseClaim(claimId: number): Promise<ActionResult & { entry: PartClaim | null }> {
  const response = await request(`/api/part-claim/${claimId}/release`, { method: 'POST' })
  return await response.json()
}

export async function updateApplication(
  repairOrderId: number,
  credentialId: string,
  values: { name?: string; spec?: string; quantity?: number; partId?: number },
): Promise<ActionResult> {
  const response = await request(`/api/repair_order/${repairOrderId}/spare-application`, {
    method: 'PATCH',
    body: JSON.stringify({
      credential_id: credentialId,
      name: values.name,
      spec: values.spec,
      quantity: values.quantity,
      part_id: values.partId,
    }),
  })
  return await response.json()
}
