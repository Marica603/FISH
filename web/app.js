let currentPlan = [];
let planHash = '';
let pondRecords = [];
const escapeText = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function safeData(value) { if (typeof value === 'string') return escapeText(value); if(Array.isArray(value)) return value.map(safeData); if(value && typeof value==='object') return Object.fromEntries(Object.entries(value).map(([k,v])=>[k,safeData(v)])); return value; }
const kg = value => `${Number(value || 0).toLocaleString('zh-CN')} 斤`;
const statusClass = value => ({'待匹配':'pending','部分匹配':'partial','已匹配':'matched'}[value] || 'pending');

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || '操作未完成，请稍后重试。');
  return data;
}

function toast(message) {
  const element = document.querySelector('#toast');
  element.textContent = message; element.classList.add('show');
  window.setTimeout(() => element.classList.remove('show'), 3200);
}
window.openDialog = id => { if(id==='pondDialog'){document.querySelector('#pondForm').reset(); document.querySelector('#pondForm').dataset.edit='';} document.getElementById(id).showModal(); };
window.editPond = id => {
 const pond=pondRecords.find(x=>x.id===id); const form=document.querySelector('#pondForm');
 form.dataset.edit=String(id); for(const input of form.elements) if(input.name) input.value=pond[input.name] ?? '';
 document.getElementById('pondDialog').showModal();
};
window.closeDialog = id => document.getElementById(id).close();

async function refresh() {
  const raw = await api('/api/overview'); pondRecords=raw.ponds;
  const data = safeData(raw);
  const confirmed = data.ponds.filter(x => x.readiness === '可出塘').reduce((total, x) => total + x.available_kg, 0);
  const demand = data.orders.reduce((total, x) => total + x.required_kg, 0);
  const allocated = data.orders.reduce((total, x) => total + x.allocated_kg, 0);
  const gap = Math.max(0, demand - allocated);
  document.querySelector('#metrics').innerHTML = [
    ['可确认出塘量', kg(confirmed), '仅统计“可出塘”塘口'],
    ['订单总需求', kg(demand), '已录入订单需求'],
    ['已确认分配', kg(allocated), '人工确认后写入'],
    ['待补足缺口', kg(gap), '需要协商或补充货源']
  ].map(x => `<div class="metric"><span>${x[0]}</span><b>${x[1]}</b><small>${x[2]}</small></div>`).join('');
  document.querySelector('#ordersTable').innerHTML = data.orders.map(o => `<tr><td>${o.order_no}</td><td>${o.buyer_name}</td><td>${o.size_range}</td><td>${kg(o.required_kg)}</td><td>${kg(o.allocated_kg)}</td><td>${o.delivery_date}</td><td><span class="status ${statusClass(o.status)}">${o.status}</span></td></tr>`).join('') || '<tr><td colspan="7">暂无订单，请先录入订单。</td></tr>';
  document.querySelector('#exceptions').innerHTML = data.exceptions.filter(e=>e.status!=='已关闭').map(e => `<div class="notice"><b>${e.type} · ${e.status}</b><span>${e.description}</span><br><button class="small-btn" onclick="resolveException(${e.id})">标记已处理</button></div>`).join('') || '<div class="notice"><b>暂无待处理异常</b><span>已关闭记录保留在数据库。</span></div>';
  document.querySelector('#pondCards').innerHTML = data.ponds.map(p => `<article class="pond"><div class="pond-head"><b>${p.code}</b><span class="status ${p.readiness === '可出塘' ? 'matched' : 'pending'}">${p.readiness}</span></div><dl><div><dt>预计可供</dt><dd>${kg(p.available_kg)}</dd></div><div><dt>尚未分配</dt><dd>${kg(p.remaining_jin)}</dd></div><div><dt>规格</dt><dd>${p.size_range}</dd></div><div><dt>计划出塘</dt><dd>${p.harvest_date}</dd></div></dl><p>${p.notes || ''}</p><button class="ghost small-btn" onclick="editPond(${p.id})">编辑供货条件</button></article>`).join('') || '<p>暂无塘口信息。</p>';
  document.querySelector('#rulesList').innerHTML = data.rules.map(r => `<div class="rule-item"><b>${r.rule_name}</b><small>${r.rule_value} · ${r.source_status}</small></div>`).join('');
  document.querySelector('#auditList').innerHTML=data.audit.map(r=>`<p><b>${r.action}</b>　${r.created_at}<br><small>${r.detail}</small></p>`).join('') || '<p>暂无操作记录。</p>';
  document.querySelector('#costTable').innerHTML=data.orders.map(o=>`<tr><td>${o.order_no}</td><td>${o.quoted_price} 元/斤</td><td>${o.sales_estimate.toLocaleString()} 元</td><td>${o.transport_cost} 元</td><td>${o.after_transport.toLocaleString()} 元</td></tr>`).join('');
}

async function submitForm(event, path, dialogId) {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const body=Object.fromEntries(new FormData(form).entries());
    if(form.dataset.edit){body.id=Number(form.dataset.edit);path='/api/ponds/update';}
    const data = await api(path, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    form.reset(); closeDialog(dialogId); await refresh(); toast(data.message);
  } catch (error) { toast(error.message); }
}
document.querySelector('#pondForm').addEventListener('submit', event => submitForm(event, '/api/ponds', 'pondDialog'));
document.querySelector('#orderForm').addEventListener('submit', event => submitForm(event, '/api/orders', 'orderDialog'));

window.showMatch = async () => {
  document.querySelector('#matchNotice').textContent = '正在比对已确认出塘的塘口与待处理订单。';
  document.querySelector('#matchList').innerHTML = '';
  openDialog('matchDialog');
  try {
    const data = await api('/api/match', {method:'POST'});
    currentPlan = data.proposals;
    planHash=data.state_hash;
    document.querySelector('#matchNotice').textContent = data.notice;
    document.querySelector('#matchList').innerHTML = safeData(data.proposals).map(p => `<div class="match-card"><strong>${p.order_no}</strong><span>本次建议：${p.parts.length ? p.parts.map(x => `${x.pond_code} ${kg(x.amount_kg)}<br><small>${x.reason}</small>`).join('，') : '暂无可匹配塘口'}</span>${p.gap_kg ? `<span class="gap">；仍缺 ${kg(p.gap_kg)}，需协商或补充货源。</span>` : '<span>；可满足本次待匹配数量。</span>'}<p>本次建议销售额：${p.new_sales_estimate.toLocaleString()} 元（未扣费用）</p><small>${p.excluded.join('；')}</small></div>`).join('') || '<div class="match-card">暂无待匹配订单。</div>';
    document.querySelector('#applyPlan').disabled = !data.proposals.some(p => p.parts.length);
  } catch (error) { currentPlan=[]; document.querySelector('#applyPlan').disabled=true; document.querySelector('#matchNotice').textContent = error.message; }
};
window.applyPlan = async () => {
  if (!currentPlan.some(p => p.parts.length)) return;
  document.querySelector('#applyPlan').disabled=true;
  try {
    const data = await api('/api/match/apply', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({proposals:currentPlan,state_hash:planHash})});
    closeDialog('matchDialog'); currentPlan = []; await refresh(); toast(data.message);
  } catch (error) { toast(error.message); }
};

window.ask = async question => {
  document.querySelector('#question').value = question;
  document.querySelector('#assistantAnswer').textContent = '正在整理当前业务数据…';
  try {
    const data = await api('/api/assistant', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question})});
    document.querySelector('#assistantAnswer').textContent = data.answer;
    document.querySelector('#analysisSource').textContent=`依据：${data.evidence.source}；单位：${data.evidence.unit}；查询时间：${data.evidence.time}。`;
  } catch (error) { document.querySelector('#assistantAnswer').textContent = error.message; }
};
document.querySelector('#askForm').addEventListener('submit', event => { event.preventDefault(); ask(document.querySelector('#question').value); });
refresh().catch(error => toast(`读取数据失败：${error.message}`));
window.resolveException=async id=>{try{await api('/api/exceptions/update',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,status:'已关闭'})});await refresh();toast('异常处理状态已记录。');}catch(e){toast(e.message);}};
