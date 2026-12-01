"""Small single-page web UI for the CV Insight Extractor.

Served inline (no external assets / CDN) so it works offline and in Docker.
"""

UI_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CV Insight Extractor</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#111827;--muted:#6b7280;--line:#e5e7eb;--accent:#2563eb;--ok:#059669;--bad:#dc2626;--radius:12px}
*{box-sizing:border-box} body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
.wrap{max-width:960px;margin:0 auto;padding:28px 18px 48px}
header{margin:8px 0 20px} h1{margin:0 0 6px;font-size:30px} .sub{color:var(--muted);margin:0}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:20px;margin:16px 0}
.drop{border:2px dashed #c7d2fe;border-radius:var(--radius);padding:36px 18px;text-align:center;cursor:pointer;background:#f8faff}
.drop:hover,.drop.over{border-color:var(--accent);background:#eff6ff}
.drop p{margin:6px 0;color:var(--muted)} .drop strong{font-size:17px}
button{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:10px 18px;font-weight:600;cursor:pointer}
button:disabled{opacity:.6;cursor:wait} .ghost{background:#fff;color:var(--ink);border:1px solid var(--line)}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.muted{color:var(--muted)} .small{font-size:13px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.stat{background:#f9fafb;border:1px solid var(--line);border-radius:10px;padding:12px}
.stat b{display:block;font-size:20px;margin-top:4px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px} @media(max-width:700px){.grid{grid-template-columns:1fr}}
.chip{display:inline-block;background:#eef2ff;color:#3730a3;border-radius:999px;padding:5px 10px;margin:3px;font-size:13px}
.chip small{color:#6b7280}
.exp{border-top:1px solid var(--line);padding:14px 0} .exp:first-child{border-top:0}
.exp h3{margin:0 0 4px} ul{margin:8px 0 0 18px;padding:0} li{margin:4px 0}
.alert{border-radius:10px;padding:14px;margin:12px 0} .alert.err{background:#fef2f2;border:1px solid #fecaca;color:#7f1d1d}
.alert.warn{background:#fffbeb;border:1px solid #fde68a;color:#78350f}
pre{background:#0f172a;color:#e2e8f0;border-radius:10px;padding:14px;overflow:auto;font-size:12px}
details{margin-top:12px} .hidden{display:none!important}
.bar{height:8px;background:#e5e7eb;border-radius:999px;overflow:hidden;margin-top:6px}.bar i{display:block;height:100%;background:var(--ok)}
a{color:var(--accent)}
</style>
</head>
<body>
<div class="wrap">
<header>
<h1>CV Insight Extractor</h1>
<p class="sub">Drop a resume (PDF, DOCX or TXT) to extract skills, work experience, contact and education. Non-resume files are rejected with an explanation.</p>
<p class="small muted">API docs: <a href="/docs">/docs</a> &middot; Health: <a href="/health">/health</a></p>
</header>

<section class="card">
<div class="drop" id="drop" tabindex="0">
<strong>Drop resume here or click to choose</strong>
<p>PDF, DOCX, TXT &middot; max 8 MB &middot; processed in memory, nothing stored</p>
<p id="filename" class="small"></p>
</div>
<input type="file" id="file" accept=".pdf,.docx,.txt" hidden>
<div class="row" style="margin-top:14px">
<button id="analyze" disabled>Analyze resume</button>
<button id="clear" class="ghost">Clear</button>
<span id="status" class="small muted"></span>
</div>
</section>

<section id="results" class="hidden">
<div id="error"></div>
<div id="content"></div>
</section>
</div>

<script>
const drop=document.getElementById('drop'), input=document.getElementById('file'),
btn=document.getElementById('analyze'), statusEl=document.getElementById('status'),
fn=document.getElementById('filename'), results=document.getElementById('results'),
content=document.getElementById('content'), errorBox=document.getElementById('error');
let selected=null;

function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function showFile(f){selected=f; fn.textContent=f?f.name:''; btn.disabled=!f; statusEl.textContent=''}
drop.addEventListener('click',()=>input.click());
drop.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' ')input.click()});
input.addEventListener('change',()=>showFile(input.files[0]||null));
['dragenter','dragover'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add('over')}));
['dragleave','drop'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove('over')}));
drop.addEventListener('drop',e=>showFile(e.dataTransfer.files[0]||null));
document.getElementById('clear').onclick=()=>{input.value='';showFile(null);results.classList.add('hidden');content.innerHTML='';errorBox.innerHTML=''};
btn.onclick=analyze;

async function analyze(){
  if(!selected)return;
  btn.disabled=true; statusEl.textContent='Analyzing…'; errorBox.innerHTML=''; content.innerHTML=''; results.classList.remove('hidden');
  const fd=new FormData(); fd.append('file',selected);
  try{
    const res=await fetch('/api/v1/extract',{method:'POST',body:fd});
    const data=await res.json();
    if(res.ok){renderSuccess(data)} else {renderError(res.status,data)}
  }catch(e){errorBox.innerHTML='<div class="alert err">Network error: '+esc(e.message)+'</div>'}
  btn.disabled=false; statusEl.textContent='';
}

function renderError(status,data){
  const d=data?.detail||{}; const reasons=d.reasons||[]; const hints=d.hints||[];
  errorBox.innerHTML='<div class="alert err"><strong>Not accepted ('+status+')</strong><br>'+esc(d.message||'Request failed')+
    (d.detected_type?'<br><span class="small">Detected type: '+esc(d.detected_type)+' &middot; code: '+esc(d.code||'')+'</span>':'')+
    (reasons.length?'<ul>'+reasons.map(r=>'<li>'+esc(r)+'</li>').join('')+'</ul>':'')+
    (hints.length?'<p class="small">'+hints.map(esc).join('<br>')+'</p>':'')+'</div>';
}
function renderSuccess(d){
  const c=d.contact||{}; const conf=Math.round((d.resume_confidence||0)*100);
  let skills='';
  const byCat={}; (d.skills||[]).forEach(s=>{(byCat[s.category]=byCat[s.category]||[]).push(s)});
  for(const cat of Object.keys(byCat)){skills+='<h4>'+esc(cat)+'</h4>'+byCat[cat].map(s=>'<span class="chip">'+esc(s.name)+' <small>&times;'+s.mentions+'</small></span>').join('')}
  if(!skills)skills='<span class="muted">No skills found</span>';
  const exp=(d.experience||[]).map(e=>'<div class="exp"><h3>'+esc(e.title||'—')+'</h3><div class="muted small">'+esc(e.company||'')+(e.location?' &middot; '+esc(e.location):'')+' &middot; '+esc(e.start_date||'?')+' – '+esc(e.end_date||'?')+(e.duration_months!=null?' &middot; '+e.duration_months+' months':'')+'</div>'+(e.highlights?.length?'<ul>'+e.highlights.map(h=>'<li>'+esc(h)+'</li>').join('')+'</ul>':'')+'</div>').join('')||'<span class="muted">No dated experience found</span>';
  const edu=(d.education||[]).map(e=>'<div>'+esc(e.degree)+(e.institution?' — '+esc(e.institution):'')+(e.year?' ('+e.year+')':'')+'</div>').join('')||'<span class="muted">None found</span>';
  const links=(c.links||[]).map(l=>'<div><a href="https://'+esc(l)+'" target="_blank" rel="noopener">'+esc(l)+'</a></div>').join('');
  const warns=(d.warnings||[]).map(w=>'<div class="alert warn small">'+esc(w)+'</div>').join('');
  content.innerHTML=
   '<section class="card"><div class="stats">'+
   '<div class="stat"><span class="small muted">File</span><b style="font-size:15px">'+esc(d.document?.filename||'')+'</b><span class="small muted">'+esc(d.document?.format||'')+' &middot; '+esc(Math.round((d.document?.word_count||0)))+' words</span></div>'+
   '<div class="stat"><span class="small muted">Confidence</span><b>'+conf+'%</b><div class="bar"><i style="width:'+conf+'%"></i></div></div>'+
   '<div class="stat"><span class="small muted">Total experience</span><b>'+esc(d.total_experience_years||0)+' yrs</b><span class="small muted">'+esc(d.total_experience_months||0)+' months</span></div>'+
   '<div class="stat"><span class="small muted">Skills</span><b>'+(d.skills||[]).length+'</b><span class="small muted">'+(d.experience||[]).length+' roles</span></div></div>'+warns+'</section>'+
   '<div class="grid"><section class="card"><h2>Contact</h2><div><strong>'+esc(c.name||'—')+'</strong></div><div>'+esc(c.email||'')+'</div><div>'+esc(c.phone||'')+'</div>'+links+'</section>'+
   '<section class="card"><h2>Summary</h2><p>'+esc(d.summary||'—')+'</p></section></div>'+
   '<section class="card"><h2>Skills</h2>'+skills+'</section>'+
   '<section class="card"><h2>Work experience</h2>'+exp+'</section>'+
   '<section class="card"><h2>Education</h2>'+edu+'</section>'+
   '<details><summary>Raw JSON</summary><pre>'+esc(JSON.stringify(d,null,2))+'</pre></details>';
}
</script>
</body>
</html>
'''
