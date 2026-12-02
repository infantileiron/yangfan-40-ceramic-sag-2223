# 沉湾陶造·吊坯试烧罕见塌垂复验

按窑道拟合高挠度尾部并用独立托盘校验，按整托生成吊坯复验单。

沉湾陶造试制组 · 10 人，负责制品吊坯的模拟试烧和冷却后挠度检查。出窑后，试制员按窑道和托盘穴位扫描冷却吊坯的下垂量。高读数很少出现，班组需要判断哪些坯件可按常规排队、哪些情况要隔离整托复验。

- 只看常见读数的均值会忽略少量极端塌垂。
- 同一托盘的测点共享窑内条件，需按整托留出做验证。
- 仅给单件排序容易漏掉同托的其他穴位，重复搬运也会耽搁复验。

**上游** 上传固定测量规程下的挠度、穴位、托盘、窑道和用途记录。

**下游** 将隔离整托、优先复验和校验偏差的托盘派给试制复验与量测班。

## 业务接口

| 模块 | 接口 |
|---|---|
| 吊坯挠度记录 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 尾部风险验算 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 穴位挠度复验 | `GET /api/domain/sag-tray-dispatch/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 窑道托盘派单 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**广义 Pareto 超阈峰值模型与独立托盘尾部验证**

按窑道取历史拟合挠度的 80% 分位数 u，并用最大似然拟合 x−u>0 的广义 Pareto 尺度与形状，位置固定为 0。无条件尾概率是观察到的超阈频率乘以 Pareto 生存概率。阈值以下留空。用各模型的 12% 与 6% 尾概率反推两个独立截点，检查留出测点超过截点的频率，其单次 90% Wilson 区间须覆盖各自的模型目标；两个检验仅用作漂移筛查。任一失败先安排窑道复查。其余低于或等于复验概率线四分之一的坯件隔离整托，高于该值但未超过复验线的坯件优先复验。两组整托完全分开，Wilson 口径未估计托盘内相关性，也不验证更极端分位的外推精度。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 吊坯测次编号 | text |
| `lane` | 试烧窑道 | text |
| `tray` | 托盘编号 | text |
| `pocket` | 托盘穴位 | 1–80 |
| `stage` | 录入用途 | 历史拟合 / 独立校验 / 待复验 |
| `sag_mm` | 冷却下垂（mm） | 0–100 |

运行参数 `priority_probability` 默认 0.035，范围 0.005–0.06。尾概率越低越罕见。每个窑道均须先通过独立校验。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19529/healthz
```

API `http://127.0.0.1:19529`，OpenAPI 入口 `/docs`，数据库端口 `18029`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计 |

```bash
curl -fsS http://127.0.0.1:19529/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `沉湾_吊坯挠度试烧托盘_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 08:00 试制员导出沉湾_吊坯挠度试烧托盘_2026-11-29.csv。
2. 08:20 核对 D-02 和 D-05 各有 320 条拟合记录与 160 条独立校验记录。
3. 08:35 提交 3.5% 单点尾概率复验线。
4. 08:45 核对 D-02 的 SW-T201 极低尾概率和 SW-T202 优先复验。
5. 09:00 将 D-05 的 SW-T501 交量测班比对独立校验批偏差。
6. 09:20 复核员签发高优先级穴位并移交托盘清单。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接，`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
