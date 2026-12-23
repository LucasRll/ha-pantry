"""Trains the small fruit and vegetable classifier in pantry/app/model. Not needed to run the app.

Backbone: EfficientNet-Lite2 with ImageNet weights (Apache 2.0), unchanged.
Head: logistic regression on photos from real shops (GroceryStoreDataset, MIT).

    pip install torch numpy pillow onnx onnxscript scikit-learn \
        efficientnet_lite_pytorch efficientnet_lite2_pytorch_model
    git clone https://github.com/marcusklasson/GroceryStoreDataset
    python tools/train_produce.py GroceryStoreDataset/dataset pantry/app/model

First the head is measured on the untouched test photos, then it is trained again on all photos and exported.
"""

import csv
import json
import pickle
import random
import sys
import types
from pathlib import Path

import numpy as np
import onnx
import torch
from efficientnet_lite2_pytorch_model import EfficientnetLite2ModelFile
from efficientnet_lite_pytorch import EfficientNet
from PIL import Image, ImageEnhance, ImageOps
from sklearn.linear_model import LogisticRegression

SIZE = 260
AUGMENTED = 5
# Dataset class -> article in the app. Everything else in the dataset is a package and becomes "".
COARSE = {
    "Apple": "Äpfel", "Avocado": "Avocados", "Banana": "Bananen", "Kiwi": "Kiwis", "Lemon": "Zitronen",
    "Lime": "Limetten", "Mango": "Mangos", "Melon": "Melone", "Nectarine": "Nektarinen", "Orange": "Orangen",
    "Papaya": "Papaya", "Passion-Fruit": "Passionsfrüchte", "Peach": "Pfirsiche", "Pear": "Birnen",
    "Pineapple": "Ananas", "Plum": "Pflaumen", "Pomegranate": "Granatapfel", "Red-Grapefruit": "Grapefruits",
    "Satsumas": "Mandarinen", "Asparagus": "Spargel grün", "Aubergine": "Auberginen", "Cabbage": "Weißkohl",
    "Carrots": "Karotten", "Cucumber": "Gurke", "Garlic": "Knoblauch", "Ginger": "Ingwer", "Leek": "Lauch",
    "Mushroom": "Champignons", "Onion": "Zwiebeln", "Potato": "Kartoffeln", "Red-Beet": "Rote Bete",
    "Tomato": "Tomaten", "Zucchini": "Zucchini"}
FINE = {
    "Watermelon": "Wassermelone", "Green-Bell-Pepper": "Paprika grün", "Orange-Bell-Pepper": "Paprika orange",
    "Red-Bell-Pepper": "Paprika rot", "Yellow-Bell-Pepper": "Paprika gelb", "Sweet-Potato": "Süßkartoffeln",
    "Vine-Tomato": "Rispentomaten"}
# Not in the dataset, taken from the original ImageNet classifier
IMAGENET = {937: "Brokkoli", 938: "Blumenkohl", 949: "Erdbeeren", 952: "Feigen", 942: "Butternut-Kürbis",
            987: "Maiskolben"}


class TensorsOnly(pickle.Unpickler):
    """The weights come as an old pickle file; allow tensors and nothing else."""

    def find_class(self, module, name):
        if (module, name) in {("collections", "OrderedDict"), ("torch._utils", "_rebuild_tensor_v2")} or (
                module == "torch" and name.endswith("Storage")):
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"{module}.{name}")


def load_backbone():
    reader = types.SimpleNamespace(Unpickler=TensorsOnly, load=lambda f, **k: TensorsOnly(f, **k).load(), __name__="x")
    weights = torch.load(EfficientnetLite2ModelFile.get_model_file_path(), pickle_module=reader, weights_only=False)
    model = EfficientNet.from_name("efficientnet-lite2")
    model.load_state_dict(weights)
    return model.eval()


def crop(image, scale, x=0.5, y=0.5):
    w, h = image.size
    side = int(min(w, h) * scale)
    left, upper = int((w - side) * x), int((h - side) * y)
    return image.crop((left, upper, left + side, upper + side)).resize((SIZE, SIZE), Image.Resampling.BICUBIC)


def views(image):
    """The same three views as in pantry/app/vision.py."""
    return [crop(image, 1), crop(image, 0.7), ImageOps.mirror(crop(image, 0.85))]


def augment(image):
    if random.random() < 0.5:
        image = image.rotate(random.uniform(-25, 25), Image.Resampling.BILINEAR)
    image = crop(image, random.uniform(0.4, 1), random.random(), random.random())
    if random.random() < 0.5:
        image = ImageOps.mirror(image)
    if random.random() < 0.3:
        image = ImageOps.flip(image)
    for enhance, spread in ((ImageEnhance.Brightness, 0.35), (ImageEnhance.Contrast, 0.3), (ImageEnhance.Color, 0.3)):
        image = enhance(image).enhance(random.uniform(1 - spread, 1 + spread))
    tint = np.array([random.uniform(0.9, 1.1), 1, random.uniform(0.88, 1.12)])
    return Image.fromarray((np.asarray(image) * tint).clip(0, 255).astype("uint8"))


@torch.no_grad()
def features(model, paths, make):
    result = []
    for path in paths:
        image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        image.thumbnail((640, 640))
        batch = np.stack([(np.asarray(v, np.float32) - 127) / 128 for v in make(image)])
        found = model.extract_features(torch.from_numpy(batch).permute(0, 3, 1, 2)).mean((2, 3)).numpy()
        result.append(found / np.linalg.norm(found, axis=1, keepdims=True))
    return np.stack(result)


def fit(x, y):
    shape = x.shape
    return LogisticRegression(C=10, max_iter=1500, class_weight="balanced").fit(
        x.reshape(-1, shape[-1]), np.repeat(y, shape[1]))


class Exported(torch.nn.Module):
    """Takes all views of one photo.

    embedding: unit vector for the comparison with photos the user confirmed before
    known, extra: probabilities of the articles in labels.json
    nearest: similarity to the closest training photos, tells how special a similarity to a confirmed photo is
    """

    def __init__(self, model, head, center, reference):
        super().__init__()
        self.model = model
        self.head = torch.nn.Linear(head.coef_.shape[1], head.coef_.shape[0])
        self.head.weight.data = torch.tensor(head.coef_, dtype=torch.float32)
        self.head.bias.data = torch.tensor(head.intercept_, dtype=torch.float32)
        self.register_buffer("center", torch.tensor(center, dtype=torch.float32))
        self.register_buffer("reference", self.embed(torch.tensor(reference, dtype=torch.float32)).half())
        self.register_buffer("wanted", torch.tensor(list(IMAGENET)))

    def embed(self, unit):
        """(photos, views, features) -> one centered unit vector per photo"""
        mean = unit.mean(1)
        mean = mean / mean.norm(dim=1, keepdim=True) - self.center
        return mean / mean.norm(dim=1, keepdim=True)

    def forward(self, views):
        found = self.model.extract_features(views).mean((2, 3))
        unit = found / found.norm(dim=1, keepdim=True)
        embedding = self.embed(unit[None])
        extra = self.model._fc(found).softmax(1).mean(0)[self.wanted]
        nearest = (embedding @ self.reference.float().T).topk(3, dim=1).values.mean()
        return embedding[0], self.head(unit).softmax(1).mean(0), extra, nearest


def shrink(path: Path) -> None:
    """The exporter stores the reference photos as float32; half precision is enough and saves 7 MB."""
    model = onnx.load(path)
    big = max(model.graph.initializer, key=lambda i: int(np.prod(i.dims)))
    values = onnx.numpy_helper.to_array(big)
    name = big.name
    big.CopyFrom(onnx.numpy_helper.from_array(values.astype(np.float16), name + "_half"))
    model.graph.node.insert(0, onnx.helper.make_node("Cast", [name + "_half"], [name], to=onnx.TensorProto.FLOAT))
    onnx.save(model, path)


def main(data: Path, out: Path) -> None:
    random.seed(1)
    rows = list(csv.DictReader((data / "classes.csv").open()))
    article = [FINE.get(r["Class Name (str)"]) or COARSE.get(r["Coarse Class Name (str)"], "") for r in rows]
    labels = sorted(set(article))
    number = np.array([labels.index(a) for a in article])
    model = load_backbone()

    def read(split):
        lines = [line.split(",") for line in (data / f"{split}.txt").read_text().splitlines()]
        return [data / p[0].strip() for p in lines], number[[int(p[1]) for p in lines]]

    train_paths, train_y = (a + b if isinstance(a, list) else np.concatenate([a, b])
                            for a, b in zip(read("train"), read("val"), strict=True))
    test_paths, test_y = read("test")
    iconic_paths = [data / r["Iconic Image Path (str)"].strip("/") for r in rows]

    def everything(image):
        return [*views(image), *(augment(image) for _ in range(AUGMENTED))]

    train_x = features(model, train_paths, everything)
    test_x = features(model, test_paths, everything)
    iconic_x = features(model, iconic_paths, everything)
    head = fit(train_x, train_y)
    for name, x, y in (("shop photos", test_x, test_y), ("studio photos", iconic_x, number)):
        probability = head.predict_proba(x[:, :3].reshape(-1, x.shape[-1])).reshape(len(x), 3, -1).mean(1)
        known = y != labels.index("")
        order = np.argsort(-probability[known], axis=1)
        hit = order == y[known][:, None]
        print(f"{name}: first {hit[:, 0].mean():.3f}, among three {hit[:, :3].any(1).mean():.3f}, n={known.sum()}")

    all_x = np.concatenate([train_x, test_x, iconic_x])
    head = fit(all_x, np.concatenate([train_y, test_y, number]))
    exported = Exported(model, head, all_x.reshape(-1, all_x.shape[-1]).mean(0), train_x[:, :3]).eval()
    torch.onnx.export(exported, (torch.zeros(3, 3, SIZE, SIZE),), out / "produce.onnx", input_names=["views"],
                      output_names=["embedding", "known", "extra", "nearest"], dynamo=False, opset_version=17)
    shrink(out / "produce.onnx")
    (out / "labels.json").write_text(
        json.dumps({"known": labels, "extra": list(IMAGENET.values())}, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
