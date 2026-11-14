import json
import sqlite3
from contextlib import contextmanager
class Store:
    def __init__(self,path):
        self.path=str(path)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    @contextmanager
    def db(self):
        with sqlite3.connect(self.path,timeout=10) as db: yield db
    def get(self,key,default=None):
        with self.db() as db:
            row=db.execute('SELECT value FROM state WHERE key=?',(key,)).fetchone()
            return json.loads(row[0]) if row else default
    def put(self,key,value):
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO state VALUES (?,?)',(key,json.dumps(value,ensure_ascii=False)))
    def delete(self,key):
        with self.db() as db: db.execute('DELETE FROM state WHERE key=?',(key,))
