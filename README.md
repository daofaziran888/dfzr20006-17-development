# 矿山安全监察管理平台

安监员、矿长和技术专家组共同管理矿山登记、井下巡检与隐患整改，确保每一座矿山从开工到闭坑全程合规运行。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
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
| 矿山登记 | `mine_register` | 矿山 | 矿山名称、开采矿种、设计产能 |
| 证照管理 | `license_mgr` | 许可证 | 证照类型、发证机关、有效期至 |
| 井巷设计 | `shaft_plan` | 巷道方案 | 巷道类型、断面尺寸、支护方式 |
| 通风系统 | `ventilation` | 通风方案 | 风量设计、风机型号、风路长度 |
| 瓦斯监测 | `gas_monitor` | 监测记录 | 监测位置、瓦斯浓度、一氧化碳 |
| 巡检计划 | `inspect_plan` | 巡检任务 | 巡检区域、巡检项目、计划日期 |
| 巡检记录 | `inspect_log` | 检查结果 | 检查点位、检查项目、检查结论 |
| 隐患整改 | `hazard_rectify` | 隐患单 | 隐患描述、风险等级、整改措施 |
| 整改验收 | `rectify_verify` | 验收记录 | 对应隐患、验收日期、验收结论 |
| 应急预案 | `emergency_plan` | 预案方案 | 预案类型、响应等级、指挥架构 |
| 演练记录 | `drill_record` | 演练活动 | 演练日期、参演人数、演练科目 |
| 演练占用清单 | `drill_occupancy` | 演练场次 | 科目、时段、分矿回执、考勤 |
| 设备检测 | `equip_inspect` | 检测记录 | 设备名称、检测标准、检测结果 |
| 班前会管理 | `foreman_shift` | 班前记录 | 当班班次、出勤人数、作业面 |
| 事故上报 | `accident_log` | 事故记录 | 事故类型、发生时间、伤亡人数 |
| 安全培训 | `training_safe` | 培训记录 | 培训主题、培训讲师、参训人次 |
| 环境影响 | `env_impact` | 环评记录 | 影响因子、监测频率、达标状况 |
| 闭坑审查 | `closure_audit` | 闭坑方案 | 闭坑范围、回填方案、复垦面积 |
| 物资供应 | `supply_chain` | 物资申请 | 物资名称、规格型号、申请数量 |

## 演练占用清单

应急预案核定后，由演练占用清单承接“从同一份已审核预案批排演练科目”：

- **新增清单**：可多选科目，只保留当前预案覆盖的矿山与科目；随后批量确认，为每个科目生成可领取场次。
- **领取场次**：各矿按“本矿必演科目 + 可用时段”领取。共用科目（如通信联络）多矿同上一场，但每矿单独领取、单独核销。
- **同矿同时段互斥**：同一矿在同一时段最多实际参加一项，即使另一项是共演；后到请求返回 `SLOT_CONFLICT`。
- **部分失败与续排**：批排逐条办理，失败项进入未安排清单，可续排；已开演的分矿回执（`started_receipts`）不会被续排删除或改写。
- **名册后确认**：乙矿名册可在甲矿已接批次之后确认，再 `join` 同一场联络演练。
- **核销与补训**：演练记录 `consume` 消费占用清单核销实际执行，共用科目按矿分别核对参演人员；缺席人员同步生成安全培训待办，培训员按演练记录中的实际矿与科目安排补训。

接口统一挂载在 `/api/drill-occupancy/` 下，工作流表存放在 store 的辅助命名空间，不改变 18 个业务模块的统计口径。前端入口为 `/drill_occupancy`。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，负责各模块的业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
