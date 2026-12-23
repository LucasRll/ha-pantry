"""Recognises fruit and vegetables on photos, entirely on this machine.

model/produce.onnx knows about 45 kinds (see tools/train_produce.py). On top of that every photo the user
confirms is remembered as a short list of numbers, so other varieties are learned while using the app.
"""

import io
import json
import logging
import os
import secrets
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, NamedTuple

import claude
import names
from store import Store, StoreError

log = logging.getLogger("pantry.vision")

# onnxruntime sends usage data to Microsoft by default. It reads this variable when it is loaded;
# its function disable_telemetry_events() comes too late.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

MODEL_DIR = Path(__file__).parent / "model"
SIZE = 260
VIEWS = ((1.0, False), (0.7, False), (0.85, True))  # part of the picture, mirrored
MAX_PIXELS = 4096 * 4096
# Above SURE, 98 of 100 test photos were right. Lower values are risky for kinds the model has never seen:
# it takes them for something similar.
SURE = 0.7
PACKAGE = 0.5
LISTED = 0.02
CANDIDATES = 3
# How much closer than the training photos a remembered photo has to be, and how sharp the transition is
MARGIN = -0.05
SOFTNESS = 0.05
MEMORY = 0.9  # the rest is left for the model, so its suggestions stay visible after a wrong confirmation
OPEN_PHOTOS = 10
MAX_NAMES = 30


class Photo(NamedTuple):
    jpeg: bytes
    vector: bytes | None  # None if the local recognition is not available


class Model:
    """Loaded with the first photo, needs about 150 MB of memory."""

    def __init__(self) -> None:
        # Imported here because the rest of the app has to work without it
        import onnxruntime  # type: ignore[import-untyped]

        onnxruntime.set_default_logger_severity(3)  # errors only, not that there is no graphics card
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        options.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(MODEL_DIR / "produce.onnx", options,
                                                    providers=["CPUExecutionProvider"])
        self.labels = json.loads((MODEL_DIR / "labels.json").read_text("utf-8"))

    def run(self, image: Any) -> tuple[Any, dict[str, float], float]:
        """Returns the embedding, the probability per label and the similarity to the closest training photos."""
        import numpy as np
        from PIL import Image, ImageOps

        views = []
        for part, mirrored in VIEWS:
            side = int(min(image.size) * part)
            left, top = (image.width - side) // 2, (image.height - side) // 2
            view = image.crop((left, top, left + side, top + side)).resize((SIZE, SIZE), Image.Resampling.BICUBIC)
            views.append(np.asarray(ImageOps.mirror(view) if mirrored else view, np.float32))
        batch = ((np.stack(views) - 127) / 128).transpose(0, 3, 1, 2)
        embedding, known, extra, nearest = self.session.run(None, {"views": batch})
        rest = max(0.0, 1 - float(extra.sum()))
        scores = {label: float(p) * rest for label, p in zip(self.labels["known"], known, strict=True)}
        scores.update({label: float(p) for label, p in zip(self.labels["extra"], extra, strict=True)})
        return embedding, scores, float(nearest)


class Vision:
    def __init__(self, store: Store, options: dict) -> None:
        self.store = store
        self.api_key = options.get("claude_api_key") if options.get("photo_claude", True) else ""
        self.claude_model = options.get("claude_model", "")
        self.lock = threading.Lock()
        self.model: Model | None = None
        self.photos: OrderedDict[str, Photo] = OrderedDict()

    def recognize(self, jpeg: bytes) -> dict:
        """Suggests articles for a photo. Nothing is booked."""
        image = _open(jpeg)
        scores: dict[str, float] = {}
        vector, note = None, ""
        try:
            with self.lock:
                self.model = self.model or Model()
                embedding, scores, nearest = self.model.run(image)
            vector = embedding.astype("float16").tobytes()
            scores = self._with_memory(scores, embedding, nearest)
        except Exception:  # e.g. a processor without support; typing and Claude still work
            log.exception("The local photo recognition does not work")
            note = "Die Erkennung auf diesem Gerät funktioniert nicht."
        package = scores.pop("", 0.0)
        ranked = sorted(scores, key=lambda n: -scores[n])[:CANDIDATES]
        best = scores[ranked[0]] if ranked else 0.0
        token = secrets.token_hex(8)
        with self.lock:
            self.photos[token] = Photo(jpeg, vector)
            while len(self.photos) > OPEN_PHOTOS:
                self.photos.popitem(last=False)
        return {"photo": token, "names": [n for n in ranked if scores[n] >= LISTED], "sure": best >= SURE,
                "package": package > max(best, PACKAGE), "claude": bool(self.api_key), "note": note}

    def _with_memory(self, scores: dict[str, float], embedding: Any, nearest: float) -> dict[str, float]:
        """Adds the photos the user confirmed before and uses the names the user has given to the articles."""
        import numpy as np

        seen: dict[str, float] = {}
        for name, vector in self.store.photos():
            similarity = float(np.frombuffer(vector, "float16").astype("float32") @ embedding)
            seen[name] = max(seen.get(name, -1.0), similarity)
        learned = {n: float(MEMORY / (1 + np.exp((nearest + MARGIN - s) / SOFTNESS))) for n, s in seen.items()}
        rest = 1 - max(learned.values(), default=0.0)
        result: dict[str, float] = {}
        for label, p in scores.items():
            name = self._name(label) if label else ""
            result[name] = result.get(name, 0.0) + p * rest
        for name, p in learned.items():
            result[name] = result.get(name, 0.0) + p
        return result

    def _name(self, label: str) -> str:
        """The article name in this pantry, e.g. "Karotten" for "Möhren"."""
        ident = self.store.find(label)
        if ident is not None:
            return self.store.article(ident)["name"]
        hit = names.exact(label, {})
        return hit.name if hit else label

    def _photo(self, token: str) -> Photo:
        with self.lock:
            photo = self.photos.get(token)
        if photo is None:
            raise StoreError("Das Foto ist nicht mehr da. Bitte nochmal fotografieren.")
        return photo

    def ask_claude(self, token: str) -> dict:
        photo = self._photo(token)
        if not self.api_key:
            raise StoreError("Claude ist für Fotos nicht eingerichtet.")
        known = sorted({*self.store.own_names().values(), *(n for n, _ in names.CATALOG.values())})
        found = claude.recognize(self.api_key, self.claude_model, photo.jpeg, known)
        return {"names": list(dict.fromkeys(self._name(n) for n in found))}

    def vector(self, token: str) -> bytes | None:
        return self._photo(token).vector

    def close(self, token: str) -> None:
        with self.lock:
            self.photos.pop(token, None)


def _open(jpeg: bytes) -> Any:
    from PIL import Image

    try:
        file = Image.open(io.BytesIO(jpeg), formats=["JPEG"])
        if file.width * file.height > MAX_PIXELS or min(file.size) < 32:
            raise StoreError("Das Foto hat keine passende Größe.")
        image = file.convert("RGB")
    except (OSError, SyntaxError, ValueError):
        raise StoreError("Das Foto ist nicht lesbar.") from None
    image.thumbnail((640, 640))
    return image
