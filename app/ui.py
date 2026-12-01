"""Self-contained offline single-page web UI for Vernita AI Interviewer."""

UI_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vernita — AI Interviewer</title>
<style>
:root{
  --bg:#0b1020;--surface:#12192e;--surface2:#18223d;--ink:#edf2ff;--muted:#94a3b8;
  --line:#243154;--accent:#6366f1;--accent2:#818cf8;--ok:#10b981;--warn:#f59e0b;
  --bad:#ef4444;--radius:14px;
}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink);line-height:1.5}
.wrap{max-width:1080px;margin:0 auto;padding:24px 18px 64px}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:20px}
h1{margin:0;font-size:28px;letter-spacing:-0.02em}
.sub{color:var(--muted);margin:4px 0 0;font-size:14px}
.pills{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.pill{background:var(--surface2);border:1px solid var(--line);border-radius:999px;padding:5px 11px;font-size:12px;color:var(--muted);display:inline-flex;align-items:center;gap:6px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--muted)}
.dot.ok{background:var(--ok)} .dot.bad{background:var(--bad)} .dot.warn{background:var(--warn)}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:20px;margin:16px 0}
.card h2{margin:0 0 12px;font-size:18px}
.drop{border:2px dashed #374878;border-radius:var(--radius);padding:32px 18px;text-align:center;cursor:pointer;background:rgba(99,102,241,0.06);transition:.15s}
.drop:hover,.drop.over{border-color:var(--accent2);background:rgba(99,102,241,0.12)}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.grid4{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}
@media(max-width:760px){.grid2,.grid3{grid-template-columns:1fr}}
label{display:block;font-size:12px;color:var(--muted);margin-bottom:5px;font-weight:600;text-transform:uppercase;letter-spacing:.04em}
input,select,textarea{width:100%;background:var(--surface2);color:var(--ink);border:1px solid var(--line);border-radius:10px;padding:10px 12px;font:inherit;font-size:14px}
textarea{min-height:84px;resize:vertical}
button{background:var(--accent);color:#fff;border:0;border-radius:10px;padding:10px 16px;font-weight:600;font-size:14px;cursor:pointer;transition:.15s}
button:hover:not(:disabled){background:var(--accent2)}
button:disabled{opacity:.5;cursor:not-allowed}
button.ghost{background:var(--surface2);border:1px solid var(--line);color:var(--ink)}
button.danger{background:var(--bad)}
button.ok{background:var(--ok);color:#042016}
button.rec{background:#dc2626;animation:pulse 1.3s infinite}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 rgba(239,68,68,.55)}50%{box-shadow:0 0 0 10px rgba(239,68,68,0)}}
.chip{display:inline-block;background:rgba(99,102,241,.18);color:#c7d2fe;border:1px solid rgba(129,140,248,.3);border-radius:999px;padding:3px 10px;margin:2px;font-size:12px}
.chip.ok{background:rgba(16,185,129,.16);color:#6ee7b7;border-color:rgba(16,185,129,.35)}
.chip.warn{background:rgba(245,158,11,.16);color:#fcd34d;border-color:rgba(245,158,11,.35)}
.chip.bad{background:rgba(239,68,68,.16);color:#fca5a5;border-color:rgba(239,68,68,.35)}
.muted{color:var(--muted)} .small{font-size:13px}
.hidden{display:none!important}
.alert{border-radius:10px;padding:12px 14px;margin:10px 0;font-size:14px}
.alert.err{background:rgba(239,68,68,.14);border:1px solid rgba(239,68,68,.4);color:#fecaca}
.alert.info{background:rgba(99,102,241,.14);border:1px solid rgba(99,102,241,.4);color:#e0e7ff}
.alert.ok{background:rgba(16,185,129,.14);border:1px solid rgba(16,185,129,.4);color:#a7f3d0}
.timer{font-variant-numeric:tabular-nums;font-size:20px;font-weight:700;padding:6px 14px;border-radius:10px;background:var(--surface2);border:1px solid var(--line)}
.timer.warn{color:var(--warn);border-color:var(--warn)}
.timer.bad{color:var(--bad);border-color:var(--bad)}
.chat{display:flex;flex-direction:column;gap:12px;max-height:460px;overflow-y:auto;padding-right:4px}
.bubble{padding:14px 16px;border-radius:12px;border:1px solid var(--line);max-width:88%}
.bubble.interviewer{background:var(--surface2);align-self:flex-start}
.bubble.candidate{background:rgba(99,102,241,.16);border-color:rgba(129,140,248,.35);align-self:flex-end}
.bubble .meta{font-size:11px;color:var(--muted);margin-bottom:5px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.bubble audio{margin-top:8px;height:34px;width:100%;max-width:340px}
.plan-list{display:flex;flex-direction:column;gap:6px}
.plan-item{padding:8px 10px;border-radius:8px;background:var(--surface2);border:1px solid var(--line);font-size:13px}
.plan-item.active{border-color:var(--accent2);background:rgba(99,102,241,.18)}
.plan-item.done{opacity:.65}
.stat{background:var(--surface2);border:1px solid var(--line);border-radius:10px;padding:12px}
.stat b{display:block;font-size:22px;margin-top:4px}
.bar-wrap{margin:8px 0}
.bar-label{display:flex;justify-content:space-between;font-size:13px;margin-bottom:4px}
.bar{height:8px;background:var(--surface2);border-radius:999px;overflow:hidden}
.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--accent),var(--ok))}
.debug-box{background:#090d1a;border:1px solid #2e3b64;border-radius:10px;padding:12px;margin-top:10px;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;color:#cbd5e1}
details{margin-top:10px} summary{cursor:pointer;color:var(--accent2);font-weight:600;font-size:13px}
a{color:var(--accent2)}
.q-card{border-top:1px solid var(--line);padding:16px 0}
.q-card:first-child{border-top:0}
.better{background:rgba(16,185,129,.09);border:1px solid rgba(16,185,129,.3);border-radius:10px;padding:12px;margin-top:10px;font-size:14px}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Vernita AI Interviewer</h1>
      <p class="sub">CV Insight Extractor &rarr; LFM3-Omni-2B GGUF (LLM + Built-in TTS) &rarr; Parakeet English STT</p>
    </div>
    <div class="pills">
      <span class="pill"><span id="dot-lfm" class="dot"></span><span id="lbl-lfm">LFM3: checking...</span></span>
      <span class="pill"><span id="dot-stt" class="dot"></span><span id="lbl-stt">Parakeet STT: ready</span></span>
      <a class="pill" href="/docs" style="text-decoration:none">API Docs</a>
    </div>
  </header>

  <div id="global-alert"></div>

  <!-- STEP 1: RESUME UPLOAD -->
  <section id="step-resume" class="card">
    <h2>1. Upload Resume</h2>
    <div class="drop" id="drop" tabindex="0">
      <strong>Drop resume here or click to choose</strong>
      <p class="muted small">PDF, DOCX, or TXT &middot; extracted via cv-insight-extractor</p>
      <p id="resume-filename" class="small"></p>
    </div>
    <input type="file" id="resume-file" accept=".pdf,.docx,.txt" hidden>
    <div class="row" style="margin-top:12px">
      <button id="btn-extract" disabled>Extract Resume</button>
      <span id="extract-status" class="small muted"></span>
    </div>
    <div id="resume-preview" class="hidden" style="margin-top:14px"></div>
  </section>

  <!-- STEP 2: SESSION SETUP -->
  <section id="step-setup" class="card hidden">
    <h2>2. Configure Interview Session</h2>
    <div class="grid2">
      <div>
        <label for="in-role">Target Role</label>
        <input id="in-role" placeholder="e.g. Senior Backend Engineer" value="Backend Software Engineer">
      </div>
      <div>
        <label for="in-level">Role Level</label>
        <select id="in-level">
          <option value="junior">Junior (ceiling: advanced)</option>
          <option value="mid" selected>Mid-level (ceiling: expert)</option>
          <option value="senior">Senior (ceiling: expert)</option>
        </select>
      </div>
      <div>
        <label for="in-type">Interview Type</label>
        <select id="in-type">
          <option value="mixed" selected>Mixed</option>
          <option value="technical">Technical</option>
          <option value="behavioral">Behavioral (STAR)</option>
          <option value="system_design">System Design</option>
        </select>
      </div>
      <div>
        <label for="in-duration">Duration (minutes)</label>
        <div class="row">
          <input id="in-duration" type="number" min="2" max="120" value="15" style="max-width:110px">
          <button type="button" class="ghost small" onclick="setDur(5)">5m</button>
          <button type="button" class="ghost small" onclick="setDur(15)">15m</button>
          <button type="button" class="ghost small" onclick="setDur(30)">30m</button>
          <button type="button" class="ghost small" onclick="setDur(45)">45m</button>
        </div>
      </div>
      <div>
        <label for="in-voice">LFM3 TTS Voice</label>
        <select id="in-voice">
          <option value="female" selected>Female (LFM3 Built-in)</option>
          <option value="male">Male (LFM3 Built-in)</option>
        </select>
      </div>
      <div>
        <label for="in-numq">Planned Questions (optional — auto from duration)</label>
        <input id="in-numq" type="number" min="1" max="15" placeholder="Auto">
      </div>
    </div>
    <div class="row" style="margin-top:14px">
      <label style="display:flex;align-items:center;gap:6px;text-transform:none;font-size:13px;margin:0;cursor:pointer">
        <input type="checkbox" id="chk-tts" checked style="width:auto"> Enable LFM3 voice output (TTS)
      </label>
      <label style="display:flex;align-items:center;gap:6px;text-transform:none;font-size:13px;margin:0;cursor:pointer">
        <input type="checkbox" id="chk-debug" style="width:auto"> Show private debug panel (justification &amp; scores)
      </label>
    </div>
    <div class="row" style="margin-top:16px">
      <button id="btn-start">Start Interview Session</button>
      <span id="start-status" class="small muted"></span>
    </div>
  </section>

  <!-- STEP 3: LIVE INTERVIEW -->
  <section id="step-interview" class="card hidden">
    <div class="row" style="justify-content:space-between;margin-bottom:14px">
      <div>
        <h2 style="margin:0" id="int-title">Interview Session</h2>
        <div class="small muted" id="int-meta"></div>
      </div>
      <div class="row">
        <div id="timer" class="timer">15:00</div>
        <button id="btn-cancel" class="danger">Cancel / End Interview</button>
      </div>
    </div>

    <div class="grid2" style="grid-template-columns:2fr 1fr">
      <div>
        <div id="chat" class="chat"></div>

        <div id="answer-controls" style="margin-top:14px;border-top:1px solid var(--line);padding-top:14px">
          <div class="row" style="margin-bottom:10px">
            <button id="btn-record">Start Voice Answer (Parakeet STT)</button>
            <span id="rec-status" class="small muted"></span>
          </div>
          <textarea id="in-text-answer" placeholder="Or type your answer here (useful for quick testing or quiet rooms)..."></textarea>
          <div class="row" style="margin-top:8px">
            <button id="btn-send-text" class="ghost">Send Text Answer</button>
            <span id="turn-status" class="small muted"></span>
          </div>
        </div>

        <div id="ended-banner" class="hidden" style="margin-top:14px">
          <div class="alert ok" id="ended-msg">Interview completed.</div>
          <div class="row">
            <button id="btn-report" class="ok">Generate Final Report</button>
            <button id="btn-new" class="ghost">Start Another Interview</button>
          </div>
        </div>
      </div>

      <div>
        <label>Question Plan</label>
        <div id="plan-list" class="plan-list"></div>
        <div id="debug-panel" class="hidden" style="margin-top:14px">
          <label>Private Debug (Never Shown to Candidate)</label>
          <div id="debug-content" class="debug-box">Waiting for turn...</div>
        </div>
      </div>
    </div>
  </section>

  <!-- STEP 4: FINAL REPORT -->
  <section id="step-report" class="card hidden">
    <div class="row" style="justify-content:space-between">
      <h2 style="margin:0">Final Interview Report</h2>
      <div class="row">
        <button id="btn-refresh-report" class="ghost small">Regenerate Report</button>
        <button id="btn-restart" class="ghost small">New Session</button>
      </div>
    </div>
    <div id="report-body" style="margin-top:14px"></div>
  </section>
</div>

<script>
const $ = id => document.getElementById(id);
let selectedFile = null;
let resumeProfile = null;
let session = null;
let timerInterval = null;
let remainingSeconds = 0;
let mediaRecorder = null;
let audioChunks = [];
let recStartMs = 0;
let recTick = null;
let lastPromptReadyMs = null;

function esc(s){
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmtTime(sec){
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60), r = s % 60;
  return `${String(m).padStart(2,'0')}:${String(r).padStart(2,'0')}`;
}
function setDur(m){ $('in-duration').value = m; }
function showAlert(msg, kind='err'){
  $('global-alert').innerHTML = msg ? `<div class="alert ${kind}">${esc(msg)}</div>` : '';
}

async function checkHealth(){
  try {
    const r = await fetch('/health');
    const d = await r.json();
    const lfmOk = d.lfm3 && d.lfm3.reachable;
    $('dot-lfm').className = 'dot ' + (lfmOk ? 'ok' : 'bad');
    $('lbl-lfm').textContent = lfmOk ? 'LFM3-Omni-2B: online' : 'LFM3-Omni-2B: offline (start llama serve)';
    $('dot-stt').className = 'dot ' + (d.stt && d.stt.loaded ? 'ok' : 'warn');
    $('lbl-stt').textContent = d.stt && d.stt.loaded ? 'Parakeet STT: loaded' : 'Parakeet STT: lazy (loads on 1st voice)';
  } catch {
    $('dot-lfm').className = 'dot bad';
  }
}
checkHealth();
setInterval(checkHealth, 15000);

// Resume drag & drop
const drop = $('drop'), fileIn = $('resume-file');
drop.addEventListener('click', () => fileIn.click());
drop.addEventListener('keydown', e => { if(e.key==='Enter'||e.key===' ') fileIn.click(); });
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', e => {
  e.preventDefault(); drop.classList.remove('over');
  if(e.dataTransfer.files[0]) selectResume(e.dataTransfer.files[0]);
});
fileIn.addEventListener('change', () => { if(fileIn.files[0]) selectResume(fileIn.files[0]); });
function selectResume(f){
  selectedFile = f;
  $('resume-filename').textContent = `${f.name} (${(f.size/1024).toFixed(1)} KB)`;
  $('btn-extract').disabled = false;
  showAlert('');
}

$('btn-extract').addEventListener('click', async () => {
  if(!selectedFile) return;
  showAlert('');
  $('btn-extract').disabled = true;
  $('extract-status').textContent = 'Extracting skills & experience...';
  try {
    const fd = new FormData();
    fd.append('file', selectedFile);
    const r = await fetch('/api/v1/resumes/extract', {method:'POST', body:fd});
    const d = await r.json();
    if(!r.ok){
      const msg = (d.detail && d.detail.message) ? d.detail.message : 'Resume extraction failed.';
      const reasons = (d.detail && d.detail.reasons) ? ' — ' + d.detail.reasons.join(' ') : '';
      showAlert(msg + reasons, 'err');
      $('extract-status').textContent = '';
      $('btn-extract').disabled = false;
      return;
    }
    resumeProfile = d;
    renderResumePreview(d);
    $('step-setup').classList.remove('hidden');
    $('extract-status').textContent = 'Extracted successfully.';
  } catch(e){
    showAlert('Error extracting resume: ' + e.message, 'err');
  } finally {
    $('btn-extract').disabled = false;
  }
});

function renderResumePreview(p){
  const skills = (p.top_skills || []).slice(0, 14).map(s => `<span class="chip">${esc(s)}</span>`).join('');
  const roles = (p.roles || []).map(r =>
    `<li class="small"><b>${esc(r.title || 'Role')}</b>${r.company ? ' at ' + esc(r.company) : ''}${r.dates ? ' <span class="muted">('+esc(r.dates)+')</span>' : ''}</li>`
  ).join('');
  $('resume-preview').innerHTML = `
    <div class="alert ok">
      <b>${esc(p.candidate_name || 'Candidate')}</b> &middot; ${Number(p.total_experience_years||0).toFixed(1)} yrs experience
      <div style="margin-top:6px">${skills || '<span class="muted small">No skills matched</span>'}</div>
      ${roles ? `<ul style="margin:8px 0 0 18px;padding:0">${roles}</ul>` : ''}
    </div>`;
  $('resume-preview').classList.remove('hidden');
}

// Start interview session
$('btn-start').addEventListener('click', async () => {
  if(!resumeProfile) return;
  showAlert('');
  $('btn-start').disabled = true;
  $('start-status').textContent = 'Generating resume-grounded question plan & opening question...';
  try {
    const numqVal = $('in-numq').value.trim();
    const debugOn = $('chk-debug').checked;
    const payload = {
      resume_id: resumeProfile.resume_id,
      role: $('in-role').value.trim() || 'Software Engineer',
      level: $('in-level').value,
      interview_type: $('in-type').value,
      duration_minutes: Math.max(2, Math.min(120, parseInt($('in-duration').value || '15', 10))),
      num_questions: numqVal ? parseInt(numqVal, 10) : null,
      voice: $('in-voice').value,
      synthesize_audio: $('chk-tts').checked,
    };
    const r = await fetch(`/api/v1/sessions?include_debug=${debugOn}`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if(!r.ok){
      showAlert((d.detail && d.detail.message) || 'Could not start session.', 'err');
      return;
    }
    session = d;
    enterInterviewUI(d, debugOn);
  } catch(e){
    showAlert('Failed to start interview: ' + e.message, 'err');
  } finally {
    $('btn-start').disabled = false;
    $('start-status').textContent = '';
  }
});

function enterInterviewUI(s, debugOn){
  $('step-resume').classList.add('hidden');
  $('step-setup').classList.add('hidden');
  $('step-report').classList.add('hidden');
  $('step-interview').classList.remove('hidden');
  $('answer-controls').classList.remove('hidden');
  $('ended-banner').classList.add('hidden');
  $('btn-cancel').disabled = false;
  $('chat').innerHTML = '';

  $('int-title').textContent = `${s.role} (${s.level} · ${s.interview_type})`;
  $('int-meta').textContent = `Session ${s.session_id} · ${s.duration_minutes} min · ${s.num_questions} planned topics`;
  $('debug-panel').classList.toggle('hidden', !debugOn);

  renderPlan(s.plan.items, 0);
  appendTurn(s.opening_turn, true);
  if(debugOn) updateDebug({opening: s.opening_turn.debug, session: s.debug});

  startCountdown(s.remaining_seconds);
}

function renderPlan(items, activeIdx){
  $('plan-list').innerHTML = items.map((it, idx) => {
    const cls = idx === activeIdx ? 'plan-item active' : (idx < activeIdx ? 'plan-item done' : 'plan-item');
    return `<div class="${cls}">
      <div><b>${idx+1}. ${esc(it.competency)}</b> <span class="chip">${esc(it.priority)}</span></div>
      <div class="small muted">${esc(it.angle)}</div>
    </div>`;
  }).join('');
}

function startCountdown(remSec){
  if(timerInterval) clearInterval(timerInterval);
  remainingSeconds = remSec;
  const render = () => {
    const el = $('timer');
    el.textContent = fmtTime(remainingSeconds);
    el.className = 'timer' + (remainingSeconds <= 0 ? ' bad' : remainingSeconds <= 120 ? ' warn' : '');
  };
  render();
  timerInterval = setInterval(() => {
    if(remainingSeconds > 0){
      remainingSeconds = Math.max(0, remainingSeconds - 1);
      render();
      if(remainingSeconds === 0){
        showAlert('Configured interview duration reached. Submit your current answer or click Cancel / End Interview to view your report.', 'info');
      }
    }
  }, 1000);
}

function appendTurn(turn, autoPlay=false){
  const div = document.createElement('div');
  div.className = 'bubble ' + turn.role;
  const tag = turn.role === 'interviewer'
    ? `Vernita ${turn.action ? '· ' + turn.action : ''}`
    : 'You';
  let metricsHtml = '';
  if(turn.role === 'candidate' && turn.metrics){
    const m = turn.metrics;
    metricsHtml = `<div style="margin-top:8px">
      <span class="chip">${m.word_count} words</span>
      ${m.wpm != null ? `<span class="chip">${m.wpm} WPM</span>` : ''}
      <span class="chip ${m.total_fillers > 3 ? 'warn' : ''}">${m.total_fillers} fillers</span>
      ${m.pauses_over_2s ? `<span class="chip warn">${m.pauses_over_2s} pauses &gt;2s</span>` : ''}
      ${m.response_latency_s != null ? `<span class="chip">${m.response_latency_s}s latency</span>` : ''}
    </div>`;
  }
  const audioId = turn.audio_url ? `aud-${turn.turn_index}` : '';
  div.innerHTML = `
    <div class="meta"><span>${esc(tag)}</span><span>Topic ${turn.plan_index + 1}${turn.is_followup ? ' (follow-up)' : ''}</span></div>
    <div>${esc(turn.text)}</div>
    ${metricsHtml}
    ${turn.audio_url ? `<audio id="${audioId}" controls src="${esc(turn.audio_url)}"></audio>` : ''}
  `;
  $('chat').appendChild(div);
  $('chat').scrollTop = $('chat').scrollHeight;

  if(turn.role === 'interviewer'){
    if(audioId){
      const aud = $(audioId);
      aud.addEventListener('ended', () => { lastPromptReadyMs = Date.now(); });
      if(autoPlay){
        aud.play().catch(() => { lastPromptReadyMs = Date.now(); });
      } else {
        lastPromptReadyMs = Date.now();
      }
    } else {
      lastPromptReadyMs = Date.now();
    }
  }
}

function updateDebug(obj){
  $('debug-content').textContent = JSON.stringify(obj, null, 2);
}

function setBusy(busy, msg=''){
  $('btn-record').disabled = busy;
  $('btn-send-text').disabled = busy;
  $('in-text-answer').disabled = busy;
  $('turn-status').textContent = msg;
}

function handleTurnStep(res){
  appendTurn(res.candidate_turn, false);
  appendTurn(res.interviewer_turn, true);
  renderPlan(session.plan.items, res.plan_index);
  remainingSeconds = res.remaining_seconds;
  if($('chk-debug').checked && res.debug){
    updateDebug(res.debug);
  }
  if(res.status !== 'active'){
    finishInterviewUI(res.end_reason || 'completed');
  }
}

function finishInterviewUI(reason){
  if(timerInterval) clearInterval(timerInterval);
  $('answer-controls').classList.add('hidden');
  $('ended-banner').classList.remove('hidden');
  $('btn-cancel').disabled = true;
  const labels = {
    plan_exhausted: 'All planned interview topics have been covered.',
    duration_elapsed: 'The configured interview duration has completed.',
    user_cancelled: 'Interview ended early by user.',
  };
  $('ended-msg').textContent = labels[reason] || 'Interview finished.';
}

// Text Answer Submit
$('btn-send-text').addEventListener('click', async () => {
  const txt = $('in-text-answer').value.trim();
  if(!txt || !session) return;
  showAlert('');
  setBusy(true, 'Evaluating answer & generating next turn...');
  const latency = lastPromptReadyMs ? Math.max(0, (Date.now() - lastPromptReadyMs) / 1000) : null;
  try {
    const r = await fetch(`/api/v1/sessions/${session.session_id}/answer/text`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        answer_text: txt,
        response_latency_s: latency != null ? Number(latency.toFixed(2)) : null,
        synthesize_audio: $('chk-tts').checked,
        include_debug: $('chk-debug').checked,
      }),
    });
    const d = await r.json();
    if(!r.ok){
      showAlert((d.detail && d.detail.message) || 'Failed to submit answer.', 'err');
      return;
    }
    $('in-text-answer').value = '';
    handleTurnStep(d);
  } catch(e){
    showAlert('Error submitting answer: ' + e.message, 'err');
  } finally {
    setBusy(false, '');
  }
});

// Voice Recording (Parakeet STT)
$('btn-record').addEventListener('click', async () => {
  if(!session) return;
  if(mediaRecorder && mediaRecorder.state === 'recording'){
    mediaRecorder.stop();
    return;
  }
  showAlert('');
  try {
    const stream = await navigator.mediaDevices.getUserMedia({audio:true});
    const latency = lastPromptReadyMs ? Math.max(0, (Date.now() - lastPromptReadyMs) / 1000) : null;
    audioChunks = [];
    mediaRecorder = new MediaRecorder(stream);
    mediaRecorder.ondataavailable = e => { if(e.data.size > 0) audioChunks.push(e.data); };
    mediaRecorder.onstop = async () => {
      clearInterval(recTick);
      stream.getTracks().forEach(t => t.stop());
      $('btn-record').classList.remove('rec');
      $('btn-record').textContent = 'Start Voice Answer (Parakeet STT)';
      $('rec-status').textContent = '';

      const blob = new Blob(audioChunks, {type: mediaRecorder.mimeType || 'audio/webm'});
      setBusy(true, 'Transcribing with Parakeet STT, evaluating & synthesizing reply...');
      try {
        const fd = new FormData();
        fd.append('file', blob, 'answer.webm');
        if(latency != null) fd.append('response_latency_s', latency.toFixed(2));
        fd.append('synthesize_audio', String($('chk-tts').checked));
        fd.append('include_debug', String($('chk-debug').checked));
        const r = await fetch(`/api/v1/sessions/${session.session_id}/answer/audio`, {
          method: 'POST', body: fd,
        });
        const d = await r.json();
        if(!r.ok){
          showAlert((d.detail && d.detail.message) || 'Audio turn failed.', 'err');
          return;
        }
        handleTurnStep(d);
        checkHealth();
      } catch(e){
        showAlert('Audio upload failed: ' + e.message, 'err');
      } finally {
        setBusy(false, '');
      }
    };
    recStartMs = Date.now();
    mediaRecorder.start();
    $('btn-record').classList.add('rec');
    $('btn-record').textContent = 'Stop & Submit Recording';
    $('btn-send-text').disabled = true;
    recTick = setInterval(() => {
      $('rec-status').textContent = `Recording... ${((Date.now() - recStartMs)/1000).toFixed(1)}s`;
    }, 200);
  } catch(e){
    showAlert('Microphone access error: ' + e.message, 'err');
  }
});

// Cancel / End Interview
$('btn-cancel').addEventListener('click', async () => {
  if(!session) return;
  const reason = remainingSeconds <= 0 ? 'duration_elapsed' : 'user_cancelled';
  try {
    const r = await fetch(`/api/v1/sessions/${session.session_id}/cancel?reason=${reason}`, {method:'POST'});
    const d = await r.json();
    if(r.ok) finishInterviewUI(d.end_reason);
  } catch(e){
    showAlert('Cancel failed: ' + e.message, 'err');
  }
});

// Report
async function loadReport(force=false){
  if(!session) return;
  showAlert('');
  $('step-report').classList.remove('hidden');
  $('report-body').innerHTML = '<p class="muted">Generating interview report (computing metrics, better answers, and executive summary)...</p>';
  try {
    const r = await fetch(`/api/v1/sessions/${session.session_id}/report?force_refresh=${force}`);
    const rep = await r.json();
    if(!r.ok){
      showAlert((rep.detail && rep.detail.message) || 'Report generation failed.', 'err');
      return;
    }
    renderReport(rep);
  } catch(e){
    showAlert('Error loading report: ' + e.message, 'err');
  }
}

$('btn-report').addEventListener('click', () => loadReport(false));
$('btn-refresh-report').addEventListener('click', () => loadReport(true));

function resetApp(){
  if(timerInterval) clearInterval(timerInterval);
  session = null;
  $('step-interview').classList.add('hidden');
  $('step-report').classList.add('hidden');
  $('step-resume').classList.remove('hidden');
  if(resumeProfile) $('step-setup').classList.remove('hidden');
  showAlert('');
}
$('btn-new').addEventListener('click', resetApp);
$('btn-restart').addEventListener('click', resetApp);

function renderTrendSVG(points){
  if(!points || !points.length) return '<p class="muted small">No answered questions yet.</p>';
  const w = 520, h = 130, pad = 26;
  const xStep = points.length > 1 ? (w - 2*pad) / (points.length - 1) : 0;
  const coords = points.map((p, i) => {
    const x = points.length > 1 ? pad + i * xStep : w / 2;
    const y = h - pad - ((p.average_score - 1) / 4) * (h - 2*pad);
    return {x, y, p};
  });
  const poly = coords.map(c => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  const dots = coords.map(c =>
    `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="5" fill="#818cf8"/>
     <text x="${c.x.toFixed(1)}" y="${(c.y-9).toFixed(1)}" text-anchor="middle" fill="#edf2ff" font-size="11">${c.p.average_score}</text>
     <text x="${c.x.toFixed(1)}" y="${h-6}" text-anchor="middle" fill="#94a3b8" font-size="11">Q${c.p.question_number}</text>`
  ).join('');
  return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${w}px;background:#0f162b;border-radius:10px;border:1px solid #243154">
    <line x1="${pad}" y1="${h-pad}" x2="${w-pad}" y2="${h-pad}" stroke="#243154"/>
    ${points.length > 1 ? `<polyline fill="none" stroke="#6366f1" stroke-width="2.5" points="${poly}"/>` : ''}
    ${dots}
  </svg>`;
}

function renderReport(rep){
  const m = rep.session_metrics;
  const dims = Object.entries(rep.dimension_averages || {}).map(([k,v]) => `
    <div class="bar-wrap">
      <div class="bar-label"><span style="text-transform:capitalize">${esc(k)}</span><b>${Number(v).toFixed(2)} / 5</b></div>
      <div class="bar"><i style="width:${Math.min(100, (v/5)*100).toFixed(1)}%"></i></div>
    </div>`).join('');

  const fillers = Object.entries(m.filler_counts || {}).map(([k,v]) =>
    `<span class="chip warn">${esc(k)}: ${v}</span>`).join('') || '<span class="chip ok">None detected</span>';

  const qs = (rep.questions || []).map((q, idx) => `
    <div class="q-card">
      <div class="row" style="justify-content:space-between">
        <div><b>Q${idx+1}: ${esc(q.competency)}</b> <span class="muted small">(${esc(q.angle)})</span> ${q.is_followup ? '<span class="chip">Follow-up</span>' : ''}</div>
        <div><span class="chip ok">Avg ${((q.evaluation.relevance+q.evaluation.structure+q.evaluation.depth+q.evaluation.evidence+q.evaluation.clarity)/5).toFixed(1)}/5</span> <span class="chip">${esc(q.evaluation.demonstrated_level)}</span></div>
      </div>
      <p class="small" style="margin:8px 0 4px"><b>Question:</b> ${esc(q.question)}</p>
      <p class="small muted" style="margin:4px 0 8px"><b>Your Answer:</b> ${esc(q.answer)}</p>
      <div class="row small">
        <span class="chip">Rel ${q.evaluation.relevance}</span>
        <span class="chip">Str ${q.evaluation.structure}</span>
        <span class="chip">Dep ${q.evaluation.depth}</span>
        <span class="chip">Evd ${q.evaluation.evidence}</span>
        <span class="chip">Clr ${q.evaluation.clarity}</span>
        <span class="chip">${q.metrics.word_count} words</span>
        ${q.metrics.wpm != null ? `<span class="chip">${q.metrics.wpm} WPM</span>` : ''}
        <span class="chip">${q.metrics.total_fillers} fillers</span>
        <span class="chip">${q.metrics.pauses_over_2s} pauses &gt;2s</span>
      </div>
      <div class="better"><b>Stronger Model Answer:</b><br>${esc(q.better_answer)}</div>
    </div>`).join('') || '<p class="muted">No answered questions recorded in this session.</p>';

  $('report-body').innerHTML = `
    <div class="grid4">
      <div class="stat"><span class="muted small">Overall Score</span><b>${Number(rep.overall_score).toFixed(2)} / 5</b></div>
      <div class="stat"><span class="muted small">Demonstrated Level</span><b style="text-transform:capitalize">${esc(rep.final_expertise_level)}</b></div>
      <div class="stat"><span class="muted small">Answered Questions</span><b>${m.total_answers}</b></div>
      <div class="stat"><span class="muted small">Avg Pace (WPM)</span><b>${m.avg_wpm != null ? m.avg_wpm : 'N/A'}</b></div>
    </div>

    <div class="alert info" style="margin-top:14px">
      <b>Executive Summary</b>
      <p style="margin:6px 0 0">${esc(rep.overall.summary)}</p>
    </div>

    <div class="grid2" style="margin-top:14px">
      <div class="stat">
        <label>Dimension Averages</label>
        ${dims}
      </div>
      <div class="stat">
        <label>Score Trend Across Questions</label>
        ${renderTrendSVG(rep.score_trend)}
        <div style="margin-top:10px">
          <label>Speech Delivery Metrics (Local)</label>
          <div class="small muted">
            Avg words/answer: <b>${m.avg_words_per_answer}</b> &middot;
            Total fillers: <b>${m.total_fillers}</b> &middot;
            Pauses &gt;2s: <b>${m.total_pauses_over_2s}</b> (longest ${m.longest_pause_s}s)
            ${m.avg_response_latency_s != null ? ` &middot; Avg latency: <b>${m.avg_response_latency_s}s</b>` : ''}
          </div>
          <div style="margin-top:6px">${fillers}</div>
        </div>
      </div>
    </div>

    <div class="grid2" style="margin-top:14px">
      <div class="stat">
        <label>Strengths</label>
        <ul class="small" style="margin:6px 0 0 18px;padding:0">
          ${(rep.overall.strengths||[]).map(s => `<li>${esc(s)}</li>`).join('')}
        </ul>
      </div>
      <div class="stat">
        <label>Top 3 Improvements</label>
        <ol class="small" style="margin:6px 0 0 18px;padding:0">
          ${(rep.overall.top_improvements||[]).map(s => `<li>${esc(s)}</li>`).join('')}
        </ol>
      </div>
    </div>

    <div style="margin-top:18px">
      <h3 style="margin:0 0 8px">Per-Question Review &amp; Stronger Answers</h3>
      ${qs}
    </div>
  `;
}
</script>
</body>
</html>
'''
