"""Bounded, local-only debug history. Never serialize raw provider events, headers or audio."""
from contextlib import closing
import logging
import re
import sqlite3
import time

from pydantic import BaseModel, Field

import game


def connect():
    db = game.database()
    db.execute('''CREATE TABLE IF NOT EXISTS office_events(
        id INTEGER PRIMARY KEY, stamp REAL, actor TEXT, name TEXT, target TEXT,
        turn TEXT, kind TEXT, detail TEXT)''')
    db.execute('CREATE TABLE IF NOT EXISTS debug_options(id INTEGER PRIMARY KEY, enabled INTEGER)')
    return db


def enabled(db):
    row = db.execute('SELECT enabled FROM debug_options WHERE id=1').fetchone()
    return not row or bool(row[0])


def clean(value):
    value = re.sub(r'(?i)(bearer\s+|(?:api[_-]?key|token|password|secret|密码|密钥)\s*[=:：]\s*)[^\s,，;]+',
                   r'\1[已隐藏]',str(value))
    return re.sub(r'(?i)\b(?:sk-|ghp_|github_pat_)[\w-]{10,}', '[已隐藏]', value)[:4500]


def record(actor, kind, detail='', turn='', target=''):
    try:
        with closing(connect()) as db, db:
            if not enabled(db):
                return
            member = db.execute('SELECT name,target FROM team WHERE actor=?',(actor,)).fetchone()
            name = member['name'] if member else ('Lalo' if actor=='lalo' else actor)
            db.execute('INSERT INTO office_events(stamp,actor,name,target,turn,kind,detail) VALUES(?,?,?,?,?,?,?)',
                       (time.time(),actor,name,target or (member['target'] if member else ''),turn,kind,clean(detail)))
            db.execute('DELETE FROM office_events WHERE id <= (SELECT max(id)-2000 FROM office_events)')
    except sqlite3.Error:
        logging.getLogger(__name__).warning('Office debug history unavailable')


class Note(BaseModel):
    actor: str = Field(max_length=32)
    target: str = Field(default='',max_length=64)
    turn: str = Field(default='',max_length=64)
    kind: str = Field(max_length=40)
    detail: str = Field(default='',max_length=5000)


def install(router):
    @router.get('/trace')
    def history(before: int = 0, dialogue: bool = False):
        with closing(connect()) as db:
            rows = db.execute('''SELECT * FROM office_events WHERE (?=0 OR id<?)
                AND (?=0 OR kind IN ('老板打字','老板语音','角色回答')) ORDER BY id DESC LIMIT 100''',
                (before, before, dialogue))
            return {'enabled':enabled(db),'rows':[dict(row) for row in rows]}

    @router.post('/trace')
    def note(event: Note):
        record(**event.model_dump())
        return {'ok':True}

    @router.post('/trace/config')
    def configure(enabled: bool, clear: bool=False):
        with closing(connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO debug_options VALUES (1,?)',(int(enabled),))
            if clear:
                db.execute('DELETE FROM office_events')
        return {'enabled':enabled}
