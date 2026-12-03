import csv
import io
import json
import os
import math
import re
import hashlib
import sqlite3
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).parent
DB = ROOT / "database" / "yuxiao.db"

class DatabaseConnection(sqlite3.Connection):
    def __exit__(self,*args):
        try: return super().__exit__(*args)
        finally: self.close()

def connect():
    conn = sqlite3.connect(DB, factory=DatabaseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY, action TEXT, detail TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    return conn

def list_rows(query, parameters=()):
    with connect() as conn:
        return [dict(row) for row in conn.execute(query, parameters)]

def json_response(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)

def overview():
    ponds = list_rows("SELECT * FROM ponds ORDER BY code")
    orders = list_rows("""
        SELECT o.*, b.name buyer_name,
          COALESCE((SELECT SUM(allocated_kg) FROM allocations a WHERE a.order_id=o.id), 0) allocated_kg
        FROM orders o JOIN buyers b ON b.id=o.buyer_id ORDER BY delivery_date, o.id
    """)
    exceptions = list_rows("""
        SELECT e.*, o.order_no, p.code pond_code
        FROM exception_logs e LEFT JOIN orders o ON o.id=e.order_id
        LEFT JOIN ponds p ON p.id=e.pond_id ORDER BY e.id DESC
    """)
    used = {r['pond_id']: r['amount'] for r in list_rows('SELECT pond_id,SUM(allocated_kg) amount FROM allocations GROUP BY pond_id')}
    for p in ponds:
        p['allocated_jin'] = used.get(p['id'], 0)
        p['remaining_jin'] = max(0, p['available_kg'] - p['allocated_jin'])
    for o in orders:
        o['gap_jin'] = max(0, o['required_kg'] - o['allocated_kg'])
        o['sales_estimate'] = round(o['allocated_kg'] * o['quoted_price'], 2)
        o['after_transport'] = round(o['sales_estimate'] - (o['transport_cost'] if o['allocated_kg'] else 0), 2)
    return {"ponds": ponds, "orders": orders,
            "rules": list_rows("SELECT * FROM configurable_rules ORDER BY id"),
            "exceptions": exceptions,
            "allocations": list_rows('SELECT a.*,p.code pond_code,o.order_no FROM allocations a JOIN ponds p ON p.id=a.pond_id JOIN orders o ON o.id=a.order_id'),
            "audit": list_rows('SELECT * FROM audit_logs ORDER BY id DESC LIMIT 30'),
            "unit": '斤', "analysis_mode": '本地规则推理与证据检索'}

def state_hash():
    state = {t: list_rows('SELECT * FROM '+t+' ORDER BY id') for t in ('ponds','orders','allocations')}
    return hashlib.sha256(json.dumps(state,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def validate(data, pond=False):
    numeric = ('available_kg',) if pond else ('required_kg','quoted_price','transport_cost')
    for key in numeric:
        number = float(data.get(key) or 0)
        if not math.isfinite(number) or number < 0 or (key in ('available_kg','required_kg') and number <= 0):
            raise ValueError('数量必须大于零，价格和费用必须为非负有限数值。')
    datetime.strptime(str(data.get('harvest_date' if pond else 'delivery_date','')), '%Y-%m-%d')
    if not re.fullmatch(r'\d+\s*-\s*\d+头/斤', str(data.get('size_range',''))):
        raise ValueError('规格请按区间填写，例如 30-40头/斤。')
    lo, hi = map(int, re.findall(r'\d+', data['size_range']))
    if lo <= 0 or hi < lo: raise ValueError('规格区间必须为正数且上限不小于下限。')
    data['size_range'] = f'{lo}-{hi}头/斤'
    if pond:
        if data.get('readiness') not in ('待确认','可出塘','暂缓'): raise ValueError('塘口状态无效。')
        for key in ('temperature_c','salinity_ppt'):
            if data.get(key) not in (None,'') and not math.isfinite(float(data[key])): raise ValueError('水温和盐度必须为有限数值。')
    for key in ('code','species','order_no','buyer_name','notes','packing_requirement'):
        if len(str(data.get(key,''))) > 500: raise ValueError('单个输入字段过长。')

def audit(conn, action, detail):
    conn.execute('INSERT INTO audit_logs(action,detail) VALUES (?,?)',(action,detail))

def match_plan():
    """Create an explainable, non-persistent proposal based on confirmed pond data."""
    with connect() as conn:
        ponds = conn.execute("SELECT * FROM ponds WHERE readiness='可出塘' ORDER BY harvest_date, code").fetchall()
        orders = conn.execute("""
            SELECT o.*, COALESCE((SELECT SUM(allocated_kg) FROM allocations a WHERE a.order_id=o.id),0) prior_allocated
            FROM orders o WHERE status IN ('待匹配','部分匹配') ORDER BY delivery_date, id
        """).fetchall()
        already_used = {row["pond_id"]: row["amount"] for row in conn.execute("SELECT pond_id, SUM(allocated_kg) amount FROM allocations GROUP BY pond_id")}
        plan = []
        for order in orders:
            remaining_need = max(0, order["required_kg"] - order["prior_allocated"])
            original_need = remaining_need
            parts = []
            excluded = []
            for pond in ponds:
                available = max(0, pond["available_kg"] - already_used.get(pond["id"], 0))
                if remaining_need <= 0 or available <= 0:
                    continue
                if pond["species"] != order["species"] or pond["size_range"] != order["size_range"]:
                    excluded.append(pond['code']+'：品种或规格不一致')
                    continue
                if pond["harvest_date"] > order["delivery_date"]:
                    excluded.append(pond['code']+'：计划出塘晚于交付日期')
                    continue
                amount = min(remaining_need, available)
                parts.append({"pond_id": pond["id"], "pond_code": pond["code"], "amount_kg": amount,
                              "reason": "品种、规格和交付时间均匹配，且塘口状态为可出塘。"})
                already_used[pond["id"]] = already_used.get(pond["id"], 0) + amount
                remaining_need -= amount
            plan.append({"order_id": order["id"], "order_no": order["order_no"], "buyer_name": order["buyer_name"] if "buyer_name" in order.keys() else "",
                         "requested_kg": order["required_kg"], "prior_allocated_kg": order["prior_allocated"],
                         "newly_matched_kg": original_need - remaining_need, "gap_kg": remaining_need,
                         "parts": parts, "excluded": excluded,
                         "new_sales_estimate": round((original_need-remaining_need)*order['quoted_price'],2)})
    return plan

def insert_pond(data):
    validate(data, pond=True)
    required = ("code", "species", "available_kg", "size_range", "harvest_date", "readiness")
    if any(not str(data.get(key, "")).strip() for key in required):
        raise ValueError("请填写塘口编号、品种、预计可供量、规格、计划出塘日期和状态。")
    with connect() as conn:
        conn.execute("""INSERT INTO ponds
            (code,species,area_mu,available_kg,size_range,harvest_date,readiness,temperature_c,salinity_ppt,notes)
            VALUES (?,?,?,?,?,?,?,?,?,?)""", (data["code"].strip(), data["species"].strip(), data.get("area_mu") or None,
             float(data["available_kg"]), data["size_range"].strip(), data["harvest_date"], data["readiness"],
             data.get("temperature_c") or None, data.get("salinity_ppt") or None, data.get("notes", "").strip()))
        audit(conn,'新增塘口',data['code'])

def insert_order(data):
    validate(data)
    required = ("order_no", "buyer_name", "species", "size_range", "required_kg", "quoted_price", "delivery_date")
    if any(not str(data.get(key, "")).strip() for key in required):
        raise ValueError("请填写订单编号、买方、品种、规格、数量、报价和交付日期。")
    with connect() as conn:
        buyer = conn.execute("SELECT id FROM buyers WHERE name=?", (data["buyer_name"].strip(),)).fetchone()
        if buyer:
            buyer_id = buyer["id"]
        else:
            buyer_id = conn.execute("INSERT INTO buyers (name,contact,delivery_area,notes) VALUES (?,?,?,?)",
                (data["buyer_name"].strip(), data.get("contact", ""), data.get("delivery_area", ""), "页面录入")).lastrowid
        conn.execute("""INSERT INTO orders
            (order_no,buyer_id,species,size_range,required_kg,quoted_price,delivery_date,status,packing_requirement,transport_cost,notes)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (data["order_no"].strip(), buyer_id, data["species"].strip(), data["size_range"].strip(),
             float(data["required_kg"]), float(data["quoted_price"]), data["delivery_date"], "待匹配",
             data.get("packing_requirement", "").strip(), float(data.get("transport_cost") or 0), data.get("notes", "").strip()))
        audit(conn,'新增订单',data['order_no'])

def apply_plan(plan, expected_hash=None):
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if expected_hash != state_hash(): raise ValueError('业务数据已变化或方案已确认，请重新生成方案。')
        if plan != match_plan(): raise ValueError('方案与服务器计算不一致，请重新生成。')
        for proposal in plan:
            for part in proposal.get("parts", []):
                conn.execute("""INSERT INTO allocations (order_id,pond_id,allocated_kg)
                    VALUES (?,?,?) ON CONFLICT(order_id,pond_id)
                    DO UPDATE SET allocated_kg=allocations.allocated_kg + excluded.allocated_kg""",
                    (proposal["order_id"], part["pond_id"], float(part["amount_kg"])))
            total = conn.execute("SELECT COALESCE(SUM(allocated_kg),0) amount FROM allocations WHERE order_id=?", (proposal["order_id"],)).fetchone()["amount"]
            required = conn.execute("SELECT required_kg FROM orders WHERE id=?", (proposal["order_id"],)).fetchone()["required_kg"]
            state = "已匹配" if total >= required else ("部分匹配" if total > 0 else "待匹配")
            conn.execute("UPDATE orders SET status=? WHERE id=?", (state, proposal["order_id"]))
        audit(conn,'确认匹配方案',json.dumps([{ 'order':p['order_no'],'新增斤数':p['newly_matched_kg']} for p in plan],ensure_ascii=False))

def update_pond(data):
    validate(data,pond=True)
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        current=conn.execute('SELECT * FROM ponds WHERE id=?',(data['id'],)).fetchone()
        if not current: raise ValueError('塘口不存在。')
        affected=[r[0] for r in conn.execute('SELECT order_id FROM allocations WHERE pond_id=?',(data['id'],))]
        changed=any(str(current[k]) != str(data[k]) for k in ('available_kg','size_range','harvest_date','readiness','species'))
        if changed:
            conn.execute('DELETE FROM allocations WHERE pond_id=?',(data['id'],))
            for order in affected:
                amount=conn.execute('SELECT COALESCE(SUM(allocated_kg),0) FROM allocations WHERE order_id=?',(order,)).fetchone()[0]
                need=conn.execute('SELECT required_kg FROM orders WHERE id=?',(order,)).fetchone()[0]
                conn.execute('UPDATE orders SET status=? WHERE id=?',('已匹配' if amount>=need else '部分匹配' if amount else '待匹配',order))
            conn.execute("INSERT INTO exception_logs(pond_id,type,description,status) VALUES (?,?,?,'待处理')",(data['id'],'塘口变更',f"{current['code']} 供货条件变化，已释放关联分配，需重新匹配。"))
        conn.execute('UPDATE ponds SET code=?,species=?,available_kg=?,size_range=?,harvest_date=?,readiness=?,temperature_c=?,salinity_ppt=?,notes=? WHERE id=?',tuple(data[k] for k in ('code','species','available_kg','size_range','harvest_date','readiness'))+(data.get('temperature_c') or None,data.get('salinity_ppt') or None,data.get('notes',''),data['id']))
        audit(conn,'修改塘口',f"{current['code']}；释放分配：{changed}")

def analysis_reply(question):
    data = overview()
    confirmed = sum(p["available_kg"] for p in data["ponds"] if p["readiness"] == "可出塘")
    demand = sum(o["required_kg"] for o in data["orders"])
    gaps = [o for o in data["orders"] if o["required_kg"] > o["allocated_kg"]]
    q = question.strip()
    if not q:
        return "你可以问：当前缺口有多大？哪些订单需要优先协商？可出塘的塘口有哪些？"
    if "缺口" in q or "够" in q:
        return f"当前确认可出塘量为 {confirmed:,.0f} 斤，订单总需求为 {demand:,.0f} 斤。按已确认分配计算，仍有 {sum(o['required_kg']-o['allocated_kg'] for o in gaps):,.0f} 斤待处理。建议优先核对最近交付订单。"
    if "塘" in q or "出塘" in q:
        names = "、".join(p["code"] for p in data["ponds"] if p["readiness"] == "可出塘") or "暂无"
        return f"当前标记为可出塘的塘口：{names}。系统只将这些塘口纳入自动匹配；“待确认”塘口保留给人工复核。"
    if "订单" in q or "协商" in q:
        names = "、".join(o["order_no"] for o in gaps) or "暂无"
        return f"待补足或待匹配的订单包括：{names}。可先围绕规格一致性、实际出塘量和交付时间与买方协商。"
    return "当前原型采用可解释的约束匹配：先检查塘口状态，再比对品种、规格和交付时间，最后计算可分配数量。涉及养殖条件和质量判断的事项仍须由人工确认。"

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "web"), **kwargs)

    def read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self):
        route = urlparse(self.path).path
        if route == "/api/overview":
            json_response(self, 200, overview())
            return
        if route == "/api/export/orders":
            rows = overview()["orders"]
            stream = io.StringIO()
            writer = csv.writer(stream)
            writer.writerow(["订单编号", "买方", "品种", "规格", "需求量斤", "已匹配斤", "交付日期", "状态"])
            for row in rows:
                writer.writerow([row["order_no"], row["buyer_name"], row["species"], row["size_range"], row["required_kg"], row["allocated_kg"], row["delivery_date"], row["status"]])
            content = ("\ufeff" + stream.getvalue()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=orders.csv")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        return super().do_GET()

    def do_POST(self):
        try:
            route, data = urlparse(self.path).path, self.read_json()
            if route == "/api/ponds":
                insert_pond(data); json_response(self, 201, {"message": "塘口已保存。"}); return
            if route == "/api/orders":
                insert_order(data); json_response(self, 201, {"message": "订单已保存。"}); return
            if route == "/api/match":
                json_response(self, 200, {"proposals": match_plan(), "state_hash": state_hash(), "notice": "按交付日期优先安排，同品种和完整规格区间匹配；不同塘口分批装运，混装及运输时间需人工核对。"}); return
            if route == "/api/match/apply":
                plan = data.get("proposals", [])
                if not plan: raise ValueError("没有可确认的匹配方案。")
                apply_plan(plan, data.get('state_hash')); json_response(self, 200, {"message": "匹配方案已确认写入，请继续核对实际出塘量。"}); return
            if route == '/api/ponds/update':
                update_pond(data); json_response(self,200,{'message':'塘口已更新；供货条件变化时已释放相关分配。'}); return
            if route == '/api/exceptions/update':
                if data.get('status') not in ('待处理','处理中','已关闭'): raise ValueError('异常状态无效。')
                with connect() as conn:
                    conn.execute('UPDATE exception_logs SET status=? WHERE id=?',(data['status'],data['id']))
                    audit(conn,'异常处理',f"记录 {data['id']} 更新为 {data['status']}")
                json_response(self,200,{'message':'异常状态已更新。'}); return
            if route == "/api/assistant":
                json_response(self, 200, {"answer": analysis_reply(data.get("question", "")), "mode": "本地规则推理", "evidence": {'source':'当前数据库订单与塘口记录','unit':'斤','time':datetime.now().isoformat(timespec='seconds')}}); return
            json_response(self, 404, {"message": "未找到接口。"})
        except (ValueError, sqlite3.IntegrityError) as error:
            json_response(self, 400, {"message": str(error)})
        except Exception as error:
            json_response(self, 500, {"message": f"操作失败：{error}"})

if __name__ == "__main__":
    if not DB.exists():
        import seed_database
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Open http://127.0.0.1:{port}")
    server.serve_forever()
