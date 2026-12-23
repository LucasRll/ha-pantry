"""Keeps the Bring! list in step with the inventory and transfers it to the Picnic cart.

Bring! and Picnic are only reached through their Home Assistant integrations. Changes for Bring!
are stored first and made by a background thread, so nothing gets lost while Home Assistant is away.
"""

import contextlib
import logging
import re
import threading
import time
from datetime import UTC, datetime

import names
from ha import HAError, HomeAssistant
from quantity import parse_quantity
from store import Store, StoreError

log = logging.getLogger("pantry.shopping")

POLL_S = 60
# Home Assistant waits 10 seconds between two requested refreshes of the same integration
REFRESH_WAIT_S = 12.0
RELOAD_WAIT_S = 20.0

# A search for these names finds something else than the household means ("Milch" is any plant-based drink here)
AMBIGUOUS = {names.key(names.PLANT_DRINK_ARTICLE)}

DONE, NOT_FOUND, PARTIAL, NOT_CHECKED, ERROR = "done", "not_found", "partial", "not_checked", "error"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Shopping:
    def __init__(self, store: Store, ha: HomeAssistant, options: dict) -> None:
        self.store = store
        self.ha = ha
        self.max_quantity = int(options.get("max_quantity") or 10)
        self.notification = bool(options.get("notification"))
        self.notify_service = str(options.get("notify_service") or "")
        self.wake = threading.Event()
        self.bring_lock = threading.Lock()  # one writer at a time, otherwise duplicates are possible
        self.open_ids: set[int] = set()  # articles that are on the Bring! list right now
        self.error = ""
        self.refreshed = 0.0  # when a refresh of Picnic was requested last
        self.job_lock = threading.Lock()
        self.job: dict = {"running": False, "total": 0, "done": 0, "current": "", "results": [], "error": "",
                          "cart": []}

    @property
    def bring(self) -> str:
        return self.store.setting("bring")

    @property
    def picnic(self) -> str:
        return self.store.setting("picnic")

    # ---------- Setup ----------
    def setup(self) -> dict:
        return {"bring": self.ha.lists("bring"), "picnic": self.ha.lists("picnic"),
                "current": {"bring": self.bring, "picnic": self.picnic}}

    def connect(self, bring: str, picnic: str) -> None:
        choices = self.setup()
        if bring and bring not in {c["id"] for c in choices["bring"]}:
            raise StoreError("Diese Bring-Liste gibt es nicht.")
        if picnic and not bring:
            raise StoreError("Für Picnic wird auch eine Bring-Liste gebraucht.")
        if picnic and picnic not in {c["id"] for c in choices["picnic"]}:
            raise StoreError("Diesen Picnic-Warenkorb gibt es nicht.")
        self.store.set_setting("bring", bring)
        self.store.set_setting("picnic", picnic)
        self.open_ids = set()
        self.error = ""
        if bring:
            self._refresh_open()

    # ---------- Inventory -> Bring! ----------
    def after_change(self, article: dict, reason: str, was_missing: bool, amount: int = 1) -> None:
        """Decides what a booking means for the shopping list. reason: add | use | set | undo | edit"""
        if not self.bring:
            return
        article_id = article["id"]
        row = self.store.shopping().get(article_id, {})
        ordered = row.get("ordered", 0)
        if reason == "add" and ordered:
            ordered = max(0, ordered - amount) if article["missing"] else 0
            self.store.set_ordered(article_id, ordered)
        change = ""
        if article["missing"]:
            if article["restock"] == "always" and not ordered and (reason == "use" or not was_missing
                                                                    or reason == "add"):
                change = "add"
        elif reason == "add":
            change = "complete"  # bought and put away
        elif row.get("auto") or row.get("pending") == "add":
            change = "remove"  # was only on the list by mistake
        if change:
            self.store.set_pending(article_id, change)
            self.wake.set()

    def request(self, article_ids: list[int]) -> None:
        """Puts articles on the list because the user asked for it, even if they are already on their way."""
        if not self.bring:
            raise StoreError("Es ist noch keine Bring-Liste verbunden.")
        for article_id in article_ids:
            self.store.article(article_id)
        for article_id in article_ids:
            self.store.set_ordered(article_id, 0)
            self.store.set_pending(article_id, "add")
        self.process()

    def status(self, article_id: int, rows: dict[int, dict]) -> str:
        """none | bring | pending | ordered"""
        row = rows.get(article_id, {})
        if row.get("pending") == "add":
            return "pending"
        if article_id in self.open_ids:
            return "bring"
        return "ordered" if row.get("ordered") else "none"

    def _open_items(self) -> dict[int, dict]:
        found: dict[int, dict] = {}
        for item in self.ha.items(self.bring):
            article_id = self.store.find(str(item.get("summary") or ""))
            if article_id is not None and item.get("uid"):
                found.setdefault(article_id, item)
        return found

    def _refresh_open(self) -> None:
        try:
            self.open_ids = set(self._open_items())
            self.error = ""
        except HAError as err:
            self.error = str(err)

    def process(self) -> None:
        """Makes all stored changes in Bring!. What fails stays stored and is tried again later."""
        if not self.bring:
            return
        with self.bring_lock:
            pending = {i: r for i, r in self.store.shopping().items() if r["pending"]}
            try:
                items = self._open_items()
                self.error = ""
                for article_id, row in pending.items():
                    self._apply(article_id, row, items.get(article_id))
                self.open_ids = set(self._open_items() if pending else items)
            except HAError as err:
                log.warning("Bring: %s", err)
                self.error = str(err)

    def _apply(self, article_id: int, row: dict, item: dict | None) -> None:
        auto: bool | None = False
        if row["pending"] == "add":
            article = self.store.article(article_id)
            needed = article["minimum"] - article["quantity"]
            description = f"{needed}x" if needed > 1 else ""
            if item is None:
                self.ha.add_item(self.bring, article["name"], description)
                auto = True
            else:
                auto = None  # keep in mind whether the app or a person has written the item
                current = str(item.get("description") or "")
                if row["auto"] and description and current != description and re.fullmatch(r"(\d+x)?", current):
                    self.ha.update_item(self.bring, item["uid"], description=description)
        elif item is not None and row["pending"] == "complete":
            self.ha.update_item(self.bring, item["uid"], status="completed")
        elif item is not None:
            self.ha.remove_item(self.bring, item["uid"])
        self.store.finish_pending(article_id, row["seq"], auto)

    def run(self) -> None:
        """Background thread."""
        while True:
            self.wake.wait(POLL_S)
            self.wake.clear()
            try:
                self.process()
            except Exception:  # the thread has to survive everything
                log.exception("Updating the Bring list failed")

    # ---------- List for the user interface ----------
    def overview(self) -> dict:
        if not self.bring:
            return {"connected": False}
        items = [self._describe(i) for i in self.ha.items(self.bring) if i.get("uid") and i.get("summary")]
        return {"connected": True, "items": sorted(items, key=lambda i: names.key(i["name"])),
                "max_quantity": self.max_quantity, "picnic": bool(self.picnic)}

    def _describe(self, item: dict) -> dict:
        name = str(item["summary"]).strip()
        description = str(item.get("description") or "")
        article_id = self.store.find(name)
        search, by, product = self.store.term(name), "search", None
        if article_id is not None:
            article = self.store.article(article_id)
            search = article["picnic_search"]
            product = self.store.last_product(article_id)
            by = article["picnic_by"] if product else "search"
        return {"uid": item["uid"], "name": name, "description": description, "article_id": article_id,
                "quantity": parse_quantity(description, self.max_quantity), "search": search, "by": by,
                "product": product, "needs_term": by == "search" and not search and names.key(name) in AMBIGUOUS}

    # ---------- Bring! -> Picnic ----------
    def wake_picnic(self) -> bool:
        """Picnic drops idle connections, and the integration fails once with every dropped one.

        Refreshing first moves that failure to a harmless request. The second refresh then uses a new connection.
        """
        for _ in range(2):
            self.refreshed = time.monotonic()
            self.ha.service("homeassistant.update_entity", {"entity_id": [self.picnic]})
            if self._wait_for_picnic(0):
                return True
            time.sleep(REFRESH_WAIT_S)
        if self._wait_for_picnic(0):
            return True
        self.ha.service("homeassistant.reload_config_entry", {"entity_id": self.picnic})
        return self._wait_for_picnic(RELOAD_WAIT_S)

    def _wait_for_picnic(self, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while not self.ha.available(self.picnic):
            if time.monotonic() >= end:
                return False
            time.sleep(1)
        return True

    def sync_status(self) -> dict:
        with self.job_lock:
            return {**self.job, "results": list(self.job["results"])}

    def start_sync(self, wanted: dict[str, int]) -> dict:
        """wanted: uid of the Bring! item -> number of packages"""
        if not self.picnic:
            raise StoreError("Es ist noch kein Picnic-Warenkorb verbunden.")
        items = [{**i, "quantity": max(1, min(wanted[i["uid"]], self.max_quantity))}
                 for i in self.overview()["items"] if i["uid"] in wanted]
        if not items:
            raise StoreError("Keiner der ausgewählten Artikel steht noch auf der Bring-Liste.")
        with self.job_lock:
            if self.job["running"]:
                raise StoreError("Es läuft schon eine Übertragung.")
            self.job = {"running": True, "total": len(items), "done": 0, "current": "", "results": [], "error": "",
                        "started": _now(), "cart": []}
        threading.Thread(target=self._sync, args=(items,), daemon=True).start()
        return self.sync_status()

    def _set_job(self, **values: object) -> None:
        with self.job_lock:
            self.job.update(values)

    def _sync(self, items: list[dict]) -> None:
        try:
            if not self.wake_picnic():
                raise HAError("Picnic ist gerade nicht erreichbar. Es wurde nichts übertragen.")
            entry_id = self.ha.template("{{ config_entry_id('" + self.picnic + "') }}").strip()
            for item in items:
                self._set_job(current=item["name"])
                result = {k: item[k] for k in ("uid", "name", "quantity")} | self._transfer(item, entry_id)
                with self.job_lock:
                    self.job["results"].append(result)
                    self.job["done"] += 1
            self._set_job(cart=self._cart())
        except HAError as err:
            self._set_job(error=str(err))
        except Exception:  # the job must never stay in the state "running"
            log.exception("Transfer to Picnic failed")
            self._set_job(error="Interner Fehler. Details stehen im Protokoll der App.")
        finally:
            job = self.sync_status()
            with contextlib.suppress(Exception):
                self.store.add_sync({k: job[k] for k in ("started", "total", "results", "error")})
            self._set_job(running=False, current="")
            self._notify(job)
            self.wake.set()

    def _transfer(self, item: dict, entry_id: str) -> dict:
        try:
            result = self._to_cart(item, entry_id)
        except HAError as err:
            log.warning("Picnic, %s: %s", item["name"], err)
            return {"status": ERROR, "message": str(err), "via": ""}
        if result["status"] != DONE:
            return result
        if item["article_id"] is not None:
            with contextlib.suppress(StoreError):  # deleted in the meantime
                self.store.set_ordered(item["article_id"], item["quantity"])
        try:
            self.ha.update_item(self.bring, item["uid"], status="completed")
        except HAError as err:
            return {**result, "status": NOT_CHECKED, "message": f"Im Warenkorb, aber in Bring nicht abgehakt: {err}"}
        self.open_ids.discard(item["article_id"])
        return result

    def _to_cart(self, item: dict, entry_id: str) -> dict:
        count = item["quantity"]
        unknown = ""
        if item["by"] == "barcode" and entry_id not in ("", "None"):
            product = item["product"]
            try:
                self.ha.service("picnic.add_product", {"config_entry_id": entry_id, "gtin": product["barcode"],
                                                       "amount": count})
                return {"status": DONE, "message": "", "via": product["name"] or product["barcode"]}
            except HAError as err:
                # 400 means that nothing was added because Picnic does not know the barcode.
                # After any other error the product may be in the cart, so do not add another one.
                if err.status != 400:
                    raise
                unknown = "Picnic führt das zuletzt gekaufte Produkt nicht. "
        search = item["search"]
        if not search:
            if names.key(item["name"]) in AMBIGUOUS:
                return {"status": NOT_FOUND, "via": "",
                        "message": f"{unknown}Bitte einen Suchbegriff festlegen, zum Beispiel „Haferdrink“."}
            search = item["name"]
        for added in range(count):
            try:
                self.ha.add_item(self.picnic, search)  # takes the first search result
            except HAError as err:
                if added:
                    return {"status": PARTIAL, "via": search,
                            "message": f"Nur {added} von {count} im Warenkorb: {err}"}
                if err.status != 400:
                    raise
                return {"status": NOT_FOUND, "via": search, "message": f"{unknown}Nichts gefunden für „{search}“."}
        return {"status": DONE, "message": "", "via": f"Suche „{search}“"}

    def _cart(self) -> list[str]:
        """What is in the cart now, so that wrong search results are noticed."""
        with contextlib.suppress(HAError):
            # Within the cooldown Home Assistant would answer with the old cart
            time.sleep(max(0.0, self.refreshed + REFRESH_WAIT_S - time.monotonic()))
            self.ha.service("homeassistant.update_entity", {"entity_id": [self.picnic]})
            return [str(i.get("summary")) for i in self.ha.items(self.picnic)]
        return []

    def _notify(self, job: dict) -> None:
        done = sum(r["status"] == DONE for r in job["results"])
        lines = [f"{done} von {job['total']} Artikeln in den Picnic-Warenkorb gelegt."]
        lines += [f"- {r['name']}: {r['message']}" for r in job["results"] if r["status"] != DONE]
        if job["error"]:
            lines.append(job["error"])
        targets = (["persistent_notification.create"] if self.notification else []) + \
            ([self.notify_service] if self.notify_service else [])
        for target in targets:
            try:
                self.ha.service(target, {"title": "Einkauf", "message": "\n".join(lines)})
            except HAError as err:
                log.warning("Notification via %s failed: %s", target, err)
