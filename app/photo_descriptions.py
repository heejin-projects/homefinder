"""On-demand, cached VLM descriptions of existing saved photos."""
import hashlib
import logging
import re
import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps


def create_photo_router(data, describe):
    router = APIRouter(prefix='/api/home')
    database = data/'sightings.db'
    slot = threading.Lock()
    def connect():
        db = sqlite3.connect(database, timeout=30)
        db.row_factory = sqlite3.Row
        return db
    with closing(connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS photo_descriptions (id TEXT PRIMARY KEY, photo TEXT UNIQUE NOT NULL, photo_at TEXT, status TEXT NOT NULL, description TEXT NOT NULL, updated_at TEXT NOT NULL)')
        db.execute("UPDATE photo_descriptions SET status='error',description='서버가 재시작되어 설명이 중단됐어요. 다시 요청해 주세요.' WHERE status='pending'")
    def photo_for(item_id):
        with closing(connect()) as db:
            if item_id.startswith('capture:'):
                row=db.execute('SELECT photo,created_at AS photo_at FROM capture_records WHERE id=?',(item_id[8:],)).fetchone()
            elif item_id.startswith('observation:'):
                row=db.execute('SELECT photo,photo_at FROM sightings WHERE id=?',(item_id[12:],)).fetchone()
            else:
                row=db.execute('SELECT photo,photo_at FROM items WHERE id=? AND merged_into IS NULL',(item_id,)).fetchone()
        if not row: raise HTTPException(404,'물건 기록을 찾을 수 없어요.')
        if not row['photo']: raise HTTPException(409,'저장된 사진이 없어요. 사진 저장을 켜고 물건을 기록해 주세요.')
        relative=row['photo'].lstrip('/')
        if not relative.startswith(('photos/','snapshots/')):
            raise HTTPException(400,'잘못된 사진 경로입니다.')
        base=data.resolve()
        photo=(base/relative).resolve()
        if not photo.is_relative_to(base) or not photo.is_file():
            raise HTTPException(404,'저장 사진 파일을 찾을 수 없어요.')
        return dict(row),photo
    def read(job_id):
        with closing(connect()) as db:
            row=db.execute('SELECT * FROM photo_descriptions WHERE id=?',(job_id,)).fetchone()
        return dict(row) if row else None
    @router.get('/photo-descriptions/{job_id}')
    def job(job_id:str):
        result=read(job_id)
        if not result: raise HTTPException(404,'사진 설명 요청을 찾을 수 없어요.')
        return result
    @router.get('/items/{item_id}/photo-description')
    def existing(item_id:str):
        source,path=photo_for(item_id)
        job_id=hashlib.sha256(source['photo'].encode()).hexdigest()
        return read(job_id) or {'status':'idle','photo':source['photo'],'photo_at':source['photo_at'],'description':''}
    @router.post('/items/{item_id}/photo-description')
    def request(item_id:str):
        source,path=photo_for(item_id)
        job_id=hashlib.sha256(source['photo'].encode()).hexdigest()
        cached=read(job_id)
        if cached and cached['status'] in ('pending','done'):
            return JSONResponse(cached,status_code=202 if cached['status']=='pending' else 200)
        if not slot.acquire(blocking=False):
            raise HTTPException(409,'다른 사진을 설명하고 있어요. 완료 후 다시 눌러 주세요.')
        try:
            with closing(connect()) as db, db:
                db.execute("INSERT INTO photo_descriptions VALUES (?,?,?,'pending','',?) ON CONFLICT(id) DO UPDATE SET status='pending',description='',updated_at=excluded.updated_at",(job_id,source['photo'],source['photo_at'],datetime.now(timezone.utc).isoformat()))
            def work():
                try:
                    with Image.open(path) as image:
                        result=describe(ImageOps.exif_transpose(image).convert('RGB'))
                    text=result.get('description','').strip()
                    if not text:
                        raise ValueError('empty')
                    if result.get('finish_reason')=='length' or result.get('format',{}).get('checks',{}).get('complete') is False:
                        raise ValueError('truncated')
                    if not re.search('[가-힣]',text):
                        raise ValueError('language')
                    state='done'
                except ValueError as exc:
                    state='error'
                    text={'empty':'설명 응답이 비어 있어요. 다시 시도해 주세요.',
                          'truncated':'설명이 길어 중간에 끊겼어요. 다시 시도해 주세요.',
                          'language':'한국어 설명을 생성하지 못했어요. 다시 시도해 주세요.'}.get(str(exc),'사진을 분석하지 못했어요. 다시 시도해 주세요.')
                    logging.getLogger(__name__).warning('Photo description validation failed: %s',exc)
                except Exception:
                    logging.getLogger(__name__).exception('Photo description inference failed')
                    state='error';text='모델 실행 중 오류가 발생했어요. 다시 시도해 주세요.'
                try:
                    with closing(connect()) as db, db:
                        db.execute('UPDATE photo_descriptions SET status=?,description=?,updated_at=? WHERE id=?',(state,text,datetime.now(timezone.utc).isoformat(),job_id))
                finally:
                    slot.release()
            threading.Thread(target=work,daemon=True,name='saved-photo-vlm').start()
        except Exception:
            slot.release()
            raise
        return JSONResponse(read(job_id),status_code=202)
    @router.get('/capture-records/{record_id}/photo-description')
    def existing_capture(record_id:int):
        return existing('capture:'+str(record_id))
    @router.post('/capture-records/{record_id}/photo-description')
    def describe_capture(record_id:int):
        return request('capture:'+str(record_id))
    @router.get('/observation-records/{record_id}/photo-description')
    def existing_observation(record_id:str):
        return existing('observation:'+record_id)
    @router.post('/observation-records/{record_id}/photo-description')
    def describe_observation(record_id:str):
        return request('observation:'+record_id)
    return router
