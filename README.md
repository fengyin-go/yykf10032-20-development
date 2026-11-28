# 设备运维协作台

巡检员、设备主管和维修班组协同制定巡检计划、记录巡检结果、上报设备故障并跟踪维修进度。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 设备台账 | `equipment` | 设备 | 设备编号、设备名称、规格型号 |
| 巡检计划 | `patrol_plan` | 计划单 | 巡检区域、巡检周期、负责班组 |
| 巡检任务 | `patrol_task` | 任务单 | 关联计划、巡检设备、任务日期 |
| 巡检记录 | `check_result` | 巡检记录 | 关联任务、巡检项目、检查结果 |
| 故障上报 | `fault_report` | 故障单 | 故障设备、故障现象、发现时间 |
| 维修派单 | `repair_order` | 维修单 | 关联故障、维修班组、维修人员 |
| 配件管理 | `spare_part` | 配件 | 配件编号、配件名称、适用设备、规格型号、批次号 |
| 巡检路线 | `patrol_route` | 路线 | 路线名称、覆盖区域、巡检点位 |
| 仪表抄录 | `meter_reading` | 抄表单 | 仪表编号、安装位置、上次读数 |
| 设备校准 | `calibration` | 校准单 | 设备编号、校准项目、标准值 |
| 安全检查 | `safety_check` | 检查单 | 检查区域、检查项目、检查结果 |
| 能耗分析 | `energy_usage` | 能耗记录 | 设备编号、用电度数、用气立方 |
| 加班管理 | `overtime_work` | 加班单 | 申请人、加班事由、加班日期 |
| 工具借用 | `tools_borrow` | 借用单 | 工具名称、工具编号、借用人员 |
| 外委修理 | `external_repair` | 委外单 | 委外设备、故障描述、委外厂商 |
| 巡检标准 | `check_standard` | 标准单 | 标准名称、适用设备、检查项目 |
| 值班日志 | `patrol_log` | 日志 | 值班日期、值班人员、本班事项 |
| 人员培训 | `training` | 培训记录 | 培训主题、培训对象、培训日期 |
| 设备调拨 | `equip_transfer` | 调拨单 | 设备编号、调出部门、调入部门 |
| 保养记录 | `maintain_record` | 保养单 | 设备编号、保养类型、保养内容 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块在 `backend/app/services/<模块>.py` 中维护领域逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 配件适配批次

配件管理页新增「适配批次筛选」入口：输入维修单 id，按设备编号与配件原规格
检索可用替代批次。已停用、设备不符或规格不符的批次不会进入候选。

- `GET /api/spare_part/batches?repair_order_id=9` 筛选适配批次。
- `POST /api/spare_part/batches/select` 选定批次并生成「选件凭据」。
- `POST /api/repair_order/{id}/spare-claims` 凭选件凭据提交 `hold`（留用确认）
  或 `claim`（正式领用）。
- `GET /api/part-claim/{claim_id}` 查看申领详情：配件分给了哪张维修单、
  哪项仍在等待释放。
- `POST /api/part-claim/{claim_id}/release` 释放留用/待释放记录。
- `PATCH /api/repair_order/{id}/spare-application` 凭本单选件凭据修改配件申请，
  使用其他工单的凭据会被拒绝。

同一批次只剩一件配件时，两个班组可各自持有选件凭据；正式领用优先于留用确认，
并发提交由同一把锁串行判定，只有一方真正出库，另一方进入「待释放」且不会被
重复出库。没抢到的一班可释放后在原单重新筛选并换领其他合规格批次。
