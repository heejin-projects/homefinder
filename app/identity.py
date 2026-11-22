"""Conservative appearance association, event storage and user-confirmed ownership.
No biometric identification: person detections are tracked as generic objects only.
"""
import json
import re
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path
import numpy as np
from PIL import Image
from .catalog import canonical, LABELS


def feature(image, box):
    x1,y1,x2,y2 = box
    x1,y1=max(0,int(x1)),max(0,int(y1))
    x2,y2=min(image.width,int(x2)),min(image.height,int(y2))
    if x2<=x1 or y2<=y1: raise ValueError('invalid detection box')
    crop=image.crop((x1,y1,x2,y2)).convert('RGB')
    hsv=np.array(crop.resize((48,48)).convert('HSV'))
    hist=np.histogramdd(hsv.reshape(-1,3),bins=(12,4,4),range=((0,256),)*3)[0].ravel()
    hist=hist/(np.linalg.norm(hist)+1e-9)
    pixels=np.array(crop.resize((8,8)),dtype=float).ravel()/255
    return {'hist':hist.tolist(),'pixels':pixels.tolist(),'aspect':crop.width/crop.height}


def similarity(a,b):
    hist=float(np.dot(a['hist'],b['hist']))
    spatial=1-float(np.mean(np.abs(np.array(a['pixels'])-np.array(b['pixels']))))
    shape=min(a['aspect'],b['aspect'])/max(a['aspect'],b['aspect'])
    return .55*hist+.35*spatial+.10*shape


def iou(a,b):
    intersection=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return intersection/max(1e-9,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-intersection)


def age(now,then):
    return max(0,(datetime.fromisoformat(now)-datetime.fromisoformat(then)).total_seconds())


class IdentityStore:
    def __init__(self, root):
        self.root=Path(root); self.lock=threading.RLock()
        with closing(self.db()) as db, db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS items (
              id TEXT PRIMARY KEY, target TEXT NOT NULL, name TEXT, owned INTEGER NOT NULL DEFAULT 0,
              created_at TEXT, last_seen TEXT, location TEXT, photo TEXT, photo_at TEXT,
              detection TEXT, feature TEXT, session_id TEXT, match_kind TEXT, score REAL, merged_into TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS item_unique_name ON items(name) WHERE name IS NOT NULL;
            CREATE TABLE IF NOT EXISTS item_samples (id TEXT PRIMARY KEY,item_id TEXT,feature TEXT,photo TEXT,created_at TEXT);
            CREATE TABLE IF NOT EXISTS item_observations (id TEXT PRIMARY KEY,item_id TEXT,location TEXT,
              first_seen TEXT,last_seen TEXT,photo TEXT,photo_at TEXT,detection TEXT);
            CREATE INDEX IF NOT EXISTS item_observation_lookup ON item_observations(item_id,last_seen);
            CREATE TABLE IF NOT EXISTS camera_sessions (id TEXT PRIMARY KEY,active INTEGER);
            """)
            cols={r[1] for r in db.execute('PRAGMA table_info(sightings)')}
            if 'photo_at' not in cols:
                db.execute('ALTER TABLE sightings ADD COLUMN photo_at TEXT')
                db.execute('UPDATE sightings SET photo_at=seen_at')

    def db(self):
        db=sqlite3.connect(self.root/'sightings.db',timeout=30)
        db.row_factory=sqlite3.Row
        return db

    def start(self):
        identifier=uuid.uuid4().hex
        with self.lock, closing(self.db()) as db, db:
            db.execute('INSERT INTO camera_sessions VALUES (?,1)',(identifier,))
        return identifier

    def stop(self,session):
        with self.lock, closing(self.db()) as db, db:
            db.execute('UPDATE camera_sessions SET active=0 WHERE id=?',(session,))

    def active(self,session):
        if not session: return True
        with closing(self.db()) as db:
            row=db.execute('SELECT active FROM camera_sessions WHERE id=?',(session,)).fetchone()
            return bool(row and row[0])

    def public(self,row,db=None):
        r=dict(row)
        for key in ('feature','session_id','merged_into'): r.pop(key,None)
        r['owned']=bool(r['owned']);r['label']=LABELS.get(r['target'],r['target'])
        r['display_name']=r['name'] or f"{r['label']} #{r['id'][:6]}"
        r['detection']=json.loads(r['detection'])
        if db is None:
            with closing(self.db()) as reader:
                snapshot=reader.execute('SELECT detection FROM item_observations WHERE item_id=? ORDER BY photo_at DESC,rowid DESC LIMIT 1',(r['id'],)).fetchone()
        else:
            snapshot=db.execute('SELECT detection FROM item_observations WHERE item_id=? ORDER BY photo_at DESC,rowid DESC LIMIT 1',(r['id'],)).fetchone()
        r['photo_detection']=json.loads(snapshot[0]) if snapshot else r['detection']
        r['identity_notice']='사용자가 등록한 물건과 외형상 유사함; 개체 일치는 추정입니다.' if r['owned'] else '외형·위치 기반 동일 물건 추정입니다.'
        return r

    def list(self):
        with closing(self.db()) as db:
            return [self.public(r) for r in db.execute('SELECT * FROM items WHERE merged_into IS NULL ORDER BY owned DESC,last_seen DESC LIMIT 200')]

    def named(self,text):
        text=text.strip().casefold()
        # Only a complete registered name or that name followed by a search phrase is accepted.
        return [r for r in self.list() if r['name'] and re.match(
            r'^'+re.escape(r['name'].casefold())+r'(?:은|는|이|가|을|를)?(?=$|\s|[?!.,])',text)]

    def register(self,item_id,name):
        name=' '.join(name.split())
        if not name: raise ValueError('이름을 입력해 주세요.')
        with self.lock, closing(self.db()) as db, db:
            row=db.execute('SELECT * FROM items WHERE id=? AND merged_into IS NULL',(item_id,)).fetchone()
            if not row: raise LookupError('기록된 물건이 없습니다.')
            existing=db.execute('SELECT id FROM items WHERE lower(name)=lower(?) AND id<>?',(name,item_id)).fetchone()
            if existing: raise ValueError('이미 등록된 이름입니다. 기존 물건 연결을 사용해 주세요.')
            db.execute('UPDATE items SET name=?,owned=1 WHERE id=?',(name,item_id))
            self.sample(db,item_id,self.reference(db,row),row['photo'],row['last_seen'])
            return self.public(db.execute('SELECT * FROM items WHERE id=?',(item_id,)).fetchone(),db)

    def reference(self,db,row):
        if not row['photo']:
            return json.loads(row['feature'])
        event=db.execute('SELECT detection FROM item_observations WHERE item_id=? ORDER BY photo_at DESC,rowid DESC LIMIT 1',(row['id'],)).fetchone()
        box=json.loads(event[0] if event else row['detection'])['bbox']
        with Image.open(self.root/'photos'/Path(row['photo']).name) as image:
            return feature(image,box)

    def sample(self,db,item_id,descriptor,photo,seen):
        # Keep up to 8 explicitly confirmed reference views. Automatic matches never train this gallery.
        if not db.execute('SELECT 1 FROM item_samples WHERE item_id=? AND photo=?',(item_id,photo)).fetchone():
            db.execute('INSERT INTO item_samples VALUES (?,?,?,?,?)',(uuid.uuid4().hex,item_id,json.dumps(descriptor),photo,seen))
            db.execute('DELETE FROM item_samples WHERE item_id=? AND id NOT IN (SELECT id FROM item_samples WHERE item_id=? ORDER BY created_at DESC LIMIT 8)',(item_id,item_id))

    def confirm(self,owned_id,candidate_id):
        with self.lock, closing(self.db()) as db, db:
            owner=db.execute('SELECT * FROM items WHERE id=? AND owned=1 AND merged_into IS NULL',(owned_id,)).fetchone()
            other=db.execute('SELECT * FROM items WHERE id=? AND merged_into IS NULL',(candidate_id,)).fetchone()
            if not owner or not other: raise LookupError('등록 물건 또는 후보가 없습니다.')
            if owner['target']!=other['target']: raise ValueError('같은 종류의 물건만 연결할 수 있습니다.')
            if other['owned'] and other['id']!=owner['id']: raise ValueError('다른 이름으로 등록된 물건은 연결할 수 없습니다.')
            self.sample(db,owned_id,self.reference(db,other),other['photo'],other['last_seen'])
            if owned_id!=candidate_id:
                db.execute('UPDATE item_observations SET item_id=? WHERE item_id=?',(owned_id,candidate_id))
                db.execute('UPDATE items SET merged_into=? WHERE id=?',(owned_id,candidate_id))
                if other['last_seen']>=owner['last_seen']:
                    fields=('last_seen','location','photo','photo_at','detection','feature','session_id')
                    db.execute('UPDATE items SET '+','.join(f'{f}=?' for f in fields)+",match_kind='user_confirmed',score=1 WHERE id=?",tuple(other[f] for f in fields)+(owned_id,))
            return self.public(db.execute('SELECT * FROM items WHERE id=?',(owned_id,)).fetchone(),db)

    def observe(self,image,detections,location,seen,session=None,save_photos=False):
        with self.lock:
            if not self.active(session): return []
            return self._observe(image,detections,location,seen,session,save_photos)

    def _observe(self,image,detections,location,seen,session,save_photos):
        if not detections: return []
        prepared=[(dict(d,**{'class':canonical(d['class'])}),feature(image,d['bbox'])) for d in detections]
        path=None
        with closing(self.db()) as db:
            try:
                db.execute('BEGIN IMMEDIATE')
                existing=list(db.execute('SELECT * FROM items WHERE merged_into IS NULL'))
                samples={}
                for r in db.execute('SELECT * FROM item_samples'):
                    samples.setdefault(r['item_id'],[]).append(json.loads(r['feature']))
                # Propose matches independently; conflicts within the frame invalidate all proposals.
                proposals=[]
                for d,desc in prepared:
                    ranks=[]
                    for item in existing:
                        if item['target']!=d['class']: continue
                        refs=samples.get(item['id']) or [json.loads(item['feature'])]
                        score=max(similarity(desc,r) for r in refs)
                        previous=json.loads(item['detection'])
                        continuous=bool(session and session==item['session_id'] and item['location']==location and age(seen,item['last_seen'])<=15 and iou(d['bbox'],previous['bbox'])>=.45)
                        # Continuity aids tracking, but appearance must still agree.
                        accepted=score>=.96 or (continuous and score>=.91)
                        ranks.append((score,item,continuous,accepted))
                    ranks.sort(key=lambda r:r[0]+(.08 if r[2] else 0),reverse=True)
                    best=ranks[0] if ranks else None
                    margin=(best[0]+(.08 if best[2] else 0)-ranks[1][0]-(.08 if ranks[1][2] else 0)) if len(ranks)>1 else 1
                    if best and best[3] and margin>=.04:
                        proposals.append((best[1],best[0],'tracked' if best[2] else 'appearance_match'))
                    else:
                        proposals.append((None,best[0] if best else 0,'ambiguous' if best and best[0]>=.85 else 'new'))
                counts={}
                for item,_,_ in proposals:
                    if item: counts[item['id']]=counts.get(item['id'],0)+1
                entries=[]
                for (d,desc),(item,score,kind) in zip(prepared,proposals):
                    if item and counts[item['id']]>1: item=None;kind='ambiguous'
                    identifier=item['id'] if item else uuid.uuid4().hex
                    changed=not item or item['location']!=location or (save_photos and not item['photo'])
                    entries.append((d,desc,item,identifier,score,kind,changed))
                photo=None
                if save_photos and any(e[-1] for e in entries):
                    capture=uuid.uuid4().hex
                    path=self.root/'photos'/f'{capture}.jpg'
                    image.convert('RGB').save(path,quality=55,optimize=True)
                    photo=f'/photos/{capture}.jpg'
                groups={}
                for d,desc,item,identifier,score,kind,changed in entries:
                    if changed:
                        event_photo=photo;photo_at=seen if photo else None
                        db.execute('INSERT INTO item_observations VALUES (?,?,?,?,?,?,?,?)',
                            (uuid.uuid4().hex,identifier,location,seen,seen,event_photo,photo_at,json.dumps(d)))
                    else:
                        event_photo=item['photo'];photo_at=item['photo_at']
                        db.execute('UPDATE item_observations SET last_seen=? WHERE id=(SELECT id FROM item_observations WHERE item_id=? ORDER BY last_seen DESC,rowid DESC LIMIT 1)',(seen,identifier))
                    if not item:
                        db.execute('INSERT INTO items VALUES (?,?,NULL,0,?,?,?,?,?,?,?,?,?,?,NULL)',
                            (identifier,d['class'],seen,seen,location,event_photo,photo_at,json.dumps(d),json.dumps(desc),session,kind,score))
                    else:
                        # Snapshot bbox describes photo_at; tracking bbox follows the current frame.
                        db.execute('UPDATE items SET last_seen=?,location=?,photo=?,photo_at=?,detection=?,feature=?,session_id=?,match_kind=?,score=? WHERE id=?',
                            (seen,location,event_photo,photo_at,json.dumps(d),json.dumps(desc),session,kind,score,identifier))
                    entry=self.public(db.execute('SELECT * FROM items WHERE id=?',(identifier,)).fetchone(),db)
                    entry['saved_new_photo']=bool(changed and path)
                    entry['saved_new_record']=changed
                    group=groups.setdefault(d['class'],{'detections':[],'items':[],'changed':False})
                    group['detections'].append(d);group['items'].append(entry);group['changed']|=changed
                records=[]
                for target,g in groups.items():
                    old=db.execute('SELECT * FROM sightings WHERE target=? ORDER BY seen_at DESC,rowid DESC LIMIT 1',(target,)).fetchone()
                    if g['changed'] or not old or old['location']!=location:
                        # Every new event has a fresh shared frame. Location mismatch implies a changed item.
                        identifier=uuid.uuid4().hex
                        event_photo=photo if path else g['items'][0]['photo']
                        photo_at=seen if path else g['items'][0]['photo_at']
                        db.execute('INSERT INTO sightings (id,target,location,seen_at,photo,detections,photo_at) VALUES (?,?,?,?,?,?,?)',
                            (identifier,target,location,seen,event_photo,json.dumps(g['detections']),photo_at))
                    else:
                        identifier=old['id'];event_photo=old['photo'];photo_at=old['photo_at']
                        db.execute('UPDATE sightings SET seen_at=? WHERE id=?',(seen,identifier))
                    records.append({'id':identifier,'target':target,'label':LABELS.get(target,target),'location':location,
                        'seen_at':seen,'photo':event_photo,'photo_at':photo_at,'count':len(g['detections']),
                        'detections':g['detections'],'items':g['items'],'saved_new_photo':bool(g['changed'] and path),'saved_new_record':g['changed']})
                db.commit()
                return records
            except Exception:
                db.rollback()
                if path: path.unlink(missing_ok=True)
                raise
