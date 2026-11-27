import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api import routes_controls, routes_sessions, sse
from app.config import get_settings
from app.db import init_db

UI_DIR = Path(__file__).parent / "ui"
TEMPLATES_DIR = UI_DIR / "templates"
STATIC_DIR = UI_DIR / "static"

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title="Dubai Business Setup Research Copilot", version="1.0")
    init_db()
    os.makedirs(settings.artifacts_dir, exist_ok=True)

    application.include_router(routes_sessions.router)
    application.include_router(routes_controls.router)
    application.include_router(sse.router)

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    @application.get("/health")
    async def health():
        return {"status": "ok", "settings": settings.safe_dict()}

    @application.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        if (TEMPLATES_DIR / "index.html").exists():
            return templates.TemplateResponse(
                request, "index.html", {"fake_mode": settings.fake_mode}
            )
        return HTMLResponse(PLACEHOLDER_HTML)

    @application.get("/sessions/{session_id}", response_class=HTMLResponse)
    async def session_page(request: Request, session_id: str):
        if (TEMPLATES_DIR / "session.html").exists():
            return templates.TemplateResponse(
                request, "session.html", {"session_id": session_id}
            )
        return HTMLResponse(PLACEHOLDER_HTML)

    return application


PLACEHOLDER_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Research Copilot (W4 placeholder)</title>
<style>
body{font-family:system-ui,Arial,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#1f2933}
h1{color:#0b3d5c;font-size:22px} input,button{font-size:14px;padding:6px 10px;margin:2px}
#topic{width:70%} #log{background:#0f1720;color:#d6e2ee;font:12px/1.5 monospace;height:340px;
overflow:auto;padding:10px;border-radius:6px;white-space:pre-wrap} .row{margin:10px 0}
.note{color:#52606d;font-size:12px} a{color:#0b6e99}
</style></head><body>
<h1>Dubai Business Setup Research Copilot</h1>
<p class="note">Placeholder UI served by W4 until W5's templates land. API docs: <a href="/docs">/docs</a></p>
<div class="row"><input id="topic" value="What licence do I need to sell products online as a freelancer in Dubai">
<input id="constraints" placeholder="constraints, comma separated" value="budget under AED 30,000">
<button onclick="go()">Create + start</button></div>
<div class="row">Session: <b id="sid">-</b> | status: <b id="status">-</b>
 <button onclick="ctl('pause')">Pause</button><button onclick="ctl('resume')">Resume</button>
 <button onclick="ctl('stop')">Stop</button>
 <input id="instr" placeholder="instruction e.g. focus on free zones"><button onclick="ctl('instruction',instr.value)">Send</button>
 <input id="block" placeholder="source_id to block" size="16"><button onclick="ctl('block',block.value)">Block</button></div>
<div id="log"></div>
<div class="row" id="links"></div>
<script>
let sid=null, es=null, last=0;
const log=t=>{const l=document.getElementById('log');l.textContent+=t+"\\n";l.scrollTop=l.scrollHeight;};
async function go(){
  const r=await fetch('/api/sessions',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({topic:topic.value,constraints:constraints.value})});
  const j=await r.json(); if(!r.ok){log('create failed '+JSON.stringify(j));return;}
  sid=j.session_id; last=0; document.getElementById('sid').textContent=sid; links.innerHTML='';
  await fetch('/api/sessions/'+sid+'/start',{method:'POST'}); listen();
}
function listen(){
  if(es) es.close(); es=new EventSource('/api/sessions/'+sid+'/events?after='+last);
  es.onmessage=e=>{const ev=JSON.parse(e.data); last=ev.seq;
    log(String(ev.seq).padStart(3)+' '+ev.type.padEnd(20)+' '+JSON.stringify(ev.payload).slice(0,140));
    if(ev.type==='session_paused') status.textContent='paused';};
  es.addEventListener('end',e=>{const d=JSON.parse(e.data);status.textContent=d.status;es.close();showLinks();});
  status.textContent='running';
}
async function ctl(type,payload){
  if(!sid) return; const r=await fetch('/api/sessions/'+sid+'/controls',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({type,payload:payload||null})});
  const j=await r.json(); log('>> control '+type+' -> '+r.status+' '+JSON.stringify(j).slice(0,120));
  if(r.ok && type==='resume') listen();
}
function showLinks(){links.innerHTML='<a href="/api/sessions/'+sid+'/report" target="_blank">report.md</a> | '+
 '<a href="/api/sessions/'+sid+'/report.pdf" target="_blank">report.pdf</a> | '+
 '<a href="/api/sessions/'+sid+'" target="_blank">state JSON</a>';}
</script></body></html>"""


app = create_app()


if __name__ == "__main__":
    import uvicorn

    s = get_settings()
    uvicorn.run("app.main:app", host=s.app_host, port=s.app_port)
