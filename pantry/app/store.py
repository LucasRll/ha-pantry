"""Inventory in SQLite: articles, spellings, products (barcodes) and bookings."""

import logging
import sqlite3
import threading
import time
from pathlib import Path

import catalog
import names

log = logging.getLogger("pantry.store")

PACK = "pack"  # counted in packages
LOOSE = "loose"  # only "there" or "gone", e.g. fruit
COUNTINGS = (PACK, LOOSE)
RESTOCK = ("always", "ask", "never")
MAX_QUANTITY = 999

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  key TEXT NOT NULL UNIQUE,
  category TEXT NOT NULL,
  counting TEXT NOT NULL,
  quantity INTEGER NOT NULL DEFAULT 0,
  min_stock INTEGER,                       -- NULL = use the default from the app options
  restock TEXT NOT NULL DEFAULT 'always'
);
CREATE TABLE IF NOT EXISTS aliases (
  key TEXT PRIMARY KEY,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS products (
  barcode TEXT PRIMARY KEY,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  name TEXT NOT NULL DEFAULT '',
  brand TEXT NOT NULL DEFAULT '',
  size TEXT NOT NULL DEFAULT '',
  vegan TEXT NOT NULL DEFAULT 'unknown'
);
CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY,
  ts INTEGER NOT NULL,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  barcode TEXT,
  delta INTEGER NOT NULL,
  reason TEXT NOT NULL,                    -- add | use | set
  user TEXT NOT NULL DEFAULT '',
  undone INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS bookings_article ON bookings(article_id);
"""


class StoreError(Exception):
    """Error with a message that can be shown in the app."""


class NotFoundError(StoreError):
    pass


class NameTakenError(StoreError):
    """Renaming to a name that another article already has; merging solves it."""

    def __init__(self, name: str, article_id: int) -> None:
        super().__init__(f"„{name}“ gibt es schon.")
        self.article_id = article_id


class Store:
    def __init__(self, path: Path, default_min: int = 1) -> None:
        self.default_min = default_min
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            raise RuntimeError(f"Database version {version} is newer than this app")
        with self.db:
            self.db.executescript(SCHEMA)
            self.db.execute("PRAGMA user_version = 1")

    def close(self) -> None:
        self.db.close()

    # ---------- Reading ----------
    def _row(self, article_id: int) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        if row is None:
            raise NotFoundError("Den Artikel gibt es nicht mehr.")
        return row

    def _dict(self, row: sqlite3.Row, tracked: bool) -> dict:
        minimum = self.default_min if row["min_stock"] is None else row["min_stock"]
        if row["counting"] == LOOSE:
            minimum = min(minimum, 1)
        return {
            "id": row["id"], "name": row["name"], "category": row["category"], "counting": row["counting"],
            "quantity": row["quantity"], "min_stock": row["min_stock"], "restock": row["restock"],
            "tracked": tracked,
            # An article that was only added by mistake and undone again is not missing
            "missing": tracked and row["restock"] != "never" and row["quantity"] < minimum,
        }

    def article(self, article_id: int) -> dict:
        with self.lock:
            row = self._row(article_id)
            tracked = self.db.execute(
                "SELECT 1 FROM bookings WHERE article_id = ? AND undone = 0 LIMIT 1", (article_id,)).fetchone()
            return self._dict(row, tracked is not None)

    def articles(self) -> list[dict]:
        with self.lock:
            tracked = {r[0] for r in self.db.execute("SELECT DISTINCT article_id FROM bookings WHERE undone = 0")}
            rows = self.db.execute("SELECT * FROM articles").fetchall()
        return sorted((self._dict(r, r["id"] in tracked) for r in rows), key=lambda a: names.key(a["name"]))

    def details(self, article_id: int) -> dict:
        with self.lock:
            result = self.article(article_id)
            result["products"] = [dict(r) for r in self.db.execute(
                "SELECT barcode, name, brand, size, vegan FROM products WHERE article_id = ? ORDER BY name, barcode",
                (article_id,))]
            return result

    def own_names(self) -> dict[str, str]:
        """All known spellings: key -> article name. Article names win over spellings."""
        with self.lock:
            own = {r["key"]: r["name"] for r in self.db.execute(
                "SELECT l.key, a.name FROM aliases l JOIN articles a ON a.id = l.article_id")}
            own.update({r["key"]: r["name"] for r in self.db.execute("SELECT key, name FROM articles")})
            return own

    def product(self, barcode: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM products WHERE barcode = ?", (barcode,)).fetchone()
            return dict(row) if row else None

    def history(self, limit: int = 100) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT b.id, b.ts, b.article_id, b.delta, b.reason, b.user, b.undone, a.name, a.counting"
                " FROM bookings b JOIN articles a ON a.id = b.article_id ORDER BY b.id DESC LIMIT ?", (limit,))]

    # ---------- Articles ----------
    def ensure(self, name: str) -> int:
        """Returns the article for a name and creates it if there is none yet."""
        name = " ".join(name.split())[:80]
        if not names.key(name):
            raise StoreError("Bitte einen Namen eingeben.")
        with self.lock, self.db:
            hit = names.exact(name, self.own_names())
            if hit:
                name = hit.name
            k = names.key(name)
            row = self.db.execute("SELECT id FROM articles WHERE key = ?", (k,)).fetchone()
            if row is None and hit:  # the catalog name may have been renamed by the user
                row = self.db.execute("SELECT article_id AS id FROM aliases WHERE key = ?", (k,)).fetchone()
            if row:
                return row["id"]
            category = names.category_for(name)
            counting = LOOSE if category == catalog.PRODUCE else PACK
            self.db.execute("DELETE FROM aliases WHERE key = ?", (k,))
            cur = self.db.execute("INSERT INTO articles (name, key, category, counting) VALUES (?, ?, ?, ?)",
                                  (name[:1].upper() + name[1:], k, category, counting))
            return int(cur.lastrowid or 0)

    def update(self, article_id: int, changes: dict) -> dict:
        with self.lock, self.db:
            row = self._row(article_id)
            values: dict[str, object] = {}
            if "name" in changes:
                name = " ".join(str(changes["name"]).split())[:80]
                k = names.key(name)
                if not k:
                    raise StoreError("Bitte einen Namen eingeben.")
                other = self.db.execute("SELECT id FROM articles WHERE key = ? AND id != ?", (k, article_id)).fetchone()
                if other:
                    raise NameTakenError(name, other["id"])
                values.update(name=name, key=k)
                self.db.execute("DELETE FROM aliases WHERE key = ?", (k,))
            if "category" in changes:
                if changes["category"] not in catalog.CATEGORIES:
                    raise StoreError("Diese Kategorie gibt es nicht.")
                values["category"] = changes["category"]
            if "counting" in changes:
                if changes["counting"] not in COUNTINGS:
                    raise StoreError("Diese Zählweise gibt es nicht.")
                values["counting"] = changes["counting"]
                if changes["counting"] == LOOSE:
                    values["quantity"] = min(row["quantity"], 1)
            if "restock" in changes:
                if changes["restock"] not in RESTOCK:
                    raise StoreError("Diese Nachkauf-Regel gibt es nicht.")
                values["restock"] = changes["restock"]
            if "min_stock" in changes:
                minimum = changes["min_stock"]
                if minimum is not None and (type(minimum) is not int or not 0 <= minimum <= 99):
                    raise StoreError("Der Mindestbestand muss zwischen 0 und 99 liegen.")
                values["min_stock"] = minimum
            if values:
                # Column names come from the fixed set above, never from the request
                columns = ", ".join(f"{c} = ?" for c in values)
                self.db.execute(f"UPDATE articles SET {columns} WHERE id = ?",  # noqa: S608
                                (*values.values(), article_id))
            if values.get("key", row["key"]) != row["key"]:  # the old name keeps working as a spelling
                self._alias(row["key"], article_id)
            return self.article(article_id)

    def merge(self, article_id: int, into: int) -> dict:
        """Moves barcodes, spellings, stock and history of one article into another one."""
        if article_id == into:
            raise StoreError("Ein Artikel kann nicht mit sich selbst zusammengeführt werden.")
        with self.lock, self.db:
            source, target = self._row(article_id), self._row(into)
            quantity = source["quantity"] + target["quantity"]
            if target["counting"] == LOOSE:
                quantity = min(quantity, 1)
            for table in ("products", "aliases", "bookings"):
                self.db.execute(f"UPDATE {table} SET article_id = ? WHERE article_id = ?",  # noqa: S608
                                (into, article_id))
            self.db.execute("UPDATE articles SET quantity = ? WHERE id = ?", (min(quantity, MAX_QUANTITY), into))
            self.db.execute("DELETE FROM articles WHERE id = ?", (article_id,))
            self._alias(source["key"], into)
            return self.article(into)

    def delete(self, article_id: int) -> None:
        with self.lock, self.db:
            self._row(article_id)
            self.db.execute("DELETE FROM articles WHERE id = ?", (article_id,))

    def _alias(self, k: str, article_id: int) -> None:
        if k and not self.db.execute("SELECT 1 FROM articles WHERE key = ?", (k,)).fetchone():
            self.db.execute("INSERT OR REPLACE INTO aliases (key, article_id) VALUES (?, ?)", (k, article_id))

    # ---------- Products ----------
    def link_product(self, barcode: str, article_id: int, info: dict) -> None:
        """Remembers which article a barcode belongs to, and the cleaned product name as a spelling."""
        with self.lock, self.db:
            self._row(article_id)
            self.db.execute(
                "INSERT OR REPLACE INTO products (barcode, article_id, name, brand, size, vegan)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (barcode, article_id, info.get("name", ""), info.get("brand", ""), info.get("size", ""),
                 info.get("vegan", "unknown")))
            if info.get("name"):
                self._alias(names.key(names.clean(info["name"], info.get("brand", ""))), article_id)

    def unlink_product(self, barcode: str) -> None:
        with self.lock, self.db:
            row = self.db.execute("SELECT article_id, name, brand FROM products WHERE barcode = ?",
                                  (barcode,)).fetchone()
            if row is None:
                raise NotFoundError("Den Barcode gibt es nicht mehr.")
            self.db.execute("DELETE FROM products WHERE barcode = ?", (barcode,))
            # Otherwise the wrong assignment would come back through the remembered spelling
            self.db.execute("DELETE FROM aliases WHERE key = ? AND article_id = ?",
                            (names.key(names.clean(row["name"], row["brand"])), row["article_id"]))

    # ---------- Stock ----------
    def book(self, article_id: int, reason: str, amount: int = 1, barcode: str | None = None,
             user: str = "") -> dict:
        """reason: add (put away), use (used up) or set (corrected count). Returns booking id and article."""
        if type(amount) is not int or not 0 <= amount <= MAX_QUANTITY:
            raise StoreError("Diese Menge ist nicht möglich.")
        with self.lock, self.db:
            row = self._row(article_id)
            old = row["quantity"]
            if reason == "add":
                new = old + amount
            elif reason == "use":
                new = max(0, old - amount)
            elif reason == "set":
                new = amount
            else:
                raise StoreError("Unbekannte Buchung.")
            new = min(new, 1 if row["counting"] == LOOSE else MAX_QUANTITY)
            self.db.execute("UPDATE articles SET quantity = ? WHERE id = ?", (new, article_id))
            # A booking without a change counts too: "used up" on an unknown stock means it is missing now
            cur = self.db.execute(
                "INSERT INTO bookings (ts, article_id, barcode, delta, reason, user) VALUES (?, ?, ?, ?, ?, ?)",
                (int(time.time()), article_id, barcode, new - old, reason, user))
            return {"booking": cur.lastrowid, "delta": new - old, "article": self.article(article_id)}

    def undo(self, booking_id: int) -> dict:
        with self.lock, self.db:
            booking = self.db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
            if booking is None:
                raise NotFoundError("Die Buchung gibt es nicht mehr.")
            if booking["undone"]:
                raise StoreError("Die Buchung ist schon rückgängig gemacht.")
            row = self._row(booking["article_id"])
            limit = 1 if row["counting"] == LOOSE else MAX_QUANTITY
            quantity = max(0, min(limit, row["quantity"] - booking["delta"]))
            self.db.execute("UPDATE articles SET quantity = ? WHERE id = ?", (quantity, row["id"]))
            self.db.execute("UPDATE bookings SET undone = 1 WHERE id = ?", (booking_id,))
            return self.article(row["id"])
