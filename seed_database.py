import sqlite3
from pathlib import Path

ROOT = Path(__file__).parent
DB = ROOT / "database" / "yuxiao.db"
SCHEMA = ROOT / "schema.sql"

DB.parent.mkdir(exist_ok=True)
if DB.exists():
    raise SystemExit('数据库已存在，保留原有数据。重新演示请使用已有数据库或另建副本。')

conn = sqlite3.connect(DB)
conn.executescript(SCHEMA.read_text(encoding="utf-8"))
conn.executemany(
    "INSERT INTO ponds VALUES (?,?,?,?,?,?,?,?,?,?,?)",
    [
        (1, "A01", "南美白对虾", 18, 5000, "30-40头/斤", "2026-10-03", "可出塘", 26.5, 8.2, "抽样估算，实际出塘量需复核"),
        (2, "B02", "南美白对虾", 15, 3200, "30-40头/斤", "2026-10-04", "待确认", 25.8, 8.0, "待养殖户确认出塘条件"),
        (3, "C03", "南美白对虾", 12, 2600, "40-50头/斤", "2026-10-02", "可出塘", 26.1, 8.3, "适合小规格订单"),
    ],
)
conn.executemany(
    "INSERT INTO buyers VALUES (?,?,?,?,?)",
    [
        (1, "海鲜批发商A", "张先生", "上海浦东", "接受分塘供货，要求规格稳定"),
        (2, "餐饮供应商B", "李女士", "上海杨浦", "需当日送达"),
        (3, "加工厂C", "王经理", "江苏昆山", "可接受40-50头/斤"),
    ],
)
conn.executemany(
    "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
    [
        (1, "ORD-20261001-01", 1, "南美白对虾", "30-40头/斤", 8000, 19.5, "2026-10-03", "部分匹配", "同批次规格尽量一致", 2100, "演示订单"),
        (2, "ORD-20261001-02", 2, "南美白对虾", "30-40头/斤", 1800, 20.2, "2026-10-04", "待匹配", "保温箱运输", 900, "演示订单"),
        (3, "ORD-20261001-03", 3, "南美白对虾", "40-50头/斤", 2000, 16.8, "2026-10-02", "待匹配", "普通冰鲜包装", 1200, "演示订单"),
    ],
)
conn.execute("INSERT INTO allocations (order_id, pond_id, allocated_kg) VALUES (1,1,5000)")
conn.executemany(
    "INSERT INTO configurable_rules (rule_key,rule_name,rule_value,source_status,source_note,enabled) VALUES (?,?,?,?,?,?)",
    [
        ("size_reference", "规格参考区间", "25-60头/斤", "待核验", "来自材料灰色标注，尚未补充标准或行业出处", 0),
        ("stop_aeration", "出塘前停增氧时长", "48小时", "待核验", "来自材料灰色标注，需按养殖条件及专业意见确认", 0),
        ("water_level", "出塘前降水位", "约60cm", "待核验", "来自材料灰色标注，适用条件未明确", 0),
        ("packing_transport", "包装与运输费用", "按实际报价录入", "待核验", "材料中的具体金额不足以作为通用规则", 0),
    ],
)
conn.execute("INSERT INTO exception_logs (order_id,pond_id,type,description,status) VALUES (1,1,'供货缺口','订单需求8000斤，当前已确认分配5000斤。','待处理')")
conn.commit()
conn.close()
print(DB)
