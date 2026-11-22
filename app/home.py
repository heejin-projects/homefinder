"""Homefinder product APIs: saved devices, favorites and observation history."""
import ipaddress
import json
import sqlite3
from contextlib import closing
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from .catalog import LABELS, HOME_TARGETS

class DeviceSettings(BaseModel):
    name: str = Field(default='집 안 카메라', min_length=1, max_length=40)
    ip: str = Field(default='', max_length=253)
    location: str = Field(default='', max_length=60)
    @field_validator('name','location','ip')
    @classmethod
    def trim(cls, value): return value.strip()
    @field_validator('ip')
    @classmethod
    def valid_ip(cls, value):
        if value:
            try:
                address=ipaddress.ip_address(value)
                if address.version != 4 or address.is_unspecified or address.is_multicast:
                    raise ValueError('IPv4 주소를 입력해 주세요.')
            except ValueError:
                raise ValueError('IPv4 주소를 입력해 주세요. 예: 192.168.45.187')
        return value

class Favorite(BaseModel):
    favorite: bool

class Feedback(BaseModel):
    found: bool

def create_router(data, identity):
    router=APIRouter(prefix='/api/home')
    path=data/'sightings.db'
    def connect():
        db=sqlite3.connect(path,timeout=30);db.row_factory=sqlite3.Row;return db
    with closing(connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS home_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS home_favorites (item_id TEXT PRIMARY KEY,favorite INTEGER NOT NULL DEFAULT 0)')
    def settings():
        with closing(connect()) as db:
            row=db.execute("SELECT value FROM home_settings WHERE key='device'").fetchone()
        return json.loads(row[0]) if row else DeviceSettings().model_dump()
    @router.get('/device')
    def get_device(): return settings()
    @router.put('/device')
    def put_device(value:DeviceSettings):
        if not value.name: raise HTTPException(422,'기기 이름을 입력해 주세요.')
        with closing(connect()) as db, db:
            db.execute("INSERT INTO home_settings VALUES ('device',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(value.model_dump_json(),))
        return value.model_dump()
    @router.get('/overview')
    def overview():
        targets=tuple(sorted(HOME_TARGETS))
        placeholders=",".join("?" for _ in targets)
        with closing(connect()) as db:
            rows=[identity.public(r,db) for r in db.execute(f'SELECT * FROM items WHERE merged_into IS NULL AND target IN ({placeholders}) ORDER BY last_seen DESC LIMIT 200',targets)]
            favorites={r['item_id'] for r in db.execute('SELECT item_id FROM home_favorites WHERE favorite=1')}
            total=db.execute(f'SELECT COUNT(*) FROM items WHERE merged_into IS NULL AND target IN ({placeholders})',targets).fetchone()[0]
            favorite_count=db.execute(f'SELECT COUNT(*) FROM home_favorites f JOIN items i ON i.id=f.item_id WHERE f.favorite=1 AND i.merged_into IS NULL AND i.target IN ({placeholders})',targets).fetchone()[0]
            rooms=[dict(r) for r in db.execute(f'SELECT location,COUNT(*) AS count,MAX(last_seen) AS last_seen FROM items WHERE merged_into IS NULL AND target IN ({placeholders}) GROUP BY location ORDER BY last_seen DESC',targets)]
        for item in rows: item['favorite']=item['id'] in favorites
        rows.sort(key=lambda r:r['last_seen'],reverse=True)
        return {'items':rows,'total':total,'favorite_count':favorite_count,'rooms':rooms,'device':settings(),'limit':200}
    @router.put('/items/{item_id}/favorite')
    def favorite(item_id:str,value:Favorite):
        with closing(connect()) as db, db:
            if not db.execute('SELECT 1 FROM items WHERE id=? AND merged_into IS NULL',(item_id,)).fetchone():
                raise HTTPException(404,'물건 기록을 찾을 수 없습니다.')
            db.execute('INSERT INTO home_favorites VALUES (?,?) ON CONFLICT(item_id) DO UPDATE SET favorite=excluded.favorite',(item_id,int(value.favorite)))
        return value.model_dump()
    @router.get('/items/{item_id}')
    def detail(item_id:str):
        with closing(connect()) as db:
            row=db.execute('SELECT * FROM items WHERE id=? AND merged_into IS NULL',(item_id,)).fetchone()
            if not row: raise HTTPException(404,'물건 기록을 찾을 수 없습니다.')
            item=identity.public(row,db)
            history=[dict(r) for r in db.execute('SELECT location,first_seen,last_seen,photo,photo_at FROM item_observations WHERE item_id=? ORDER BY last_seen DESC LIMIT 50',(item_id,))]
        return {'item':item,'history':history}
    async def camera_action(enabled):
        import httpx
        from .device.core import device_url
        ip=settings()['ip']
        if not ip: raise HTTPException(409,'기기 주소를 먼저 저장해 주세요.')
        try:
            async with httpx.AsyncClient(timeout=12,trust_env=False) as client:
                response=await client.post(device_url(ip,'/camera-state'),json={'enabled':enabled})
            payload=response.json()
            if response.status_code!=200 or payload.get('camera_enabled') is not enabled or payload.get('microphone_enabled') is not enabled or payload.get('display_enabled') is not enabled or payload.get('display_ok') is not True:
                raise ValueError('unexpected camera state')
            return {'connected':enabled,'camera_enabled':enabled,'microphone_enabled':enabled,'display_enabled':enabled,'message':'카메라·마이크·디스플레이를 켰어요.' if enabled else '카메라·마이크·디스플레이를 껐어요.'}
        except (httpx.HTTPError,ValueError):
            raise HTTPException(502,'기기의 카메라 상태를 변경하지 못했어요. Pi 서버와 연결을 확인해 주세요.')
    @router.post('/device/connect')
    async def connect_camera(): return await camera_action(True)
    @router.post('/device/disconnect')
    async def disconnect_camera(): return await camera_action(False)
    @router.get('/device/status')
    async def status():
        from .device.core import device_get, DeviceError
        value=settings()
        if not value['ip']: return {'connected':False,'message':'기기 주소를 먼저 저장해 주세요.'}
        try:
            response=await device_get(value['ip'],'/camera-state',3)
            payload=response.json()
            if type(payload.get('camera_enabled')) is not bool: raise ValueError('invalid')
            on=payload['camera_enabled'] and payload.get('microphone_enabled',False) and payload.get('display_enabled',False)
            return {'connected':on,'camera_enabled':payload['camera_enabled'],'microphone_enabled':payload.get('microphone_enabled',False),'display_enabled':payload.get('display_enabled',False),'message':'카메라와 마이크 입력이 켜져 있어요.' if on else '카메라 또는 마이크 입력이 꺼져 있어요. 연결을 누르면 함께 켜집니다.'}
        except (DeviceError,ValueError):
            return {'connected':False,'message':'연결되지 않았습니다. Pi 서버와 같은 네트워크인지 확인해 주세요.'}
    @router.post('/device/feedback')
    async def feedback(value:Feedback):
        from .device.core import device_get, DeviceError
        ip=settings()['ip']
        if not ip: raise HTTPException(409,'연결된 기기가 없습니다.')
        try:
            response=await device_get(ip,'/oled-display',3,{'text':'FOUND' if value.found else 'NO RECORD'})
            payload=response.json()
            return {'ok':payload.get('ok') is True,'display':payload.get('oled')}
        except (DeviceError,ValueError): raise HTTPException(502,'기기에 검색 상태를 표시하지 못했습니다.')
    return router
