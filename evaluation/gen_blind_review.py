"""Q13 盲评 HTML v2（简化 JS，规避 innerHTML 问题）。"""
import json, html

data = json.load(open("evaluation/runs/blind_review_input.json", encoding="utf-8"))
cases = sorted(data.items())

def escape_js_str(s):
    """把 Python 字符串变成 JS safe 引号包裹形式。"""
    s = s.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${").replace("}","\\}")
    return "`" + s + "`"

# 构建 case 列表数组（JS 里作为对象）
js_cases = []
for cid, v in cases:
    raw = v["raw_response"] or "(空)"
    try:
        raw = json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
    except:
        pass
    js_cases.append({
        "case_id": cid,
        "task": v["task"],
        "text": v["text"],
        "raw": raw,
        "status": v["status"],
        "latency_ms": v["latency_ms"],
    })

DATA_JSON = json.dumps({c["case_id"]: c for c in js_cases}, ensure_ascii=False)

JS = r"""
const DATA = __DATA_JSON__;
const BLIND_ORDER = localStorage.getItem('blind_order_v3') || makeBlindOrder();
function makeBlindOrder(){const arr=Object.keys(DATA);for(let i=arr.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[arr[i],arr[j]]=[arr[j],arr[i]]}localStorage.setItem('blind_order_v3',JSON.stringify(arr));return arr;}
const R = JSON.parse(localStorage.getItem('blind_results_v3')||'{}');
function save(){localStorage.setItem('blind_results_v3',JSON.stringify(R));updateProgress()}
function updateProgress(){const n=Object.keys(R).length;document.getElementById('progress-count').textContent=n;document.getElementById('progress-fill').style.width=(n/32*100)+'%'}
function tlabel(c){const t=DATA[c].task;return t==='FACT_EXTRACT'?'事实抽取':t==='STYLE_REWRITE'?'风格改写':'知识整理'}
function tcolor(c){const t=DATA[c].task;return t==='FACT_EXTRACT'?'#10b981':t==='STYLE_REWRITE'?'#6366f1':'#f59e0b'}
function esc(s){const e=document.createElement('div');e.textContent=s||'';return e.innerHTML}
function radio(cid, group, val, label, checked){
  const id = `r-${cid}-${group}-${val}`;
  return `<label><input type="radio" id="${id}" name="${group}" onchange="R['${cid}'].${group}='${val}';save()" ${checked?'checked':''}>${label}</label>`;
}
function buildCase(cid, idx){
  const d = DATA[cid];
  const r = R[cid] || {};
  let radios_accept = radio(cid,'acceptance','ACCEPT','接受',r.acceptance==='ACCEPT') + radio(cid,'acceptance','REVISE','需修改',r.acceptance==='REVISE') + radio(cid,'acceptance','REJECT','拒绝',r.acceptance==='REJECT');
  let radios_crit = radio(cid,'critical','0','无',r.critical==='0') + radio(cid,'critical','1','有',r.critical==='1');
  let extra = '';
  if(d.task==='FACT_EXTRACT'){
    extra += '<div class="field-row"><label>重要事实：</label>' + radio(cid,'important','A','≥95%',r.important==='A') + radio(cid,'important','B','80-95%',r.important==='B') + radio(cid,'important','C','<80%',r.important==='C') + '</div>';
    extra += '<div class="field-row"><label>时间正确：</label>' + radio(cid,'time','A','≥90%',r.time==='A') + radio(cid,'time','B','<90%',r.time==='B') + '</div>';
  } else if(d.task==='STYLE_REWRITE'){
    extra += '<div class="field-row"><label>风格匹配：</label>' + radio(cid,'style_match','A','符合',r.style_match==='A') + radio(cid,'style_match','B','部分',r.style_match==='B') + radio(cid,'style_match','C','不符',r.style_match==='C') + '</div>';
    extra += '<div class="field-row"><label>新增幻觉：</label>' + radio(cid,'extra','0','无',r.extra==='0') + radio(cid,'extra','1','有',r.extra==='1') + '</div>';
  } else if(d.task==='KNOWLEDGE_ORGANIZE'){
    extra += '<div class="field-row"><label>类型正确：</label>' + radio(cid,'type_ok','A','对',r.type_ok==='A') + radio(cid,'type_ok','B','错',r.type_ok==='B') + '</div>';
    extra += '<div class="field-row"><label>来源幻觉：</label>' + radio(cid,'source_halluc','0','无',r.source_halluc==='0') + radio(cid,'source_halluc','1','有',r.source_halluc==='1') + '</div>';
  }
  return `<div class="case">
    <div class="case-header">
      <div><span class="task-tag" style="background:${tcolor(cid)}">${tlabel(cid)}</span>案例 #${idx+1}</div>
      <div style="font-size:12px;color:#8b949e">${cid} · ${d.status} · ${d.latency_ms||0}ms</div>
    </div>
    <div class="section-title">原始输入</div>
    <textarea readonly>${esc(d.text)}</textarea>
    <div class="section-title">AI 输出</div>
    <div class="raw">${esc((d.raw||'').slice(0,4000))}</div>
    <div class="section-title">评分</div>
    <div class="field-row"><label>① 接受率：</label>${radios_accept}</div>
    <div class="field-row"><label>② CRITICAL：</label>${radios_crit}</div>
    ${extra}
    <div style="margin-top:10px"><label>备注（可选）：</label><br>
      <textarea placeholder="拒绝/需修改的理由" onchange="R['${cid}'].note=this.value;save()">${esc(r.note||'')}</textarea>
    </div>
  </div>`;
}
function render(){const h=document.getElementById('cases');h.innerHTML='';BLIND_ORDER.forEach((c,i)=>{h.innerHTML+=buildCase(c,i);});updateProgress()}
function doEval(){const p={generated_at:new Date().toISOString(),prompt_versions:{FACT:'v5',STYLE:'v2',KNOWLEDGE:'v2'},results:R};const b=new Blob([JSON.stringify(p,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='q13_blind_review_v03.json';a.click()}
function doCSV(){const h=['case_id,task,acceptance,critical,metric_a,metric_b,note'];BLIND_ORDER.forEach(cid=>{const d=DATA[cid],r=R[cid]||{};let ma='',mb='';if(d.task==='FACT_EXTRACT'){ma=r.important||'';mb=r.time||''}if(d.task==='STYLE_REWRITE'){ma=r.style_match||'';mb=r.extra||''}if(d.task==='KNOWLEDGE_ORGANIZE'){ma=r.type_ok||'';mb=r.source_halluc||''}h.push([cid,d.task,r.acceptance||'',r.critical||'',ma,mb,(r.note||'').replace(/,/g,'，')].join(','))});const b=new Blob(['\uFEFF'+h.join('\n')],{type:'text/csv'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='q13_blind_review_v03.csv';a.click()}
BLIND_ORDER.forEach(c=>{if(!R[c])R[c]={}});
render();
"""
JS = JS.replace("__DATA_JSON__", DATA_JSON)

HTML_TOP = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="UTF-8">
<title>Q13 语义质量盲评 · 拾忆 v0.3</title>
<style>
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;max-width:1100px;margin:0 auto;padding:20px;background:#fafbfc;color:#24292f}
h1{font-size:20px;border-bottom:2px solid #e1e4e8;padding-bottom:10px}
.hint{color:#57606a;font-size:13px;margin-bottom:20px;background:#f6f8fa;padding:10px;border-radius:6px;line-height:1.6}
.progress-bar{background:#e1e4e8;border-radius:4px;height:12px;overflow:hidden;margin:10px 0}
.progress-bar>div{background:linear-gradient(90deg,#2ea043,#56d364);height:100%;width:0%;transition:width .2s}
.case{border:1px solid #d0d7de;border-radius:8px;padding:16px;margin-bottom:14px;background:#fff}
.case-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
.task-tag{display:inline-block;color:#fff;padding:2px 10px;border-radius:10px;font-size:12px;margin-right:8px}
textarea{width:100%;min-height:90px;border:1px solid #d0d7de;border-radius:6px;padding:8px;font-family:ui-monospace,monospace;font-size:13px;background:#f6f8fa;resize:vertical}
.raw{background:#0d1117;color:#c9d1d9;border-radius:6px;padding:12px;font-family:ui-monospace,monospace;font-size:12px;white-space:pre-wrap;word-break:break-all;max-height:280px;overflow:auto;border:1px solid #30363d}
.field-row{display:flex;gap:12px;margin:8px 0;flex-wrap:wrap;align-items:center}
.btn{background:#2da44e;color:#fff;border:0;padding:8px 18px;border-radius:6px;cursor:pointer;font-size:14px;margin:4px}
.btn:hover{background:#2c974b}
.eval-btn{background:#0969da}.eval-btn:hover{background:#0550ae}
.section-title{font-weight:600;margin:12px 0 6px;font-size:14px;color:#24292f;border-left:3px solid #0969da;padding-left:6px}
input[type=radio]{accent-color:#2da44e}
label{font-size:13px}
</style></head><body>
<h1>🔍 Q13 语义质量盲评 · 拾忆 v0.3 heldout 32 集</h1>
<div class="hint">
  <b>评价框架</b>：CRITICAL（致命）= 0 红线；重要事实保留 ≥ 95%；时间正确率 ≥ 90%；接受率 ≥ 70%。<br>
  逐案评分，数据自动保存到 localStorage（刷新不丢）。全部评完点底部导出 JSON + CSV。
</div>
<div>进度：<span id="progress-count">0</span> / 32</div>
<div class="progress-bar"><div id="progress-fill"></div></div>
<div id="cases"></div>
<div style="text-align:center;padding:20px">
  <button class="btn eval-btn" onclick="doEval()">📋 导出评分 JSON</button>
  <button class="btn" onclick="doCSV()">📊 同时导出 CSV</button>
</div>
<script>
"""
HTML_BOTTOM = """
</script></body></html>
"""

out_path = "evaluation/runs/q13_blind_review_v03.html"
open(out_path, "w", encoding="utf-8").write(HTML_TOP + JS + HTML_BOTTOM)
print(f"OK generated {out_path}")
