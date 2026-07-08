#!/usr/bin/env bash
# One-command setup + launch for the server-monitoring dashboard.
set -e
cd "$(dirname "$0")"

python3 -m pip install -r requirements.txt

cd backend
# 清理可能残留的空数据库 / 日志文件
rm -f monitor.db-journal
[ -f monitor.db ] && [ ! -s monitor.db ] && rm -f monitor.db   # 删除0字节残留

# 若数据库缺失或未包含汇总表, 执行完整数据管道: 导入 .dat -> 小时汇总 -> 派生告警
CHECK='import sqlite3,sys; c=sqlite3.connect("monitor.db"); sys.exit(0 if c.execute("SELECT COUNT(*) FROM agg_hourly").fetchone()[0] else 1)'
if [ -s monitor.db ] && python3 -c "$CHECK" 2>/dev/null; then
  echo "检测到已就绪的数据库, 跳过初始化。"
else
  echo "初始化数据库 (导入 + 汇总 + 告警)..."
  python3 data_pipeline.py --init
fi

echo "大屏:   http://localhost:8080"
echo "移动端: http://localhost:8080/mobile.html"
python3 app.py
