"""Offline store-and-forward queue. Every packet is written here first and removed only after the
cloud confirms it, so readings taken while the internet is down are not lost."""
import json
import sqlite3
import threading


class Buffer:
    def __init__(self, path, max_rows):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS packets (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
        self.db.commit()
        self.max_rows, self.lock = max_rows, threading.Lock()

    def push(self, packet):
        with self.lock:
            self.db.execute("INSERT INTO packets (body) VALUES (?)", (json.dumps(packet, separators=(",", ":")),))
            # keep the newest readings if the link is down for very long
            self.db.execute("DELETE FROM packets WHERE id <= (SELECT MAX(id) FROM packets) - ?", (self.max_rows,))
            self.db.commit()

    def oldest(self, n):
        with self.lock:
            rows = self.db.execute("SELECT id, body FROM packets ORDER BY id LIMIT ?", (n,)).fetchall()
        return [r[0] for r in rows], [json.loads(r[1]) for r in rows]

    def delete(self, ids):
        if not ids:
            return
        with self.lock:
            self.db.execute(f"DELETE FROM packets WHERE id IN ({','.join('?' * len(ids))})", ids)
            self.db.commit()

    def size(self):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM packets").fetchone()[0]
