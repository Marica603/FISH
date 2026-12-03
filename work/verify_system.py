import sys, tempfile, shutil, sqlite3, json, threading, urllib.request
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

results=[]
def check(name,fn):
    fn(); results.append({'case':name,'result':'通过'})
def reject(fn):
    try: fn()
    except ValueError: return
    raise AssertionError('expected rejection')

with tempfile.TemporaryDirectory() as folder:
    original=app.DB
    app.DB=Path(folder)/'test.db'; shutil.copy2(original,app.DB)
    p={'code':'TEST','species':'南美白对虾','available_kg':100,'size_range':'30-40头/斤','harvest_date':'2026-10-08','readiness':'可出塘'}
    check('负数量拒绝',lambda:reject(lambda:app.insert_pond(dict(p,available_kg=-1))))
    check('无穷数量拒绝',lambda:reject(lambda:app.insert_pond(dict(p,available_kg=float('inf')))))
    check('无效日期拒绝',lambda:reject(lambda:app.insert_pond(dict(p,harvest_date='2026-02-31'))))
    check('反向规格拒绝',lambda:reject(lambda:app.insert_pond(dict(p,size_range='50-30头/斤'))))
    app.insert_pond(p)
    plan=app.match_plan(); fingerprint=app.state_hash()
    def constraints():
        for proposal in plan:
            order=next(x for x in app.overview()['orders'] if x['id']==proposal['order_id'])
            for part in proposal['parts']:
                pond=next(x for x in app.overview()['ponds'] if x['id']==part['pond_id'])
                assert pond['readiness']=='可出塘' and pond['size_range']==order['size_range']
                assert pond['harvest_date']<=order['delivery_date']
    check('匹配状态规格和日期约束',constraints)
    bad=json.loads(json.dumps(plan)); bad[0]['parts'][0]['amount_kg']+=1
    check('篡改方案拒绝',lambda:reject(lambda:app.apply_plan(bad,fingerprint)))
    check('确认方案写入',lambda:app.apply_plan(plan,fingerprint))
    check('重复确认拒绝',lambda:reject(lambda:app.apply_plan(plan,fingerprint)))
    current=app.overview(); pond=next(x for x in current['ponds'] if x['code']=='C03')
    check('修改塘口释放分配',lambda:app.update_pond(dict(pond,available_kg=1800)))
    assert not app.list_rows('SELECT * FROM allocations WHERE pond_id=?',(pond['id'],))
    assert app.overview()['exceptions'][0]['type']=='塘口变更'
    check('审计及外键完整性',lambda: (_ for _ in ()).throw(AssertionError()) if not app.overview()['audit'] or app.list_rows('PRAGMA foreign_key_check') else None)
    server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
    thread=threading.Thread(target=server.serve_forever); thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    def http():
        assert urllib.request.urlopen(base+'/api/overview').status==200
        assert urllib.request.urlopen(base+'/api/export/orders').status==200
        req=urllib.request.Request(base+'/api/match',data=b'{}',method='POST',headers={'Content-Type':'application/json'})
        assert 'state_hash' in json.load(urllib.request.urlopen(req))
    check('总览导出和匹配接口',http)
    server.shutdown(); thread.join(); server.server_close(); app.DB=original
Path(__file__).with_name('test_results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(results,ensure_ascii=False,indent=2))
