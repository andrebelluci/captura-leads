from __future__ import annotations
import json, sqlite3, threading, time
from datetime import datetime
import requests

MAX_ATTEMPTS = 4
RETRYABLE = {408, 429, 500, 502, 503, 504}
_thread = None
_lock = threading.Lock()

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def db(path):
    c = sqlite3.connect(str(path), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000")
    return c

def build_queue(path, lead_ids, campaign_id="abmsol_gemini_v2"):
    added = 0
    with db(path) as c:
        for lid in dict.fromkeys(map(int, lead_ids)):
            r = c.execute("SELECT analisado_em FROM leads WHERE id=?", (lid,)).fetchone()
            if not r: continue
            priority = 0 if (r["analisado_em"] or "").strip() else 1
            cur = c.execute("""INSERT OR IGNORE INTO gemini_analysis_queue
              (campaign_id,lead_id,priority,status,attempts,next_attempt_epoch,last_error,created_at,updated_at)
              VALUES(?,?,?,'pending',0,0,'',?,?)""", (campaign_id,lid,priority,now(),now()))
            added += cur.rowcount
        c.execute("UPDATE gemini_worker_control SET state='idle',message='Fila preparada',updated_at=? WHERE id=1",(now(),))
    return added

def get_queue_status(path, campaign_id="abmsol_gemini_v2"):
    with db(path) as c:
        counts={r["status"]:r["n"] for r in c.execute(
          "SELECT status,COUNT(*) n FROM gemini_analysis_queue WHERE campaign_id=? GROUP BY status",(campaign_id,))}
        w=c.execute("SELECT state,message FROM gemini_worker_control WHERE id=1").fetchone()
    return {"total":sum(counts.values()),"pending":counts.get("pending",0),
      "processing":counts.get("processing",0),"retry_wait":counts.get("retry_wait",0),
      "succeeded":counts.get("succeeded",0),"failed":counts.get("failed",0),
      "worker_state":w["state"] if w else "idle","worker_message":w["message"] if w else ""}

def get_recent_jobs(path,campaign_id="abmsol_gemini_v2",limit=30):
    with db(path) as c:
        rows=c.execute("""SELECT q.lead_id,l.empresa,l.cidade,q.status,q.attempts,q.last_error,q.updated_at
          FROM gemini_analysis_queue q JOIN leads l ON l.id=q.lead_id
          WHERE q.campaign_id=? ORDER BY q.updated_at DESC,q.id DESC LIMIT ?""",(campaign_id,limit)).fetchall()
    return [dict(r) for r in rows]

def pause_worker(path):
    with db(path) as c:
        c.execute("UPDATE gemini_worker_control SET state='pause_requested',message='Pausa solicitada',updated_at=? WHERE id=1",(now(),))

def retry_failed(path,campaign_id="abmsol_gemini_v2"):
    with db(path) as c:
        cur=c.execute("""UPDATE gemini_analysis_queue SET status='pending',attempts=0,next_attempt_epoch=0,
          last_error='',updated_at=? WHERE campaign_id=? AND status='failed'""",(now(),campaign_id))
        return cur.rowcount

def get_failed_jobs(path, campaign_id="abmsol_gemini_v2"):
    with db(path) as c:
        rows=c.execute("""SELECT q.id queue_id,q.lead_id,l.empresa,l.cidade,q.attempts,
          q.last_error,q.updated_at FROM gemini_analysis_queue q
          JOIN leads l ON l.id=q.lead_id
          WHERE q.campaign_id=? AND q.status='failed'
          ORDER BY q.updated_at DESC,q.id DESC""",(campaign_id,)).fetchall()
    return [dict(r) for r in rows]

def retry_one(path, queue_id, campaign_id="abmsol_gemini_v2"):
    with db(path) as c:
        cur=c.execute("""UPDATE gemini_analysis_queue
          SET status='pending',attempts=0,next_attempt_epoch=0,updated_at=?
          WHERE id=? AND campaign_id=? AND status='failed'""",(now(),int(queue_id),campaign_id))
        return cur.rowcount == 1

def retry_selected(path, queue_ids, campaign_id="abmsol_gemini_v2"):
    ids=list(dict.fromkeys(int(x) for x in queue_ids))
    if not ids: return 0
    changed=0
    with db(path) as c:
        for qid in ids:
            cur=c.execute("""UPDATE gemini_analysis_queue
              SET status='pending',attempts=0,next_attempt_epoch=0,updated_at=?
              WHERE id=? AND campaign_id=? AND status='failed'""",(now(),qid,campaign_id))
            changed += cur.rowcount
    return changed

def _control(c,state,msg):
    c.execute("UPDATE gemini_worker_control SET state=?,message=?,updated_at=? WHERE id=1",(state,msg,now()))

def _call(api_key,model,lead):
    prompt=f"""Você é analista de inteligência comercial da ABMSOL, que ajuda PMEs a melhorar presença digital.
Analise somente as evidências abaixo; não invente fatos. Avaliações indicam reputação, não posição no Google.
Serviços: sites sob medida; presença no Google e nas IAs; sistemas sob medida; suporte de TI;
plano mensal de hospedagem/SSL/backup/pequenos ajustes; Instagram básico (padronização, bio, links e destaques,
sem gestão contínua de conteúdo). Não prometa ranking, vendas ou prazos.
Retorne JSON válido: diagnostico (até 100 palavras), oportunidade (até 60), servico_recomendado,
score (inteiro 0-100 de potencial preliminar), confianca (baixa/media/alta), dados_faltantes (lista),
justificativa_score (até 70 palavras), mensagem (consultiva e curta), pergunta_descoberta.
Empresa: {lead.get('empresa')}; cidade: {lead.get('cidade')}; segmento: {lead.get('segmento')};
telefone: {lead.get('telefone')}; site: {lead.get('site') or 'não identificado'};
nota Google: {lead.get('avaliacao_google')}; avaliações: {lead.get('numero_avaliacoes')};
Maps: {lead.get('perfil_google')}; observações: {lead.get('observacoes')}"""
    u=f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    r=requests.post(u,params={"key":api_key},json={"contents":[{"parts":[{"text":prompt}]}],
      "generationConfig":{"temperature":0.2,"responseMimeType":"application/json"}},timeout=90)
    if r.status_code != 200:
        try: msg=r.json().get("error",{}).get("message",r.text)
        except Exception: msg=r.text
        raise RuntimeError(f"HTTP {r.status_code}: {str(msg)[:1000]}")
    data=json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    data["score"]=max(0,min(100,int(data.get("score",0))))
    return data

def _loop(path,key,model,campaign,batch_size):
    ok_batch=0
    try:
      with db(path) as c: _control(c,"running","Processamento iniciado")
      while True:
        with db(path) as c:
          state=c.execute("SELECT state FROM gemini_worker_control WHERE id=1").fetchone()["state"]
          if state=="pause_requested":
            _control(c,"paused","Pausado pelo usuário"); return
          r=c.execute("""SELECT q.id qid,q.lead_id,q.attempts,l.* FROM gemini_analysis_queue q
            JOIN leads l ON l.id=q.lead_id WHERE q.campaign_id=? AND q.status IN ('pending','retry_wait')
            AND q.next_attempt_epoch<=? ORDER BY q.priority,q.id LIMIT 1""",(campaign,time.time())).fetchone()
          if not r:
            remain=c.execute("""SELECT COUNT(*) n FROM gemini_analysis_queue WHERE campaign_id=?
              AND status IN ('pending','retry_wait','processing')""",(campaign,)).fetchone()["n"]
            future=c.execute("""SELECT MIN(next_attempt_epoch) t FROM gemini_analysis_queue WHERE campaign_id=?
              AND status IN ('pending','retry_wait')""",(campaign,)).fetchone()["t"]
            if not remain: _control(c,"completed","Fila concluída"); return
            if future: _control(c,"waiting_retry","Aguardando retentativa")
            else: _control(c,"idle","Sem tarefa elegível")
            wait=max(1,min(30,(future or time.time()+5)-time.time()))
          else:
            wait=0
            c.execute("UPDATE gemini_analysis_queue SET status='processing',attempts=attempts+1,updated_at=? WHERE id=?",(now(),r["qid"]))
            lead=dict(r)
        if wait:
          time.sleep(wait); continue
        try:
          result=_call(key,model,lead); stamp=now()
          with db(path) as c:
            old=c.execute("SELECT * FROM leads WHERE id=?",(lead["lead_id"],)).fetchone()
            c.execute("""INSERT INTO gemini_analysis_history
              (lead_id,analyzed_at,analysis_version,old_diagnostico,old_score,old_justificativa,old_mensagem,new_result_json,source)
              VALUES(?,?,?,?,?,?,?,?,?)""",(lead["lead_id"],stamp,"abmsol_gemini_v2",old["diagnostico_ia"] or "",
              old["score_ia"],old["justificativa_score"] or "",old["mensagem_ia"] or "",
              json.dumps(result,ensure_ascii=False),"continuous_worker"))
            c.execute("""UPDATE leads SET diagnostico_ia=?,score_ia=?,justificativa_score=?,mensagem_ia=?,
              analisado_em=?,atualizado_em=? WHERE id=?""",(str(result.get("diagnostico","")),result["score"],
              str(result.get("justificativa_score","")),str(result.get("mensagem","")),stamp,stamp,lead["lead_id"]))
            c.execute("UPDATE gemini_analysis_queue SET status='succeeded',last_error='',updated_at=? WHERE id=?",(now(),lead["qid"]))
            _control(c,"running",f"Última concluída: {lead['empresa']}")
          ok_batch+=1
        except Exception as e:
          msg=str(e); code=None
          try: code=int(msg.split("HTTP ",1)[1].split(":",1)[0])
          except Exception: pass
          with db(path) as c:
            attempts=c.execute("SELECT attempts FROM gemini_analysis_queue WHERE id=?",(lead["qid"],)).fetchone()["attempts"]
            transient_network = isinstance(e, requests.exceptions.RequestException)
            if (code in RETRYABLE or transient_network) and attempts<MAX_ATTEMPTS:
              delay=min(300,30*(2**(attempts-1)))
              c.execute("""UPDATE gemini_analysis_queue SET status='retry_wait',next_attempt_epoch=?,last_error=?,updated_at=?
                WHERE id=?""",(time.time()+delay,msg[:1500],now(),lead["qid"]))
              _control(c,"running",f"Retentativa de {lead['empresa']} em {delay}s")
            else:
              c.execute("UPDATE gemini_analysis_queue SET status='failed',last_error=?,updated_at=? WHERE id=?",(msg[:1500],now(),lead["qid"]))
              _control(c,"running",f"Falha registrada: {lead['empresa']}")
        time.sleep(8)
        if ok_batch>=batch_size:
          ok_batch=0
          for _ in range(90):
            with db(path) as c:
              state=c.execute("SELECT state FROM gemini_worker_control WHERE id=1").fetchone()["state"]
              if state=="pause_requested": _control(c,"paused","Pausado pelo usuário"); return
            time.sleep(1)
    except Exception as e:
      with db(path) as c: _control(c,"error",str(e)[:1000])

def start_worker(path,key,model,campaign_id="abmsol_gemini_v2",batch_size=5):
    global _thread
    with _lock:
      if _thread is not None and _thread.is_alive(): return False
      with db(path) as c:
        c.execute("UPDATE gemini_analysis_queue SET status='pending',updated_at=? WHERE campaign_id=? AND status='processing'",(now(),campaign_id))
        _control(c,"running","Processador iniciado")
      _thread=threading.Thread(target=_loop,args=(str(path),key,model,campaign_id,max(1,int(batch_size))),daemon=True)
      _thread.start()
      return True
