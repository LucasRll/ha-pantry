"""Inventory in SQLite: articles, spellings, products (barcodes), bookings and shopping state."""

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

import catalog
import names
import sorting

log = logging.getLogger("pantry.store")

PACK = "pack"  # counted in packages
LOOSE = "loose"  # only "there" or "gone", e.g. fruit
COUNTINGS = (PACK, LOOSE)
LOW = "low"  # loose article that will soon be gone
RESTOCK = ("always", "ask", "never")
PICNIC_BY = ("barcode", "search")
SYNC_HISTORY = 30
RECIPE_DAYS = 7
PHOTOS_PER_ARTICLE = 20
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

# Applied once and in this order; PRAGMA user_version holds the number of the last one
MIGRATIONS = [SCHEMA, """
ALTER TABLE articles ADD COLUMN picnic_search TEXT NOT NULL DEFAULT '';
ALTER TABLE articles ADD COLUMN picnic_by TEXT NOT NULL DEFAULT 'barcode';  -- barcode | search
CREATE TABLE shopping (
  article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
  pending TEXT NOT NULL DEFAULT '',        -- change still to be made in Bring: add | complete | remove
  seq INTEGER NOT NULL DEFAULT 0,          -- changes with every new pending change
  auto INTEGER NOT NULL DEFAULT 0,         -- 1 = this app put the article on the list
  ordered INTEGER NOT NULL DEFAULT 0       -- packages in the Picnic cart or on their way
);
CREATE TABLE terms (                       -- Picnic search terms for list items that are not articles
  key TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  search TEXT NOT NULL
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE syncs (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
""", """
CREATE TABLE recipes (key TEXT PRIMARY KEY, created INTEGER NOT NULL, data TEXT NOT NULL);
""", """
CREATE TABLE photos (                      -- what confirmed photos look like, not the photos themselves
  id INTEGER PRIMARY KEY,
  article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  booking_id INTEGER NOT NULL,
  vector BLOB NOT NULL
);
CREATE INDEX photos_article ON photos(article_id);
""", """
ALTER TABLE articles ADD COLUMN low INTEGER NOT NULL DEFAULT 0;       -- 1 = loose article that is running out
ALTER TABLE bookings ADD COLUMN was_low INTEGER NOT NULL DEFAULT 0;   -- for undo
ALTER TABLE articles ADD COLUMN sorted INTEGER NOT NULL DEFAULT 0;    -- 1 = "Sonstiges" is right, do not search again
ALTER TABLE products ADD COLUMN category TEXT;                        -- from Open Food Facts; NULL = never asked
UPDATE articles SET category = 'Baby'
  WHERE category = 'Haushalt & Drogerie' AND name IN ('Windeln', 'Feuchttücher');
UPDATE articles SET category = 'Tierbedarf'
  WHERE category = 'Haushalt & Drogerie' AND name IN ('Katzenfutter', 'Katzenstreu');
"""]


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
        self.unsorted_added = threading.Event()  # there is a new article without a category
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(f"Database version {version} is newer than this app")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            # One transaction per step: an interrupted update leaves the previous version intact
            try:
                self.db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")
            except sqlite3.Error:
                if self.db.in_transaction:
                    self.db.rollback()
                raise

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
            "quantity": row["quantity"], "low": bool(row["low"]),
            "min_stock": row["min_stock"], "restock": row["restock"],
            "minimum": minimum, "tracked": tracked,
            "picnic_search": row["picnic_search"], "picnic_by": row["picnic_by"],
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
                "SELECT barcode, name, brand, size, vegan, category FROM products WHERE article_id = ?"
                " ORDER BY name, barcode",
                (article_id,))]
            result["photos"] = self.db.execute(
                "SELECT count(*) FROM photos WHERE article_id = ?", (article_id,)).fetchone()[0]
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
                "SELECT b.id, b.ts, b.article_id, b.delta, b.reason, b.was_low, b.user, b.undone, a.name, a.counting"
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
            category = sorting.by_name(name)
            counting = LOOSE if category == catalog.PRODUCE else PACK
            self.db.execute("DELETE FROM aliases WHERE key = ?", (k,))
            cur = self.db.execute("INSERT INTO articles (name, key, category, counting) VALUES (?, ?, ?, ?)",
                                  (name[:1].upper() + name[1:], k, category, counting))
            if category == catalog.OTHER:
                self.unsorted_added.set()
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
                if changes["category"] != row["category"]:
                    values.update(category=changes["category"], sorted=1)  # what the user chooses stays
            if "counting" in changes:
                if changes["counting"] not in COUNTINGS:
                    raise StoreError("Diese Zählweise gibt es nicht.")
                values["counting"] = changes["counting"]
                if changes["counting"] == LOOSE:
                    values["quantity"] = min(row["quantity"], 1)
                else:
                    values["low"] = 0
            if "restock" in changes:
                if changes["restock"] not in RESTOCK:
                    raise StoreError("Diese Nachkauf-Regel gibt es nicht.")
                values["restock"] = changes["restock"]
            if "picnic_search" in changes:
                values["picnic_search"] = _term(changes["picnic_search"])
            if "picnic_by" in changes:
                if changes["picnic_by"] not in PICNIC_BY:
                    raise StoreError("Diese Picnic-Auswahl gibt es nicht.")
                values["picnic_by"] = changes["picnic_by"]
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
            for table in ("products", "aliases", "bookings", "photos"):
                self.db.execute(f"UPDATE {table} SET article_id = ? WHERE article_id = ?",  # noqa: S608
                                (into, article_id))
            self.db.execute("UPDATE articles SET quantity = ?, low = low AND quantity, picnic_search = ? WHERE id = ?",
                            (min(quantity, MAX_QUANTITY), target["picnic_search"] or source["picnic_search"], into))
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
                "INSERT OR REPLACE INTO products (barcode, article_id, name, brand, size, vegan, category)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (barcode, article_id, info.get("name", ""), info.get("brand", ""), info.get("size", ""),
                 info.get("vegan", "unknown"), info.get("category")))
            if info.get("category"):
                self.sort_article(article_id, info["category"])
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

    # ---------- Categories ----------
    def unsorted(self) -> list[dict]:
        """Articles in "Sonstiges" that nobody has put there on purpose."""
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT id, name FROM articles WHERE category = ? AND sorted = 0", (catalog.OTHER,))]

    def sort_article(self, article_id: int, category: str) -> None:
        """Sets a category that was found automatically. A choice of the user is never changed."""
        with self.lock, self.db:
            done = self.db.execute("UPDATE articles SET category = ?, sorted = 1"
                                   " WHERE id = ? AND category = ? AND sorted = 0",
                                   (category, article_id, catalog.OTHER)).rowcount
            if done and category == catalog.PRODUCE:  # same as for fruit from the built-in list, unless it is counted
                self.db.execute("UPDATE articles SET counting = ? WHERE id = ? AND quantity <= 1 AND NOT EXISTS"
                                " (SELECT 1 FROM products WHERE article_id = articles.id)", (LOOSE, article_id))

    def set_product_category(self, barcode: str, category: str) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE products SET category = ? WHERE barcode = ?", (category, barcode))

    # ---------- Photos ----------
    def photos(self) -> list[tuple[str, bytes]]:
        with self.lock:
            return [(r["name"], r["vector"]) for r in self.db.execute(
                "SELECT a.name, p.vector FROM photos p JOIN articles a ON a.id = p.article_id")]

    def learn_photo(self, article_id: int, booking_id: int, vector: bytes) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO photos (article_id, booking_id, vector) VALUES (?, ?, ?)",
                            (article_id, booking_id, vector))
            self.db.execute("DELETE FROM photos WHERE article_id = ?1 AND id NOT IN"
                            " (SELECT id FROM photos WHERE article_id = ?1 ORDER BY id DESC LIMIT ?2)",
                            (article_id, PHOTOS_PER_ARTICLE))

    def forget_photos(self, article_id: int) -> None:
        with self.lock, self.db:
            self._row(article_id)
            self.db.execute("DELETE FROM photos WHERE article_id = ?", (article_id,))

    # ---------- Stock ----------
    def book(self, article_id: int, reason: str, amount: int = 1, barcode: str | None = None,
             user: str = "") -> dict:
        """Returns booking id and article.

        reason: add (put away), use (used up), set (corrected count) or low (loose article that is running out)
        """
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
            elif reason == LOW:
                if row["counting"] != LOOSE:
                    raise StoreError("Das geht nur bei Artikeln ohne Anzahl.")
                new = 1
            else:
                raise StoreError("Unbekannte Buchung.")
            new = min(new, 1 if row["counting"] == LOOSE else MAX_QUANTITY)
            self.db.execute("UPDATE articles SET quantity = ?, low = ? WHERE id = ?",
                            (new, int(reason == LOW), article_id))
            # A booking without a change counts too: "used up" on an unknown stock means it is missing now
            cur = self.db.execute(
                "INSERT INTO bookings (ts, article_id, barcode, delta, reason, was_low, user)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (int(time.time()), article_id, barcode, new - old, reason, row["low"], user))
            return {"booking": cur.lastrowid, "delta": new - old, "article": self.article(article_id)}

    def change_amount(self, booking_id: int, amount: int) -> dict:
        """Corrects how many packages were put away or used up, e.g. after scanning one of three."""
        if type(amount) is not int or not 1 <= amount <= MAX_QUANTITY:
            raise StoreError("Diese Menge ist nicht möglich.")
        with self.lock, self.db:
            booking = self.db.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
            if booking is None or booking["undone"]:
                raise NotFoundError("Die Buchung gibt es nicht mehr.")
            row = self._row(booking["article_id"])
            if row["counting"] != PACK or booking["reason"] not in ("add", "use"):
                raise StoreError("Bei dieser Buchung lässt sich die Anzahl nicht ändern.")
            before = row["quantity"] - booking["delta"]
            new = before + amount if booking["reason"] == "add" else before - amount
            new = max(0, min(MAX_QUANTITY, new))
            self.db.execute("UPDATE articles SET quantity = ? WHERE id = ?", (new, row["id"]))
            self.db.execute("UPDATE bookings SET delta = ? WHERE id = ?", (new - before, booking_id))
            return {"booking": booking_id, "delta": new - before, "change": new - before - booking["delta"],
                    "reason": booking["reason"],
                    "article": self.article(row["id"])}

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
            low = int(row["counting"] == LOOSE and quantity > 0 and booking["was_low"])
            self.db.execute("UPDATE articles SET quantity = ?, low = ? WHERE id = ?", (quantity, low, row["id"]))
            self.db.execute("UPDATE bookings SET undone = 1 WHERE id = ?", (booking_id,))
            self.db.execute("DELETE FROM photos WHERE booking_id = ?", (booking_id,))
            return {"article": self.article(row["id"])}

    # ---------- Shopping ----------
    def find(self, name: str) -> int | None:
        """Article for a list item that may be spelled differently, e.g. "Möhren" for "Karotten"."""
        with self.lock:
            hit = names.exact(name, self.own_names())
            if hit is None:
                return None
            # The catalog name may have been renamed by the user and is a spelling now
            row = self.db.execute("SELECT id FROM articles WHERE key = :k UNION ALL"
                                  " SELECT article_id FROM aliases WHERE key = :k",
                                  {"k": names.key(hit.name)}).fetchone()
            return row["id"] if row else None

    def last_product(self, article_id: int) -> dict | None:
        """The product with a barcode that was put away most recently."""
        with self.lock:
            row = self.db.execute(
                "SELECT p.barcode, p.name, p.brand FROM bookings b JOIN products p"
                " ON p.barcode = b.barcode AND p.article_id = b.article_id"
                " WHERE b.article_id = ? AND b.reason = 'add' AND b.undone = 0 ORDER BY b.id DESC LIMIT 1",
                (article_id,)).fetchone()
            return dict(row) if row else None

    def shopping(self) -> dict[int, dict]:
        with self.lock:
            return {r["article_id"]: dict(r) for r in self.db.execute("SELECT * FROM shopping")}

    def set_pending(self, article_id: int, change: str) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO shopping (article_id, pending, seq) VALUES (?, ?, 1)"
                " ON CONFLICT(article_id) DO UPDATE SET pending = excluded.pending, seq = seq + 1",
                (article_id, change))

    def finish_pending(self, article_id: int, seq: int, auto: bool | None) -> None:
        """Marks a change as done unless a newer one has arrived in the meantime. auto=None keeps the flag."""
        with self.lock, self.db:
            if auto is not None:
                self.db.execute("UPDATE shopping SET auto = ? WHERE article_id = ?", (int(auto), article_id))
            self.db.execute("UPDATE shopping SET pending = '' WHERE article_id = ? AND seq = ?", (article_id, seq))

    def set_ordered(self, article_id: int, amount: int) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO shopping (article_id, ordered) VALUES (?, ?)"
                " ON CONFLICT(article_id) DO UPDATE SET ordered = excluded.ordered", (article_id, max(0, amount)))

    def term(self, name: str) -> str:
        with self.lock:
            row = self.db.execute("SELECT search FROM terms WHERE key = ?", (names.key(name),)).fetchone()
            return row["search"] if row else ""

    def set_term(self, name: str, search: object, by: str | None = None) -> None:
        """Stores a Picnic search term with the article, or on its own for other list items. Empty removes it."""
        name = " ".join(name.split())[:80]
        if not names.key(name):
            raise StoreError("Bitte einen Artikel angeben.")
        article_id = self.find(name)
        if article_id is not None:
            self.update(article_id, {"picnic_search": search, **({"picnic_by": by} if by else {})})
            return
        with self.lock, self.db:
            if _term(search):
                self.db.execute("INSERT OR REPLACE INTO terms (key, name, search) VALUES (?, ?, ?)",
                                (names.key(name), name, _term(search)))
            else:
                self.db.execute("DELETE FROM terms WHERE key = ?", (names.key(name),))

    def terms(self) -> list[dict]:
        with self.lock:
            rows = [dict(r) for r in self.db.execute(
                "SELECT name, search FROM terms UNION ALL"
                " SELECT name, picnic_search AS search FROM articles WHERE picnic_search != ''")]
        return sorted(rows, key=lambda r: names.key(r["name"]))

    def setting(self, key: str) -> str:
        with self.lock:
            row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else ""

    def set_setting(self, key: str, value: str) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))

    def add_sync(self, data: dict) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO syncs (data) VALUES (?)", (json.dumps(data, ensure_ascii=False),))
            self.db.execute("DELETE FROM syncs WHERE id <= (SELECT max(id) FROM syncs) - ?", (SYNC_HISTORY,))

    def syncs(self) -> list[dict]:
        with self.lock:
            return [json.loads(r["data"]) for r in self.db.execute("SELECT data FROM syncs ORDER BY id DESC")]

    # ---------- Recipes ----------
    def recipe(self, key: str) -> dict | None:
        """A full recipe that was written during the last days: {"created", "recipe"}"""
        with self.lock:
            row = self.db.execute("SELECT created, data FROM recipes WHERE key = ? AND created > ?",
                                  (key, int(time.time()) - RECIPE_DAYS * 86400)).fetchone()
            return {"created": row["created"], "recipe": json.loads(row["data"])} if row else None

    def save_recipe(self, key: str, recipe: dict) -> None:
        now = int(time.time())
        with self.lock, self.db:
            self.db.execute("DELETE FROM recipes WHERE created <= ?", (now - RECIPE_DAYS * 86400,))
            self.db.execute("INSERT OR REPLACE INTO recipes (key, created, data) VALUES (?, ?, ?)",
                            (key, now, json.dumps(recipe, ensure_ascii=False)))


def _term(value: object) -> str:
    return " ".join(str(value or "").split())[:120]
