"""Fakes for the Claude Messages API and for Tandoor, together on one port."""

import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

IDEAS = {"suggestions": [
    {"title": "Penne mit Räuchertofu", "description": "Schnelle Pfanne mit rauchiger Note und Tomaten.",
     "time_minutes": 25, "difficulty": "leicht", "used_ingredients": ["Penne", "Räuchertofu"],
     "missing_ingredients": ["Basilikum"], "source_name": "Beispielküche", "source_url": "https://example.org/penne"},
    {"title": "Linsencurry", "description": "Cremig und mild.", "time_minutes": 30, "difficulty": "leicht",
     "source_name": "", "source_url": "javascript:alert(1)"}]}
RECIPE = {"recipe": {
    "title": "Penne mit Räuchertofu", "servings": 2, "time_minutes": 25,
    "ingredients": [{"amount": "250 g", "name": "Penne", "article": "Penne"},
                    {"amount": "200 g", "name": "Räuchertofu (gewürfelt)", "article": "Räuchertofu"},
                    {"amount": "1 TL", "name": "Oregano", "article": "Oregano", "basic": True},
                    {"amount": "1/2 TL", "name": "Salz", "article": "Salz"},
                    {"amount": "1 Bund", "name": "Basilikum (frisch)", "article": "Basilikum"}],
    "steps": [{"text": "Penne in reichlich Salzwasser bissfest kochen.", "minutes": 10},
              {"text": "Räuchertofu würfeln und knusprig anbraten.", "minutes": 8},
              {"text": "Alles vermengen und mit Basilikum servieren.", "minutes": None}],
    "tips": ["Etwas Nudelwasser macht die Pfanne cremiger."],
    "source_name": "Beispielküche", "source_url": "https://example.org/penne"}}


class FakeServices:
    def __init__(self) -> None:
        self.prompts: list[dict] = []
        self.saved: list[dict] = []
        self.status = 200
        self.sorted_into = {"Zitronengras": "Obst & Gemüse", "Dings": "Unsinn"}
        self.on_photo: list = ["Möhren", "Kohlrabi"]
        self.delay = 0.0
        self.foods = {"Penne": 1, "Räuchertofu": 2}
        self.recipe = {"id": 7, "name": "Nudelauflauf", "description": "Aus dem Ofen", "working_time": 20,
                       "waiting_time": 25, "servings": 4, "keywords": [], "steps": [
                           {"name": "", "instruction": "Alles schichten und backen.", "time": 25, "ingredients": [
                               {"food": {"name": "Penne"}, "amount": 400, "unit": {"name": "g"}},
                               {"food": {"name": "Tomaten"}, "amount": 3, "unit": None, "note": "reif"}]}]}

    def claude(self, payload: dict) -> tuple[int, dict]:
        self.prompts.append(payload)
        time.sleep(self.delay)
        if self.status != 200:
            return self.status, {"error": {"message": "invalid x-api-key"}}
        content = payload["messages"][0]["content"]
        if "kategorien" in content:
            found = {n: self.sorted_into.get(n, "Sonstiges") for n in json.loads(content)["artikel"]}
            return 200, {"stop_reason": "end_turn", "content": [
                {"type": "text", "text": json.dumps({"categories": found}, ensure_ascii=False)}]}
        if isinstance(content, list):  # a photo
            return 200, {"stop_reason": "end_turn", "content": [
                {"type": "text", "text": json.dumps({"articles": self.on_photo}, ensure_ascii=False)}]}
        answer = IDEAS if "Aufgabe: Recherchiere" in content else RECIPE
        return 200, {"stop_reason": "end_turn", "usage": {"input_tokens": 1, "output_tokens": 1},
                     "content": [{"type": "text", "text": "Gern!\n" + json.dumps(answer)}]}

    def tandoor(self, method: str, path: str, query: dict, body: dict | None) -> tuple[int, object]:
        if path == "/api/food/":
            name = query["query"][0]
            return 200, {"results": [{"id": i, "name": n} for n, i in self.foods.items() if n == name]}
        if path == "/api/recipe/" and method == "POST":
            self.saved.append(body or {})
            return 201, {"id": 99}
        if path == "/api/recipe/":
            if "query" in query:
                return 200, {"results": [{"id": 99, "name": r["name"]} for r in self.saved]}
            return 200, {"results": [self.recipe] if query["foods"] == ["1"] else []}
        if re.fullmatch(r"/api/recipe/7/", path):
            return 200, self.recipe
        return 404, {}


def serve(fake: FakeServices, port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_any(self):
            url = urlparse(self.path)
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.loads(raw) if raw else None
            if url.path == "/v1/messages":
                status, answer = fake.claude(body)
            else:
                status, answer = fake.tandoor(self.command, url.path, parse_qs(url.query), body)
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = handle_any  # noqa: N815

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    demo = FakeServices()
    demo.delay = 2.5
    serve(demo, int(sys.argv[1]))
    threading.Event().wait()
