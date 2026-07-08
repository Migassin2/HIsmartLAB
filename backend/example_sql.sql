-- ============================================================================
--  服务器监控数据管道 · SQL 任务脚本 (SQLite)
--  数据流:  原始 .dat 导入 staging  ->  时间解析  ->  小时汇总  ->  维度JOIN
--           ->  派生告警  ->  提供给可视化
--
--  说明: 本脚本由 data_pipeline.py 执行。其中 INSERT 语句会把结果“物化”到
--        agg_hourly / alarms 表；SELECT 演示语句对应作业任务二 / 三B / 三C。
-- ============================================================================


-- ---- 任务二 · 时间戳解析 (disk_tsar 前10行, value转数值 + ts拆成4列) --------
-- 对应作业: ts(毫秒) -> event_time / dt / hour / minute
-- 注: 数据为北京时间(UTC+8), 故统一加 '+8 hours' 使 dt/hour 与作业样例一致
SELECT
    ts,
    hostid,
    mod,
    CAST(value AS REAL)                                                AS value_num,
    datetime(ts/1000, 'unixepoch', '+8 hours')                         AS event_time,
    date(ts/1000, 'unixepoch', '+8 hours')                             AS dt,
    CAST(strftime('%H', ts/1000, 'unixepoch', '+8 hours') AS INTEGER)  AS hour,
    CAST(strftime('%M', ts/1000, 'unixepoch', '+8 hours') AS INTEGER)  AS minute
FROM disk_tsar
ORDER BY ts, hostid
LIMIT 10;


-- ---- 任务三A · 全主机 × 全指标 × 每小时汇总 (物化到 agg_hourly) -------------
-- GROUP BY dt, hour, hostid, mod  ->  avg / max / min / 样本数
-- 合并 pref_tsar 与 disk_tsar 两张事实表
INSERT INTO agg_hourly (dt, hour, hostid, mod, avg_value, max_value, min_value, sample_cnt)
SELECT
    date(ts/1000, 'unixepoch', '+8 hours')                            AS dt,
    CAST(strftime('%H', ts/1000, 'unixepoch', '+8 hours') AS INTEGER) AS hour,
    hostid,
    mod,
    ROUND(AVG(value), 2)  AS avg_value,
    ROUND(MAX(value), 2)  AS max_value,
    ROUND(MIN(value), 2)  AS min_value,
    COUNT(*)              AS sample_cnt
FROM (
    SELECT ts, hostid, mod, value FROM pref_tsar
    UNION ALL
    SELECT ts, hostid, mod, value FROM disk_tsar
)
GROUP BY 1, 2, 3, 4;


-- ---- 任务三B · host001 的 cpu_usage 小时走势 (演示: 2026-07-01 全天24点) -----
SELECT dt, hour, avg_value, max_value
FROM agg_hourly
WHERE hostid = 'host001' AND mod = 'cpu_usage' AND dt = '2026-07-01'
ORDER BY dt, hour;


-- ---- 任务三C · JOIN 主机+指标维度 (中文/机房/单位, 直接可读) -----------------
SELECT
    a.dt, a.hour,
    h.idc          AS idc_name,
    h.hostname,
    m.desc         AS metric_desc,
    m.unit,
    a.sample_cnt,
    a.avg_value
FROM agg_hourly a
LEFT JOIN host_detail h ON h.hostid = a.hostid
LEFT JOIN mod_detail  m ON m.mod    = a.mod
WHERE a.dt = '2026-07-01' AND a.hour = 0
ORDER BY h.hostname, m.desc
LIMIT 30;


-- ---- 派生告警 · 扫描小时汇总, 按阈值生成告警事件 ---------------------------
-- CPU 综合使用率
INSERT INTO alarms (dt, hour, ts_label, hostid, level, category, metric, value, message)
SELECT dt, hour, substr(dt,6)||' '||printf('%02d',hour)||':00', hostid,
       CASE WHEN avg_value>=75 THEN 'critical'
            WHEN avg_value>=68 THEN 'major' ELSE 'minor' END,
       'CPU', mod, avg_value, 'CPU综合使用率偏高 '||avg_value||'%'
FROM agg_hourly WHERE mod='cpu_usage' AND avg_value>=60;

-- 磁盘 I/O 利用率 (任意分区 util)
INSERT INTO alarms (dt, hour, ts_label, hostid, level, category, metric, value, message)
SELECT dt, hour, substr(dt,6)||' '||printf('%02d',hour)||':00', hostid,
       CASE WHEN avg_value>=95 THEN 'critical'
            WHEN avg_value>=90 THEN 'major' ELSE 'minor' END,
       '磁盘', mod, avg_value, mod||' 磁盘利用率 '||avg_value||'%'
FROM agg_hourly WHERE mod LIKE 'sd%_util' AND avg_value>=85;

-- 系统负载 (load5)
INSERT INTO alarms (dt, hour, ts_label, hostid, level, category, metric, value, message)
SELECT dt, hour, substr(dt,6)||' '||printf('%02d',hour)||':00', hostid,
       CASE WHEN avg_value>=30 THEN 'major' ELSE 'minor' END,
       '负载', mod, avg_value, '5分钟平均负载偏高 '||avg_value
FROM agg_hourly WHERE mod='load5' AND avg_value>=26;

-- 内存使用率 (mem_used / (mem_used+mem_free)) —— 需自连接
INSERT INTO alarms (dt, hour, ts_label, hostid, level, category, metric, value, message)
SELECT u.dt, u.hour, substr(u.dt,6)||' '||printf('%02d',u.hour)||':00', u.hostid,
       CASE WHEN pct>=90 THEN 'critical' WHEN pct>=80 THEN 'major' ELSE 'minor' END,
       '内存', 'mem_used', ROUND(pct,1), '内存使用率 '||ROUND(pct,1)||'%'
FROM (
    SELECT u.dt, u.hour, u.hostid,
           100.0*u.avg_value/(u.avg_value+f.avg_value) AS pct
    FROM agg_hourly u
    JOIN agg_hourly f
      ON f.dt=u.dt AND f.hour=u.hour AND f.hostid=u.hostid AND f.mod='mem_free'
    WHERE u.mod='mem_used'
) u
WHERE pct>=75;

-- 网络带宽饱和 (net_in / net_out)
INSERT INTO alarms (dt, hour, ts_label, hostid, level, category, metric, value, message)
SELECT dt, hour, substr(dt,6)||' '||printf('%02d',hour)||':00', hostid,
       'minor', '网络', mod, avg_value, mod||' 带宽接近饱和 '||avg_value||'MB/s'
FROM agg_hourly WHERE mod IN ('net_in','net_out') AND avg_value>=950;
