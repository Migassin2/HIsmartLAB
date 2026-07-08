# 服务器实时监控可视化大屏

一个用于服务器实时监控的数据可视化大屏, 完整演示 **数据流水线 → 数据库 → 可视化** 的闭环。
原始 `.dat` 数据经过 SQL 管道处理并 **持久化到数据库**, 再由 REST API 提供给
**ECharts** 渲染, 同时提供 **PC 大屏** 与 **移动端** 两套界面。

```
host_detail.dat  ┐        ┌─ host_detail / mod_detail   (维度表)
mod_detail.dat   ├─导入──►│   pref_tsar / disk_tsar      (原始事实表)
pref_tsar.dat    │        │   agg_hourly (任务三A 小时汇总, avg/max/min/cnt)   ──► Flask API ──► ECharts
disk_tsar.dat    ┘        └─ alarms      (按阈值扫描汇总数据派生的告警)
     (采集)          (SQL处理: 时间解析/聚合/JOIN)      (持久化到 SQLite)         (聚合)      (可视化)
```

## 数据说明 (真实作业数据)

- **20 台主机**, 分布于 5 个机房 (A/B/C/D/E 机房), 含负责人、机型、机柜等维度
- **性能指标 20 种** (CPU/内存/负载/网络/进程) + **磁盘指标 35 种** (sda–sde 的读写/util/await 等)
- 时间跨度 **2026-07-01 ~ 07-07**, 北京时间 (UTC+8) 逐小时采样
- 原始行数: `pref_tsar` 67,200 · `disk_tsar` 12,000 · `host_detail` 20 · `mod_detail` 55

> 时区: 原始时间戳为毫秒 UTC, 管道统一 `+8 hours` 转北京时间, 使 `host001 · 2026-07-01 00:00`
> 的 CPU 综合使用率结果 (43.87) 与作业样例完全一致。

## 看板内容

- **主机状态** — 在线/告警状态矩阵 (单击任意主机查看其 CPU 逐小时走势)
- **健康分** — 由 CPU/内存/磁盘加权得到的 0–100 集群健康分仪表盘
- **告警统计** — 按级别 (严重/重要/次要) 与分类 (CPU/内存/磁盘/网络/负载) 统计 + 实时滚动
- **资源使用** — 平均 CPU/内存/磁盘, CPU 与磁盘 I/O 利用率 TOP10
- **趋势** — 全集群 CPU / 内存使用率近 7 天逐小时走势
- **分布** — 各机房主机数量分布

界面每 30 秒自动刷新。

## 快速开始

```bash
cd server-monitor
bash run.sh
```

浏览器打开:
- PC 大屏 → http://localhost:8080
- 移动端 → http://localhost:8080/mobile.html

### 手动步骤 (等价于 run.sh)

```bash
pip install -r requirements.txt
cd backend
python3 data_pipeline.py --init     # 建库 + 导入 + 小时汇总 + 派生告警 (含校验输出)
python3 app.py                      # 启动 API 并托管前端, 端口 8080
```

`--init` 会打印行数校验与任务三B/三C 样例结果, 用于核对数据管道正确性:

```
host_detail 20  OK   mod_detail 55  OK   pref_tsar 67200 OK   disk_tsar 12000 OK
agg_hourly 79096     alarms 2717
```

## 目录结构

```
server-monitor/
├── run.sh                     # 一键安装 + 建库 + 启动
├── requirements.txt
├── backend/
│   ├── schema.sql             # 维度表 / 事实表 / 汇总表 / 告警表
│   ├── example_sql.sql        # SQL 管道: 任务二时间解析 + 任务三A/B/C + 派生告警
│   ├── data_pipeline.py       # 读取 .dat 导入 staging, 执行 SQL, 校验
│   ├── app.py                 # Flask REST API + 静态托管
│   ├── data/                  # 原始数据 (host/mod/pref/disk .dat)
│   └── monitor.db             # SQLite (由 --init 生成)
└── frontend/
    ├── index.html             # PC 大屏
    ├── mobile.html            # 移动端
    └── static/{css,js}
```

## 数据库表

| 表            | 说明                                                         |
|---------------|--------------------------------------------------------------|
| `host_detail` | 主机维度 (hostid, hostname, 负责人, 机型, 机房, 机柜)        |
| `mod_detail`  | 指标维度 (mod, 类型, 中文名, 单位)                           |
| `pref_tsar`   | 性能原始事实 (ts, hostid, mod, value)                        |
| `disk_tsar`   | 磁盘原始事实 (ts, hostid, mod, value)                        |
| `agg_hourly`  | **任务三A** 小时汇总: dt·hour·hostid·mod → avg/max/min/cnt   |
| `alarms`      | 扫描 `agg_hourly` 按阈值派生的告警事件                       |

## SQL 管道任务 (对应作业)

`example_sql.sql` 内含并可对照作业:

- **任务二 · 时间戳解析** — `ts(毫秒)` → `event_time / dt / hour / minute`, `value` 转数值
- **任务三A · 小时汇总** — `GROUP BY dt,hour,hostid,mod` 求 avg/max/min/样本数, 物化到 `agg_hourly`
- **任务三B · 单机走势** — host001 的 cpu_usage 逐小时走势
- **任务三C · 维度 JOIN** — 关联 `host_detail` + `mod_detail`, 输出中文/机房/单位可读结果
- **派生告警** — 对 CPU/磁盘util/负载/内存率/网络带宽按阈值生成告警

## API 接口

| 接口                          | 返回                                        |
|-------------------------------|---------------------------------------------|
| `GET /api/overview`           | KPI 概览 (数量/健康分/均值/告警数)          |
| `GET /api/hosts`              | 每台主机最新快照 (含机房/负责人/健康分)     |
| `GET /api/top/<cpu\|mem\|disk>` | 该资源 TOP10 主机                         |
| `GET /api/distribution/idc`   | 各机房主机数                                |
| `GET /api/alarms/stats`       | 告警按级别 / 按分类统计                     |
| `GET /api/alarms/recent`      | 最新告警事件                                |
| `GET /api/trend`              | 全集群 CPU/内存 逐小时走势                  |
| `GET /api/host_trend/<hostid>`| 单机 cpu_usage 走势 (任务三B 风格)          |

## 技术栈

- **后端**: Python + Flask, SQLite (标准库 `sqlite3`, 无需独立数据库服务)
- **前端**: ECharts 5 (CDN), 原生 JS, CSS Grid, 深色霓虹大屏风格
- **零构建**: 打开即用

## 可选扩展

- 将 SQLite 换成 MySQL/PostgreSQL: 表结构可移植, 仅需替换连接层
- 用真实采集 agent (或 Kafka 消费端) 替换 `.dat` 导入, 即可接入生产实时数据
- 可在空面板加入 Three.js 3D 机房/机柜可视化 (作业中的可选 3D 项)
