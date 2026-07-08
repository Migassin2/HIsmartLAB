"""
数据管道 · Data pipeline for the server-monitoring dashboard.

完整数据流 (complete data flow):

    原始 .dat 文件            SQLite 数据库                     可视化
    host_detail.dat  ┐   ┌─ host_detail / mod_detail (维度)
    mod_detail.dat   ├─► │   pref_tsar / disk_tsar (原始事实)  ──► Flask API ──► ECharts
    pref_tsar.dat    │   │   agg_hourly  (任务三A 小时汇总)
    disk_tsar.dat    ┘   └─ alarms       (阈值派生告警)

Steps:
  1. load  — 读取制表符分隔的 .dat 导入 staging 表 (host/mod/pref/disk)
  2. build — 执行 example_sql.sql: 时间解析 + 小时汇总(agg_hourly) + 派生告警
  3. verify— 复现作业样例查询 (任务二/三A/三B/三C) 并打印, 校验行数

用法:
    python data_pipeline.py --init      # 建库 + 导入 + 汇总 + 告警 (一次性全流程)
    python data_pipeline.py --verify    # 打印校验/样例查询结果
"""

import argparse
import csv
import os
import sqlite3

BASE = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE, "monitor.db")
SCHEMA_PATH = os.path.join(BASE, "schema.sql")
SQL_PATH = os.path.join(BASE, "example_sql.sql")
DATA_DIR = os.path.join(BASE, "data")

EXPECTED = {"host_detail": 20, "mod_detail": 55,
            "pref_tsar": 67200, "disk_tsar": 12000}


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _read_dat(name):
    """Tab-separated .dat with a header row -> list[dict]."""
    path = os.path.join(DATA_DIR, name)
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def load_staging(conn):
    """Step 1 — import the four .dat files into staging tables."""
    hosts = _read_dat("host_detail.dat")
    conn.executemany(
        "INSERT INTO host_detail (hostid,hostname,owner,model,idc,rack) VALUES (?,?,?,?,?,?)",
        [(h["hostid"], h["hostname"], h["owner"], h["model"],
          h["location1"], h["location2"]) for h in hosts],
    )

    mods = _read_dat("mod_detail.dat")
    conn.executemany(
        "INSERT INTO mod_detail (mod,type,desc,unit,tag) VALUES (?,?,?,?,?)",
        [(m["mod"], m["type"], m["desc"], m["unit"], m["tag"]) for m in mods],
    )

    for tbl, fname in (("pref_tsar", "pref_tsar.dat"), ("disk_tsar", "disk_tsar.dat")):
        rows = _read_dat(fname)
        conn.executemany(
            f"INSERT INTO {tbl} (ts,hostid,type,mod,value,tag) VALUES (?,?,?,?,?,?)",
            [(int(r["ts"]), r["hostid"], r["type"], r["mod"],
              float(r["value"]), r["tag"]) for r in rows],
        )
    conn.commit()


def build(conn):
    """Step 2 — run the SQL pipeline (parse + aggregate + derive alarms)."""
    with open(SQL_PATH, encoding="utf-8") as f:
        conn.executescript(f.read())   # INSERTs materialize agg_hourly + alarms
    conn.commit()


def init_db():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = connect()
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        conn.executescript(f.read())
    print("[1/3] 导入原始 .dat -> staging ...")
    load_staging(conn)
    print("[2/3] 执行 SQL 管道 (时间解析 + 小时汇总 + 派生告警) ...")
    build(conn)
    print("[3/3] 校验 ...")
    verify(conn)
    conn.close()
    print(f"\n✔ 数据库就绪: {DB_PATH}")


# ---------------------------------------------------------------------------
def _print_table(rows, cols, widths=None):
    widths = widths or [max(len(str(c)), 12) for c in cols]
    line = "  ".join(str(c).ljust(w) for c, w in zip(cols, widths))
    print(line)
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(str(r[c]).ljust(w) for c, w in zip(cols, widths)))


def verify(conn):
    # 行数校验
    print("\n【00 · 导入后行数校验】")
    for tbl, exp in EXPECTED.items():
        n = conn.execute(f"SELECT COUNT(*) c FROM {tbl}").fetchone()["c"]
        flag = "OK" if n == exp else f"!! expected {exp}"
        print(f"  {tbl:<14} 实际 {n:<8} {flag}")
    agg = conn.execute("SELECT COUNT(*) c FROM agg_hourly").fetchone()["c"]
    alm = conn.execute("SELECT COUNT(*) c FROM alarms").fetchone()["c"]
    print(f"  {'agg_hourly':<14} 汇总 {agg}")
    print(f"  {'alarms':<14} 派生 {alm}")

    # 任务三B 样例 (host001 cpu_usage 走势, 前6行)
    print("\n【任务三B · host001 cpu_usage 小时走势 (前6行)】")
    rows = conn.execute(
        """SELECT dt,hour,avg_value,max_value FROM agg_hourly
           WHERE hostid='host001' AND mod='cpu_usage' AND dt='2026-07-01'
           ORDER BY hour LIMIT 6""").fetchall()
    _print_table(rows, ["dt", "hour", "avg_value", "max_value"])

    # 任务三C 样例 (JOIN 维度, 前5行)
    print("\n【任务三C · JOIN 维度 中文可读 (前5行)】")
    rows = conn.execute(
        """SELECT h.idc AS idc_name, h.hostname, m.desc AS metric_desc,
                  m.unit, a.avg_value
           FROM agg_hourly a
           LEFT JOIN host_detail h ON h.hostid=a.hostid
           LEFT JOIN mod_detail  m ON m.mod=a.mod
           WHERE a.dt='2026-07-01' AND a.hour=0
           ORDER BY h.hostname, m.desc LIMIT 5""").fetchall()
    _print_table(rows, ["idc_name", "hostname", "metric_desc", "unit", "avg_value"],
                 [8, 26, 14, 6, 12])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--init", action="store_true", help="全流程建库")
    p.add_argument("--verify", action="store_true", help="打印校验/样例")
    args = p.parse_args()
    if args.init:
        init_db()
    elif args.verify:
        conn = connect(); verify(conn); conn.close()
    else:
        p.print_help()


if __name__ == "__main__":
    main()
