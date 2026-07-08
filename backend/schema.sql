-- ============================================================================
-- 服务器实时监控 · 数据库结构 (SQLite)
-- Staging (原始导入) -> 时间解析 -> 小时汇总 -> 维度JOIN -> 派生告警
-- ============================================================================

-- ---- 维度表 (dimension) --------------------------------------------------
DROP TABLE IF EXISTS host_detail;
CREATE TABLE host_detail (
    hostid    TEXT PRIMARY KEY,
    hostname  TEXT,
    owner     TEXT,          -- 负责人
    model     TEXT,          -- 机型
    idc       TEXT,          -- 机房 (location1)
    rack      TEXT           -- 机柜 (location2)
);

DROP TABLE IF EXISTS mod_detail;
CREATE TABLE mod_detail (
    mod   TEXT PRIMARY KEY,
    type  TEXT,              -- pref / disk
    desc  TEXT,              -- 中文指标名
    unit  TEXT,              -- 单位
    tag   TEXT
);

-- ---- 事实表 · 原始导入 (staging fact) ------------------------------------
DROP TABLE IF EXISTS pref_tsar;
CREATE TABLE pref_tsar (
    ts      INTEGER,         -- 毫秒时间戳
    hostid  TEXT,
    type    TEXT,
    mod     TEXT,
    value   REAL,
    tag     TEXT
);

DROP TABLE IF EXISTS disk_tsar;
CREATE TABLE disk_tsar (
    ts      INTEGER,
    hostid  TEXT,
    type    TEXT,
    mod     TEXT,
    value   REAL,
    tag     TEXT
);

-- ---- 任务三A · 小时汇总 (物化) --------------------------------------------
-- GROUP BY dt, hour, hostid, mod  ->  avg / max / min / 样本数
DROP TABLE IF EXISTS agg_hourly;
CREATE TABLE agg_hourly (
    dt          TEXT,
    hour        INTEGER,
    hostid      TEXT,
    mod         TEXT,
    avg_value   REAL,
    max_value   REAL,
    min_value   REAL,
    sample_cnt  INTEGER
);
CREATE INDEX idx_agg_host_mod ON agg_hourly(hostid, mod);
CREATE INDEX idx_agg_dt_hour  ON agg_hourly(dt, hour);

-- ---- 派生告警 (从阈值扫描汇总数据得到) -----------------------------------
DROP TABLE IF EXISTS alarms;
CREATE TABLE alarms (
    dt        TEXT,
    hour      INTEGER,
    ts_label  TEXT,          -- "MM-DD HH:00" 便于展示
    hostid    TEXT,
    level     TEXT,          -- critical / major / minor / info
    category  TEXT,          -- CPU / 内存 / 磁盘 / 网络 / 负载
    metric    TEXT,          -- 触发指标 mod
    value     REAL,
    message   TEXT
);
CREATE INDEX idx_alarms_dt ON alarms(dt, hour);
