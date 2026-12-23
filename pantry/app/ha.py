"""Small client for the Home Assistant REST API (through the Supervisor proxy)."""

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote

log = logging.getLogger("pantry.ha")

UNAVAILABLE = ("unavailable", "unknown")


class HAError(Exception):
    """Home Assistant refused a request or cannot be reached. The message can be shown in the app."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class HomeAssistant:
    def __init__(self, base_url: str = "", token: str = "", timeout: float = 45) -> None:
        self.base_url = (base_url or os.environ.get("HA_URL") or "http://supervisor/core/api").rstrip("/")
        self.token = token or os.environ.get("SUPERVISOR_TOKEN", "")
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: object = None, text: bool = False) -> Any:
        req = urllib.request.Request(  # noqa: S310 - fixed internal URL
            self.base_url + path, method=method, data=None if payload is None else json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            try:
                message = str(json.loads(err.read().decode("utf-8", "replace"))["message"])
            except (ValueError, KeyError, TypeError):
                message = f"Home Assistant meldet einen Fehler ({err.code})."
            if err.code == 401:
                message = "Kein Zugriff auf Home Assistant. Bitte die App neu starten."
            raise HAError(message, err.code) from None
        except OSError as err:
            log.warning("Home Assistant: %s", err)
            raise HAError("Home Assistant ist gerade nicht erreichbar.") from None
        if text:
            return raw
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            raise HAError("Home Assistant hat eine unerwartete Antwort geschickt.") from None

    def service(self, name: str, data: dict, response: bool = False) -> Any:
        domain, _, service = name.partition(".")
        return self._request("POST", f"/services/{domain}/{service}" + ("?return_response" if response else ""), data)

    def template(self, template: str) -> str:
        return self._request("POST", "/template", {"template": template}, text=True)

    def state(self, entity_id: str) -> dict | None:
        try:
            return self._request("GET", f"/states/{quote(entity_id, safe='')}")
        except HAError as err:
            if err.status == 404:
                return None
            raise

    def available(self, entity_id: str) -> bool:
        state = self.state(entity_id)
        return state is not None and state.get("state") not in UNAVAILABLE

    # ---------- To-do lists ----------
    def lists(self, integration: str) -> list[dict]:
        """To-do lists of one integration, as choices for the setup."""
        found = self.template("{{ integration_entities('" + integration + "') | select('match', 'todo\\.')"
                              " | list | tojson }}")
        ids = set(json.loads(found))
        return sorted(({"id": s["entity_id"], "name": s.get("attributes", {}).get("friendly_name", s["entity_id"])}
                       for s in self._request("GET", "/states") if s["entity_id"] in ids), key=lambda x: x["name"])

    def items(self, entity_id: str) -> list[dict]:
        data = self.service("todo.get_items", {"entity_id": entity_id, "status": ["needs_action"]}, response=True)
        answer = (data.get("service_response") or {}).get(entity_id)
        if answer is None:  # Home Assistant skips missing and unavailable lists without an error
            raise HAError("Die Liste ist in Home Assistant gerade nicht verfügbar.")
        return answer.get("items") or []

    def add_item(self, entity_id: str, name: str, description: str = "") -> None:
        data = {"entity_id": entity_id, "item": name}
        if description:
            data["description"] = description
        self.service("todo.add_item", data)

    def update_item(self, entity_id: str, uid: str, **changes: str) -> None:
        self.service("todo.update_item", {"entity_id": entity_id, "item": uid, **changes})

    def remove_item(self, entity_id: str, uid: str) -> None:
        self.service("todo.remove_item", {"entity_id": entity_id, "item": [uid]})
