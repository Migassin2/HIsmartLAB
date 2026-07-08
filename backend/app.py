"""
Flask API · 服务器监控看板

从数据管道产出的表 (agg_hourly / alarms / 维度表) 读取并聚合成看板所需 JSON。
同时托管前端静态文件, 一条命令即可运行: python app.py
"""

import os
import sqlite3
from collections import defaultdict

from flask import Flask, jsonify, send_from_directory

BASE = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE, "monitor.db")
FRONTEND_DIR = os.path.join(BASE, "..", "frontend")

app = Flask(__name__, static_folder=None)

# 派生指标权重 (健康分)
W_CPU, W_MEM, W_DISK = 0.40, 0.35, 0.25


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def latest_hour(conn):
    # 以性能指标(cpu_usage)的最新小时为“当前快照” —— 磁盘采样时间窗更宽, 不能用全局max
    r = conn.execute(
        "SELECT dt, hour FROM agg_hourly WHERE mod='cpu_usage' "
        "ORDER BY dt DESC, hour DESC LIMIT 1"
    ).fetchone()
    return (r["dt"], r["hour"]) if r else (None, None)


def snapshot(conn):
    """每台主机在最新小时的画像: cpu / 内存% / 磁盘util / 负载 / 健康分 / 状态。"""
    dt, hour = latest_hour(conn)
    hosts = {h["hostid"]: dict(h) for h in
             conn.execute("SELECT * FROM host_detail").fetchall()}

    # 最新小时的性能指标
    pref = conn.execute(
        "SELECT hostid, mod, avg_value FROM agg_hourly WHERE dt=? AND hour=?",
        (dt, hour)).fetchall()
    m = defaultdict(dict)
    for r in pref:
        m[r["hostid"]][r["mod"]] = r["avg_value"]

    # 磁盘 util 采样较稀疏 -> 取每台主机每个分区“最近可得”的 util, 再求平均
    # 用窗口函数取每 (hostid, mod) 最新一行, 避免相关子查询的 O(n^2) 扫描
    disk = conn.execute("""
        WITH ranked AS (
            SELECT hostid, mod, avg_value,
                   ROW_NUMBER() OVER (
                       PARTITION BY hostid, mod ORDER BY dt DESC, hour DESC) AS rn
            FROM agg_hourly WHERE mod LIKE 'sd%_util')
        SELECT hostid, AVG(avg_value) AS util
        FROM ranked WHERE rn = 1 GROUP BY hostid""").fetchall()
    disk_util = {r["hostid"]: r["util"] for r in disk}

    out = []
    for hid, h in hosts.items():
        v = m.get(hid, {})
        cpu = v.get("cpu_usage", 0)
        mem_used, mem_free = v.get("mem_used", 0), v.get("mem_free", 0)
        mem_pct = 100 * mem_used / (mem_used + mem_free) if (mem_used + mem_free) else 0
        du = disk_util.get(hid, 0)
        load5 = v.get("load5", 0)
        health = max(0, min(100, 100 - (W_CPU * cpu + W_MEM * mem_pct + W_DISK * du)))

        if health < 40 or cpu >= 78 or mem_pct >= 90 or du >= 95:
            status = "offline" if health < 30 else "warning"
        else:
            status = "online"

        out.append({
            "hostid": hid, "hostname": h["hostname"], "idc": h["idc"],
            "owner": h["owner"], "model": h["model"], "rack": h["rack"],
            "cpu": round(cpu, 1), "mem": round(mem_pct, 1), "disk": round(du, 1),
            "load5": round(load5, 1),
            "net_in": round(v.get("net_in", 0), 1),
            "net_out": round(v.get("net_out", 0), 1),
            "health": round(health, 1), "status": status,
        })
    out.sort(key=lambda x: x["hostid"])
    return out, dt, hour


# --- API ---------------------------------------------------------------------

@app.route("/api/overview")
def overview():
    conn = db()
    snap, dt, hour = snapshot(conn)
    total = len(snap)
    online = sum(1 for s in snap if s["status"] == "online")
    warning = sum(1 for s in snap if s["status"] == "warning")
    offline = sum(1 for s in snap if s["status"] == "offline")
    avg = lambda k: round(sum(s[k] for s in snap) / total, 1) if total else 0
    alarms = conn.execute("SELECT COUNT(*) c FROM alarms").fetchone()["c"]
    crit = conn.execute(
        "SELECT COUNT(*) c FROM alarms WHERE level='critical'").fetchone()["c"]
    conn.close()
    return jsonify({
        "total": total, "online": online, "warning": warning, "offline": offline,
        "avg_health": avg("health"), "avg_cpu": avg("cpu"),
        "avg_mem": avg("mem"), "avg_disk": avg("disk"),
        "alarms": alarms, "alarms_critical": crit,
        "snapshot": f"{dt} {hour:02d}:00" if dt else "-",
    })


@app.route("/api/hosts")
def hosts():
    conn = db()
    snap, _, _ = snapshot(conn)
    conn.close()
    return jsonify(snap)


@app.route("/api/top/<metric>")
def top(metric):
    key = {"cpu": "cpu", "mem": "mem", "disk": "disk"}.get(metric)
    if not key:
        return jsonify({"error": "invalid metric"}), 400
    conn = db()
    snap, _, _ = snapshot(conn)
    conn.close()
    ranked = sorted(snap, key=lambda s: s[key], reverse=True)[:10]
    return jsonify([{"hostname": s["hostid"], "full": s["hostname"],
                     "value": s[key]} for s in ranked])


@app.route("/api/distribution/idc")
def distribution_idc():
    conn = db()
    rows = conn.execute(
        "SELECT idc AS name, COUNT(*) AS value FROM host_detail GROUP BY idc ORDER BY idc"
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/alarms/stats")
def alarm_stats():
    conn = db()
    lvl = conn.execute(
        "SELECT level name, COUNT(*) value FROM alarms GROUP BY level").fetchall()
    cat = conn.execute(
        "SELECT category name, COUNT(*) value FROM alarms GROUP BY category "
        "ORDER BY value DESC").fetchall()
    conn.close()
    return jsonify({"by_level": [dict(r) for r in lvl],
                    "by_category": [dict(r) for r in cat]})


@app.route("/api/alarms/recent")
def recent_alarms():
    conn = db()
    rows = conn.execute("""
        SELECT a.ts_label, a.level, a.category, a.message, h.hostname
        FROM alarms a LEFT JOIN host_detail h ON h.hostid = a.hostid
        ORDER BY a.dt DESC, a.hour DESC, a.level LIMIT 25""").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/trend")
def trend():
    """全集群平均 CPU / 内存使用率 的逐小时走势 (任务三A 之上再按时间聚合)。"""
    conn = db()
    cpu = conn.execute(
        "SELECT dt, hour, AVG(avg_value) v FROM agg_hourly "
        "WHERE mod='cpu_usage' GROUP BY dt, hour ORDER BY dt, hour").fetchall()
    # 内存%: 需 mem_used / (mem_used+mem_free), 按小时先跨主机求和
    mu = conn.execute(
        "SELECT dt, hour, SUM(avg_value) s FROM agg_hourly "
        "WHERE mod='mem_used' GROUP BY dt, hour").fetchall()
    mf = conn.execute(
        "SELECT dt, hour, SUM(avg_value) s FROM agg_hourly "
        "WHERE mod='mem_free' GROUP BY dt, hour").fetchall()
    conn.close()
    used = {(r["dt"], r["hour"]): r["s"] for r in mu}
    free = {(r["dt"], r["hour"]): r["s"] for r in mf}
    ts, cpu_s, mem_s = [], [], []
    for r in cpu:
        k = (r["dt"], r["hour"])
        ts.append(f'{r["dt"][5:]} {r["hour"]:02d}:00')
        cpu_s.append(round(r["v"], 1))
        u, fr = used.get(k, 0), free.get(k, 0)
        mem_s.append(round(100 * u / (u + fr), 1) if (u + fr) else 0)
    return jsonify({"ts": ts, "cpu": cpu_s, "memory": mem_s})


@app.route("/api/host_trend/<hostid>")
def host_trend(hostid):
    """任务三B 风格: 单台主机 cpu_usage 的逐小时走势。"""
    conn = db()
    rows = conn.execute(
        "SELECT dt, hour, avg_value FROM agg_hourly "
        "WHERE hostid=? AND mod='cpu_usage' ORDER BY dt, hour", (hostid,)).fetchall()
    conn.close()
    return jsonify({
        "ts": [f'{r["dt"][5:]} {r["hour"]:02d}' for r in rows],
        "cpu": [r["avg_value"] for r in rows],
    })


# --- 静态前端 ----------------------------------------------------------------

@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(FRONTEND_DIR, path)


if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        print("未找到数据库, 请先运行: python data_pipeline.py --init")
    app.run(host="0.0.0.0", port=8080, debug=True)
