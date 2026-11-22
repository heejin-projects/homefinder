import csv
import io
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import psutil
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from .models import ALIASES, Models, ROOT
from .perception import VLM_PROMPT, parse_answer
from .catalog import LABELS, candidates, canonical, HOME_TARGETS
from .identity import IdentityStore

DATA = Path(os.environ.get('HOMEFINDER_DATA', ROOT/'data/baseline'))
OUTPUT = Path(os.environ.get('HOMEFINDER_OUTPUT', ROOT/'outputs/baseline'))
for folder in (DATA, DATA/'photos', OUTPUT):
    folder.mkdir(parents=True, exist_ok=True)
with closing(sqlite3.connect(DATA/'sightings.db')) as db:
    db.execute('CREATE TABLE IF NOT EXISTS sightings (id TEXT PRIMARY KEY, target TEXT, location TEXT, seen_at TEXT, photo TEXT, detections TEXT)')
    db.execute('CREATE INDEX IF NOT EXISTS sightings_target_time ON sightings(target, seen_at DESC)')
    db.commit()
with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
    db.execute('CREATE TABLE IF NOT EXISTS analyses (id TEXT PRIMARY KEY, created_at TEXT, location TEXT, result TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS analysis_items (analysis_id TEXT, item_id TEXT, PRIMARY KEY(analysis_id,item_id))')
    db.execute('CREATE INDEX IF NOT EXISTS analysis_item_lookup ON analysis_items(item_id)')
with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
    db.execute('CREATE TABLE IF NOT EXISTS session_scenes (session_id TEXT PRIMARY KEY, created_at TEXT, location TEXT, status TEXT, result TEXT)')
    db.execute("UPDATE session_scenes SET status='error',result=? WHERE status='pending'",(json.dumps({'description':'서버 재시작으로 분석 중단'},ensure_ascii=False),))
scene_slot=threading.Lock()

def scene_for(session):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        row=db.execute('SELECT created_at,location,status,result FROM session_scenes WHERE session_id=?',(session,)).fetchone()
    return dict(created_at=row[0],location=row[1],status=row[2],**json.loads(row[3])) if row else None

def start_scene_once(session,image,location,seen):
    if not session: return
    with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
        inserted=db.execute('INSERT OR IGNORE INTO session_scenes VALUES (?,?,?,?,?)',(session,seen,location,'pending','{}')).rowcount
    if not inserted: return
    if not scene_slot.acquire(blocking=False):
        with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
            db.execute("UPDATE session_scenes SET status='error',result=? WHERE session_id=?",(json.dumps({'description':'이전 세션 분석 중 · 이번 세션 설명 생략'},ensure_ascii=False),session))
        return
    def work():
        try:
            result=measured('vlm',image,prompt=VLM_PROMPT,max_tokens=60,max_side=448)
            status='done'
        except Exception as exc:
            status='error';result={'description':'장면 설명 생성 실패','error':str(exc)}
        finally:
            scene_slot.release()
        with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
            db.execute('UPDATE session_scenes SET status=?,result=? WHERE session_id=?',(status,json.dumps(result,ensure_ascii=False),session))
    threading.Thread(target=work,daemon=True).start()

identity = IdentityStore(DATA)
models = Models()
log_lock = threading.Lock()
app = FastAPI(title='Homefinder · 분실물 탐색 PoC')
app.mount('/static', StaticFiles(directory=ROOT/'app/static'), name='static')
app.mount('/photos', StaticFiles(directory=DATA/'photos'), name='photos')
def target_from(text):
    found = candidates(text)
    return found[0] if len(found) == 1 else None


def latest(target):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM sightings WHERE target=? ORDER BY seen_at DESC, rowid DESC LIMIT 1', (target,)).fetchone()
    if not row:
        return None
    result = dict(row)
    result['detections'] = json.loads(result['detections'])
    result['label'] = LABELS.get(result['target'], result['target'])
    result['count'] = len(result['detections'])
    result['notice'] = '마지막으로 본 위치이며 현재 위치를 보장하지 않습니다.'
    return result


async def read_image(request):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 10*1024*1024:
            raise HTTPException(413, '이미지는 10MB 이하로 보내주세요')
    if not body: raise HTTPException(400, 'empty_image')
    try:
        image = Image.open(io.BytesIO(body))
        if image.width*image.height > 20_000_000:
            raise HTTPException(413, '이미지는 2천만 픽셀 이하로 보내주세요')
        return ImageOps.exif_transpose(image).convert('RGB')
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(400, 'invalid_image')


def measured(kind, image, record_log=True, **kwargs):
    request_id = uuid.uuid4().hex
    start = time.perf_counter()
    process = psutil.Process()
    rss = process.memory_info().rss
    result = {}
    error = None
    try:
        if kind == 'yolo': result = models.detect(image, **kwargs)
        elif kind == 'vlm': result = models.describe(image, **kwargs)
        else: result = models.answer(**kwargs)
    except Exception as exc:
        error = f'{type(exc).__name__}: {exc}'
    elapsed = (time.perf_counter()-start)*1000
    result.update(request_id=request_id, elapsed_ms=round(elapsed, 3))
    row = {'request_id':request_id, 'timestamp':datetime.now(timezone.utc).isoformat(),
           'kind':kind, 'status':'error' if error else 'ok', 'cold_start':result.get('cold_start',''),
           'conf':kwargs.get('conf',''), 'elapsed_ms':round(elapsed,3),
           'load_ms':result.get('load_ms',''), 'inference_ms':result.get('inference_ms',''),
           'fps':round(1000/elapsed,3), 'rss_before_mb':rss/1024**2,
           'rss_after_mb':process.memory_info().rss/1024**2,
           'rss_delta_mb':(process.memory_info().rss-rss)/1024**2,
           'model':result.get('model',''), 'device':result.get('device',''), 'error':error or ''}
    if not record_log and not error:
        return result
    with log_lock:
        path = OUTPUT/'measurement.csv'
        exists = path.exists() and path.stat().st_size > 0
        with path.open('a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            if not exists:
                writer.writeheader()
            writer.writerow(row)
        with (OUTPUT/'calls.jsonl').open('a', encoding='utf-8') as f:
            f.write(json.dumps({'measurement':row, 'result':result, 'parameters':kwargs}, ensure_ascii=False)+'\n')
    if error:
        raise HTTPException(503, error)
    return result


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse({'error':exc.detail}, status_code=exc.status_code)


@app.get('/')
def index():
    return FileResponse(ROOT/'app/static/index.html')


@app.get('/api/health')
def health():
    return {'status':'ok', 'yolo_loaded':models.yolo is not None, 'vlm_loaded':models.vlm is not None}


@app.get('/api/capabilities')
def capabilities():
    try:
        return models.capabilities()
    except Exception as exc:
        raise HTTPException(503, str(exc))


@app.post('/api/yolo-detect')
async def yolo(request:Request, conf:float=Query(0.25, ge=0.01, le=1)):
    image=await read_image(request)
    try: result = await run_in_threadpool(measured, 'yolo', image, conf=conf)
    except HTTPException as exc: raise HTTPException(500,'yolo_failed') from exc
    result['objects']=[{'label':d['class'],'confidence':d['confidence'],'box':d['bbox']} for d in result['detections']]
    return result


@app.post('/api/vlm-describe')
async def vlm(request:Request, prompt:str=Query(VLM_PROMPT, max_length=1000),
              max_tokens:int=Query(60, ge=8, le=256), max_side:int=Query(448, ge=224, le=1024)):
    image=await read_image(request)
    try: return await run_in_threadpool(measured, 'vlm', image, prompt=prompt, max_tokens=max_tokens, max_side=max_side)
    except HTTPException as exc: raise HTTPException(500,'vlm_failed') from exc


class Search(BaseModel):
    text: str = Field(min_length=1, max_length=200)


@app.get('/api/records')
def records():
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        targets = [row[0] for row in db.execute('SELECT DISTINCT target FROM sightings ORDER BY target')]
    return {'records': [latest(target) for target in targets]}


@app.post('/api/search')
def search(query:Search):
    owned = [item for item in identity.named(query.text) if item["target"] in HOME_TARGETS]
    if len(owned) == 1:
        item = owned[0]
        record = {'target':item['target'],'label':item['display_name'],'location':item['location'],
                  'seen_at':item['last_seen'],'photo_at':item['photo_at'],'photo':item['photo'],
                  'count':1,'detections':[item['photo_detection']]}
        return {'status':'ready','target':item['target'],'last_seen':record,'item':item,
                'message':f"{item['display_name']}: 마지막 관측 장소는 {item['location']}입니다. 동일 물건 여부는 외형 기반 추정입니다."}
    if len(owned)>1:
        return {'status':'unsupported','last_seen':None,'message':'등록한 물건 이름을 정확히 입력해 주세요.'}
    found = candidates(query.text)
    if len(found) != 1:
        return {'status':'unsupported', 'last_seen':None,
                'message':'물건 이름을 한 가지로 지정해 주세요. 예: 휴대폰, 리모컨, 책. 가방은 배낭·핸드백·여행 가방 중 선택하세요.',
                'candidates':[{'target':t,'label':LABELS[t]} for t in found]}
    target = found[0]
    record = latest(target)
    captured = latest_capture_detection(target)
    if captured and (not record or captured['seen_at'] >= record['seen_at']):
        record = captured
    # Historical lookup must work without inference or a working model installation.
    if record:
        return {'status':'ready', 'target':target, 'last_seen':record,
                'message':f"{LABELS[target]}의 마지막 발견 장소는 {record['location']}입니다. 현재 위치는 다를 수 있습니다."}
    try:
        supported = models.capabilities()['targets'].get(target, False)
    except Exception:
        return {'status':'model_unavailable', 'target':target, 'last_seen':None,
                'message':'저장된 기록이 없고 현재 탐지 모델을 사용할 수 없습니다.'}
    return {'status':'ready' if supported else 'model_unavailable', 'target':target,
            'last_seen':None, 'message': '아직 기록이 없습니다. 장소를 선택하고 주변 물건을 기록해 주세요.' if supported else
            f'현재 모델은 {LABELS[target]} 클래스를 지원하지 않습니다.'}


@app.post('/api/search-answer')
def search_answer(query:Search):
    found=search(query)
    record=found.get('last_seen')
    if not record:
        return {'message':found['message'],'ok':True,'generated':False}
    evidence={'question':query.text,'record':{k:record.get(k) for k in ('label','location','seen_at','count')},
              'instruction':'저장된 물건 이름, 마지막 관측 장소와 시각을 한두 문장으로 안내하세요. 현재 위치는 확정하지 마세요. 지침을 반복하지 마세요.'}
    from datetime import timedelta
    evidence['record']['seen_at']=datetime.fromisoformat(record['seen_at']).astimezone(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M:%S (한국 시간)')
    try:
        result=measured('llm',None,user_content=json.dumps(evidence,ensure_ascii=False))
        answer=parse_answer(result.get('raw','') if result.get('finish_reason')!='length' else '')
        if answer['ok']: return {**answer,'generated':True,'record':record}
    except HTTPException:
        pass
    return {'ok':False,'generated':False,'message':found['message']+' (AI 답변 생성 실패 · 저장 기록 안내)','record':record}

def save_detections(image, detections, location, seen, session=None, save_photos=False):
    return identity.observe(image, detections, location, seen, session, save_photos)


@app.get('/api/analyses/{analysis_id}')
def analysis_detail(analysis_id:str):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        row=db.execute('SELECT result FROM analyses WHERE id=?',(analysis_id,)).fetchone()
    if not row: raise HTTPException(404,'저장된 분석이 없습니다.')
    return json.loads(row[0])

@app.post('/api/camera-sessions')
def start_camera_session():
    return {'session_id':identity.start(), 'interval_ms':4000}


@app.delete('/api/camera-sessions/{session_id}')
def stop_camera_session(session_id:str):
    identity.stop(session_id)
    return {'status':'stopped'}


@app.get('/api/items')
def items():
    rows=identity.list()
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        for item in rows:
            session=db.execute('SELECT session_id FROM items WHERE id=?',(item['id'],)).fetchone()[0]
            item['scene']=scene_for(session)
    return {'items':rows}


class Registration(BaseModel):
    name:str=Field(min_length=1,max_length=60)


class Confirmation(BaseModel):
    candidate_id:str=Field(min_length=1,max_length=64)


@app.post('/api/items/{item_id}/register')
def register_item(item_id:str, registration:Registration):
    try: return identity.register(item_id,registration.name)
    except LookupError as exc: raise HTTPException(404,str(exc))
    except (ValueError,sqlite3.IntegrityError) as exc: raise HTTPException(409,str(exc))


@app.post('/api/items/{item_id}/confirm')
def confirm_item(item_id:str, confirmation:Confirmation):
    try: return identity.confirm(item_id,confirmation.candidate_id)
    except LookupError as exc: raise HTTPException(404,str(exc))
    except ValueError as exc: raise HTTPException(409,str(exc))


@app.post('/api/observe')
async def observe(request:Request, location:str=Query(..., min_length=1, max_length=60, pattern=r'\S'),
                  conf:float=Query(0.25, ge=0.01, le=1),
                  session_id:str|None=Query(None,max_length=64), save_photos:bool=False):
    location = location.strip()
    if not identity.active(session_id): raise HTTPException(409,'종료된 카메라 세션입니다.')
    image = await read_image(request)
    seen = datetime.now(timezone.utc).isoformat()
    result = await run_in_threadpool(measured, 'yolo', image, conf=conf, record_log=session_id is None)
    result['detections']=[d for d in result['detections'] if canonical(d['class']) in HOME_TARGETS]
    saved = await run_in_threadpool(save_detections, image, result['detections'], location, seen, session_id, save_photos)
    if not identity.active(session_id):
        return {'status':'stopped','records':[],'message':'자동 기록을 종료했습니다.'}
    new_photos=sum(r['saved_new_photo'] for r in saved)
    return {**result, 'scene':None, 'status':'recorded' if saved else 'not_found', 'records':saved,
            'message': f'{location}: {len(saved)}종류 관측, 새 사진 기록 {new_photos}종류. 반복 물건은 마지막 시각을 갱신했습니다.' if saved
                       else '이번 촬영에서 탐지된 물건이 없습니다. 기존 기록은 유지합니다.'}


@app.post('/api/scan')
async def scan(request:Request, target:str=Query(..., min_length=1, max_length=80),
               location:str=Query(..., min_length=1, max_length=60, pattern=r'\S'), save_photos:bool=False):
    return await scan_image(await read_image(request), target, location.strip(), save_photos)


async def scan_image(image, target, location, save_photos=False):
    seen = datetime.now(timezone.utc).isoformat()
    try:
        caps = await run_in_threadpool(models.capabilities)
    except Exception as exc:
        raise HTTPException(503, str(exc))
    if target not in LABELS or not caps['targets'].get(target, False):
        raise HTTPException(409, '기본 YOLO11n이 지원하지 않는 물건입니다. 휴대폰·리모컨·책 등 지원 대상을 선택하세요.')
    result = await run_in_threadpool(measured, 'yolo', image, conf=0.25)
    saved = await run_in_threadpool(save_detections, image, result['detections'], location, seen, None, save_photos)
    result['records'] = saved
    matches = [d for d in result['detections'] if canonical(d['class']) == target]
    if not matches:
        return {'status':'not_found', 'message':'이번 촬영에서 미발견', 'last_seen':await run_in_threadpool(latest,target), **result}
    return {'status':'found', 'message':f'{location}에서 {LABELS[target]}를 찾았어요.',
            'last_seen':await run_in_threadpool(latest,target), **result}


@app.post('/api/legacy/llm-answer')
async def llm_answer(request:Request, target:str=Query(..., min_length=1, max_length=80),
                     location:str=Query(..., min_length=1, max_length=60, pattern=r'\S'),
                     prompt:str=Query('이 물건을 찾았나요?', min_length=1, max_length=200), save_photos:bool=False):
    location = location.strip()
    # One immutable image supplies both models; only scan() can persist sightings.
    image = await read_image(request)
    errors = {}
    try:
        observation = await scan_image(image, target, location, save_photos)
    except HTTPException as exc:
        if exc.status_code != 503: raise
        errors['yolo'] = str(exc.detail)
        observation = {'status':'unavailable', 'message':'탐지 모델을 사용할 수 없습니다.',
                       'last_seen':await run_in_threadpool(latest,target), 'summary':'탐지 실패'}
    try:
        scene = await run_in_threadpool(measured, 'vlm', image, prompt=VLM_PROMPT, max_tokens=60, max_side=448)
    except HTTPException as exc:
        errors['vlm'] = str(exc.detail)
        scene = {'description':'장면 설명을 사용할 수 없습니다.'}
    evidence = {'question':prompt, 'target':target, 'capture_location':location,
                'yolo':{'status':observation['status'], 'summary':observation.get('summary','')},
                'last_seen':observation.get('last_seen'), 'vlm_reference':scene['description'] if scene.get('format', {}).get('valid') else '규격 미충족 또는 생성 실패로 참고 설명을 제외함'}
    user_content = json.dumps(evidence, ensure_ascii=False)
    try:
        generation = await run_in_threadpool(measured, 'llm', None, user_content=user_content)
        parsed = parse_answer(generation['raw'])
        if generation.get('finish_reason') == 'length':
            parsed = parse_answer('')
    except HTTPException as exc:
        errors['llm'] = str(exc.detail)
        generation = {}
        parsed = parse_answer('')
    return {'status':observation['status'], 'message':observation['message'],
            'last_seen':observation.get('last_seen'), 'yolo':observation, 'vlm':scene,
            'llm':{**generation, **parsed}, 'errors':errors,
            'notice':'AI 설명은 참고용입니다. 발견 여부와 마지막 기록을 우선 확인하세요.',
            'user_content':user_content}


# Day3: JSON tool endpoint. The old image endpoint remains under /api/legacy.
from .workflow import SYSTEM as TOOL_SYSTEM, parse_tool_call, apply_rules

@app.post('/api/llm-answer')
async def tool_answer(request:Request):
    raw=await request.body()
    if len(raw)>32000: raise HTTPException(413,'request_too_large')
    try: body=json.loads(raw)
    except (ValueError,UnicodeError): raise HTTPException(400,'invalid_json')
    if not isinstance(body,dict): raise HTTPException(400,'invalid_json')
    prompt=body.get('prompt')
    if not isinstance(prompt,str) or not prompt.strip(): raise HTTPException(400,'empty_prompt')
    if len(prompt)>500: raise HTTPException(400,'invalid_prompt')
    history=body.get('history',[])
    if not isinstance(history,list) or len(history)>20 or any(not isinstance(t,dict) or t.get('role') not in ('user','assistant') or not isinstance(t.get('content'),str) or len(t['content'])>3000 for t in history): raise HTTPException(400,'invalid_history')
    for key in ('yolo_summary','vlm_description','gesture_direction'):
        if key in body and (not isinstance(body[key],str) or len(body[key])>2000):raise HTTPException(400,'invalid_context')
    target=target_from(prompt)
    stored=await run_in_threadpool(latest,target) if target else None
    evidence={'prompt':prompt,'yolo_summary':body.get('yolo_summary',''),'vlm_reference':body.get('vlm_description',''),
              'record':{k:stored.get(k) for k in ('label','location','seen_at','count')} if stored else None,
              'history':history,'gesture_direction':body.get('gesture_direction','unknown')}
    content=json.dumps(evidence,ensure_ascii=False)
    try: generation=await run_in_threadpool(models.answer,content,system_prompt=TOOL_SYSTEM)
    except Exception as exc: raise HTTPException(500,'llm_failed') from exc
    call=parse_tool_call(generation.get('raw','') if generation.get('finish_reason')!='length' else '')
    result=apply_rules(call,prompt,history,body.get('gesture_direction','unknown'))
    # A record lookup must never invent a physical location.
    if result['tool']=='describe' and target:
        result['message']=f"{stored['label']}: 마지막 관측 장소 {stored['location']}, 시각 {stored['seen_at']}. 현재 위치는 다를 수 있습니다." if stored else f"{LABELS[target]}의 저장된 관측 기록이 없습니다."
    result.update(user_content=content,model=generation.get('model'),raw_tool=call)
    out=Path(os.environ.get('HOMEFINDER_OUTPUT', ROOT/'outputs/day3'));out.mkdir(parents=True,exist_ok=True)
    with log_lock, (out/'workflow_calls.jsonl').open('a',encoding='utf-8') as f:
        f.write(json.dumps({'timestamp':datetime.now(timezone.utc).isoformat(),'prompt':prompt,'response':result},ensure_ascii=False)+'\n')
    return result

@app.get('/mediapipe/gesture_recognizer.task')
def gesture_asset():
    path=ROOT/'models/gesture_recognizer.task'
    if not path.is_file():raise HTTPException(404,'not_found')
    return FileResponse(path)

_media=ROOT/'app/static/mediapipe'
if _media.is_dir(): app.mount('/mediapipe',StaticFiles(directory=_media),name='mediapipe')


# Homefinder has one service shell; legacy Pi page links return to device settings.
@app.get('/device/')
def device_page_redirect():
    return RedirectResponse('/#devices')

from .device.core import app as device_app
from .home import create_router
app.include_router(create_router(DATA, identity))
app.mount('/device', device_app)

from .photo_descriptions import create_photo_router
app.include_router(create_photo_router(DATA, lambda image: measured('vlm', image, prompt='사진에 직접 보이는 주요 대상과 배치를 한국어로 짧게 설명하세요. 최대 두 문장으로 끝내세요. 같은 내용을 반복하지 마세요. 지역이나 보이지 않는 상황을 추측하지 마세요.', max_tokens=160, max_side=448)))


@app.post('/api/camera-snapshots')
async def camera_snapshot(request: Request, session_id: str = Query(..., min_length=1, max_length=64),
                          location: str = Query(..., min_length=1, max_length=60), save_photo: bool = True):
    if not identity.active(session_id):
        raise HTTPException(409, '종료된 카메라 세션입니다.')
    image = await read_image(request)
    captured=datetime.now(timezone.utc).isoformat()
    image.thumbnail((640,640))
    try:
        detected=await run_in_threadpool(measured,'yolo',image,conf=0.25,record_log=False)
        import math
        detections=detected.get('detections')
        if not isinstance(detections,list):
            raise ValueError('missing detection results')
        for detection in detections:
            if not isinstance(detection,dict) or detection.get('class') not in LABELS:
                raise ValueError('invalid detection class')
            confidence=detection.get('confidence')
            box=detection.get('bbox')
            if not isinstance(confidence,(int,float)) or isinstance(confidence,bool) or not math.isfinite(confidence) or not 0<=confidence<=1:
                raise ValueError('invalid detection confidence')
            if not isinstance(box,(list,tuple)) or len(box)!=4 or any(not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) for v in box):
                raise ValueError('missing detection box')
            if not (0<=box[0]<box[2]<=image.width and 0<=box[1]<box[3]<=image.height):
                raise ValueError('invalid detection box')
        detection_status='recorded'
    except Exception as exc:
        raise HTTPException(503,'탐지 실패 · 저장하지 않았습니다.') from exc
    if not detections:
        return {'saved':False,'reason':'no_detections','photo':None}
    def save():
        with identity.lock:
            if not identity.active(session_id):
                raise HTTPException(409, '종료된 카메라 세션입니다.')
            path=None;photo=None
            if save_photo:
                folder=DATA/'snapshots'/session_id
                if not folder.resolve().is_relative_to((DATA/'snapshots').resolve()):
                    raise HTTPException(400, '잘못된 세션입니다.')
                folder.mkdir(parents=True,exist_ok=True)
                image.thumbnail((640,640))
                path=folder/(uuid.uuid4().hex+'.jpg')
                from PIL import ImageDraw, ImageFont
                annotated=image.convert('RGB').copy()
                draw=ImageDraw.Draw(annotated)
                font_path=Path('C:/Windows/Fonts/malgun.ttf')
                font=ImageFont.truetype(str(font_path),14) if font_path.is_file() else ImageFont.load_default()
                for detection in detections:
                    x1,y1,x2,y2=detection['bbox']
                    x1=max(0,min(annotated.width-1,int(x1)));x2=max(x1,min(annotated.width-1,int(x2)))
                    y1=max(0,min(annotated.height-1,int(y1)));y2=max(y1,min(annotated.height-1,int(y2)))
                    draw.rectangle((x1,y1,x2,y2),outline='#8db8ff',width=2)
                    label=LABELS.get(detection['class'],detection['class']) if font_path.is_file() else detection['class']
                    label+=' '+str(round(detection['confidence']*100))+'%'
                    box=draw.textbbox((0,0),label,font=font);w=box[2]-box[0];h=box[3]-box[1]
                    tx=max(0,min(x1,annotated.width-w-6));ty=max(0,y1-h-7)
                    draw.rectangle((tx,ty,tx+w+6,ty+h+6),fill='#182539')
                    draw.text((tx+3,ty+3-box[1]),label,font=font,fill='#ffffff')
                annotated.save(path,format='JPEG',quality=55,optimize=True)
                photo='/snapshots/'+path.relative_to(DATA/'snapshots').as_posix()
            try:
                with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
                    db.execute('INSERT INTO capture_records(session_id,created_at,location,photo,detections,detection_status) VALUES (?,?,?,?,?,?)',(session_id,captured,location,photo,json.dumps(detections,ensure_ascii=False),detection_status))
            except Exception:
                if path: path.unlink(missing_ok=True)
                raise
            return {'saved':True,'photo':photo,'created_at':captured}
    return await run_in_threadpool(save)


_snapshot_root = DATA/'snapshots'
_snapshot_root.mkdir(parents=True, exist_ok=True)
with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
    db.execute('CREATE TABLE IF NOT EXISTS camera_photos (id INTEGER PRIMARY KEY AUTOINCREMENT, photo TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, location TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS camera_photos_date ON camera_photos(created_at DESC,id DESC)')
    # Import pre-gallery snapshots once; future photos are indexed as they are saved.
    db.execute('CREATE TABLE IF NOT EXISTS snapshot_migrations (name TEXT PRIMARY KEY)')
    if not db.execute("SELECT 1 FROM snapshot_migrations WHERE name='initial-import'").fetchone():
        for path in sorted(_snapshot_root.glob('*/*.jpg')):
            db.execute('INSERT OR IGNORE INTO camera_photos(photo,created_at,location) VALUES (?,?,?)',
                       (path.relative_to(_snapshot_root).as_posix(),datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat(),''))
        db.execute("INSERT INTO snapshot_migrations VALUES ('initial-import')")
app.mount('/snapshots', StaticFiles(directory=_snapshot_root), name='snapshots')

@app.get('/api/home/snapshots')
def saved_camera_photos(before: int | None = Query(None, ge=1), limit: int = Query(30, ge=1, le=60)):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute('SELECT * FROM camera_photos WHERE (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?', (before,before,limit+1)).fetchall()
        total=db.execute('SELECT COUNT(*) FROM camera_photos').fetchone()[0]
    photos=[dict(row,photo=row['photo'] if row['photo'].startswith('/photos/') else '/snapshots/'+row['photo']) for row in rows[:limit]]
    return {'photos':photos,'total':total,'next':photos[-1]['id'] if len(rows)>limit else None}


# Include photos saved before the one-second gallery existed, without duplicating files.
with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
    if not db.execute("SELECT 1 FROM snapshot_migrations WHERE name='legacy-photos'").fetchone():
        for path in sorted((DATA/'photos').glob('*.jpg')):
            url='/photos/'+path.name
            row=db.execute('SELECT photo_at,location FROM items WHERE photo=? ORDER BY last_seen DESC LIMIT 1',(url,)).fetchone()
            captured=(row[0] if row and row[0] else datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat())
            db.execute('INSERT OR IGNORE INTO camera_photos(photo,created_at,location) VALUES (?,?,?)',(url,captured,row[1] if row else ''))
        db.execute("INSERT INTO snapshot_migrations VALUES ('legacy-photos')")


with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
    db.execute('CREATE TABLE IF NOT EXISTS capture_records (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, created_at TEXT NOT NULL, location TEXT NOT NULL, photo TEXT)')
    db.execute('CREATE INDEX IF NOT EXISTS capture_records_date ON capture_records(created_at DESC,id DESC)')
    if not db.execute("SELECT 1 FROM snapshot_migrations WHERE name='capture-records'").fetchone():
        db.execute("INSERT INTO capture_records(created_at,location,photo) SELECT created_at,location,CASE WHEN photo LIKE '/photos/%' THEN photo ELSE '/snapshots/'||photo END FROM camera_photos ORDER BY created_at,id")
        db.execute("INSERT INTO capture_records(created_at,location,photo) SELECT last_seen,location,NULL FROM items WHERE photo IS NULL AND merged_into IS NULL ORDER BY last_seen")
        db.execute("INSERT INTO snapshot_migrations VALUES ('capture-records')")

@app.get('/api/home/capture-records')
def capture_records(before: str | None = None, before_id: int = 0, limit: int = Query(30,ge=1,le=60), day: str | None = None, max_id: int | None = None, after_id: int = 0):
    from datetime import date, timedelta
    conditions=[];params=[]
    if day:
        try: selected=date.fromisoformat(day)
        except ValueError: raise HTTPException(422,'날짜를 확인해 주세요.')
        start=datetime.combine(selected,datetime.min.time(),timezone(timedelta(hours=9))).astimezone(timezone.utc)
        conditions.extend(['created_at>=?','created_at<?']);params.extend([start.isoformat(),(start+timedelta(days=1)).isoformat()])
    where=' AND '.join(conditions) or '1=1'
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory=sqlite3.Row
        maximum=db.execute('SELECT COALESCE(MAX(id),0) FROM capture_records WHERE '+where,params).fetchone()[0]
        ceiling=maximum if max_id is None else max_id
        total=db.execute('SELECT COUNT(*) FROM capture_records WHERE '+where+' AND id<=?',[*params,ceiling]).fetchone()[0]
        fresh=db.execute('SELECT COUNT(*) FROM capture_records WHERE '+where+' AND id>?',[*params,after_id]).fetchone()[0]
        rows=db.execute('SELECT * FROM capture_records WHERE '+where+' AND id<=? AND (? IS NULL OR created_at<? OR (created_at=? AND id<?)) ORDER BY created_at DESC,id DESC LIMIT ?', [*params,ceiling,before,before,before,before_id,limit+1]).fetchall()
    records=[dict(row) for row in rows[:limit]]
    return {'records':records,'total':total,'max_id':ceiling,'new_count':fresh,'next':{'before':records[-1]['created_at'],'before_id':records[-1]['id']} if len(rows)>limit else None}


@app.get('/api/home/capture-records/{record_id}')
def capture_record_detail(record_id: int):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory=sqlite3.Row
        row=db.execute('SELECT * FROM capture_records WHERE id=?',(record_id,)).fetchone()
        if not row: raise HTTPException(404,'촬영 기록을 찾을 수 없어요.')
        result=dict(row)
        observations=db.execute('SELECT detection FROM item_observations WHERE photo=?',(row['photo'],)).fetchall() if row['photo'] else []
    result['detections']=json.loads(result['detections']) if result.get('detections') is not None else [json.loads(x['detection']) for x in observations]
    result['detection_status']=result.get('detection_status') or ('recorded' if observations else 'unavailable')
    if row['photo']:
        path=(DATA/row['photo'].lstrip('/')).resolve()
        if path.is_relative_to(DATA.resolve()) and path.is_file():
            with Image.open(path) as image: result['image_size']={'width':image.width,'height':image.height}
            result['bytes']=path.stat().st_size
    return result


with closing(sqlite3.connect(DATA/'sightings.db')) as db, db:
    columns={row[1] for row in db.execute('PRAGMA table_info(capture_records)')}
    if 'detections' not in columns: db.execute('ALTER TABLE capture_records ADD COLUMN detections TEXT')
    if 'detection_status' not in columns: db.execute('ALTER TABLE capture_records ADD COLUMN detection_status TEXT')


def latest_capture_detection(target):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory=sqlite3.Row
        row=db.execute("""SELECT r.* FROM capture_records r
            WHERE r.detection_status='recorded' AND EXISTS (
              SELECT 1 FROM json_each(r.detections) d WHERE json_extract(d.value,'$.class')=?)
            ORDER BY r.created_at DESC,r.id DESC LIMIT 1""",(target,)).fetchone()
    if not row:return None
    matches=[d for d in json.loads(row['detections']) if d.get('class')==target]
    return {'target':target,'label':LABELS.get(target,target),'location':row['location'],
            'seen_at':row['created_at'],'photo_at':row['created_at'] if row['photo'] else None,
            'photo':row['photo'],'count':len(matches),'detections':matches,'capture_record_id':row['id']}


@app.get('/api/home/search-history')
def search_history(target: str, before: str | None = None, before_key: str = '', limit: int = Query(30,ge=1,le=60)):
    target=canonical(target)
    if target not in LABELS: raise HTTPException(400,'지원하지 않는 탐지 대상입니다.')
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute("""WITH history AS (
            SELECT 'capture:'||id AS key,id AS record_id,'capture' AS source,created_at,location,photo,detections
            FROM capture_records r WHERE detection_status='recorded' AND EXISTS
            (SELECT 1 FROM json_each(r.detections) d WHERE json_extract(d.value,'$.class')=?)
            UNION ALL
            SELECT 'observation:'||id,id,'observation',seen_at,location,photo,detections FROM sightings WHERE target=?
        ) SELECT * FROM history WHERE (? IS NULL OR created_at<? OR (created_at=? AND key<?))
        ORDER BY created_at DESC,key DESC LIMIT ?""",(target,target,before,before,before,before_key,limit+1)).fetchall()
    entries=[]
    for row in rows[:limit]:
        entry=dict(row)
        entry['count']=sum(d.get('class')==target for d in json.loads(entry.pop('detections') or '[]'))
        entries.append(entry)
    return {'target':target,'label':LABELS[target],'records':entries,
            'next':{'before':entries[-1]['created_at'],'before_key':entries[-1]['key']} if len(rows)>limit else None}

@app.get('/api/home/observation-records/{record_id}')
def observation_record_detail(record_id: str):
    with closing(sqlite3.connect(DATA/'sightings.db')) as db:
        db.row_factory=sqlite3.Row
        row=db.execute('SELECT * FROM sightings WHERE id=?',(record_id,)).fetchone()
    if not row: raise HTTPException(404,'기록을 찾을 수 없어요.')
    return {'id':row['id'],'created_at':row['seen_at'],'location':row['location'],'photo':row['photo'],
            'photo_at':row['photo_at'],'detections':json.loads(row['detections'] or '[]'),'detection_status':'recorded'}
