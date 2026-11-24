"""Builds the installation catalog: ``python -m src.infra.demo_catalog`` -> ``data/full/``.

``data/`` keeps the 17-product seed the benchmark's ground truth is written for
(``eval/fixtures/cases.json`` lists every viable combination and grades every
jacket of it). ``data/full/`` is the demo catalog ``run.py`` starts with: 150
products, many colors, day and night garments, black jackets and tuxedos, and a
photo for each one.

The catalog is generated, not typed: the same seed gives the same file, and
every description says what the RAG needs (fabric, color, season, occasion and
what it pairs with). Photos are free-licensed Pexels images (pexels.com/license),
chosen by color and garment and checked to answer HTTP 200 image/jpeg; several
products of the same color share a photo.
"""
from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

from src.infra.config import ROOT

OUT = ROOT / "data" / "full"
SEED = 2026

# color key -> (name in the product, catalog color_name, hex, is it a dark/formal color?)
COLORS = {
    "black": ("negro", "negro", "#111114", True),
    "navy": ("azul marino", "azul", "#1C2841", True),
    "midnight": ("azul noche", "azul", "#1F2A44", True),
    "royal": ("azul francia", "azul", "#2B4C9B", False),
    "charcoal": ("gris carbón", "gris", "#36393F", True),
    "grey": ("gris medio", "gris", "#6B7078", True),
    "light_grey": ("gris perla", "gris", "#B9BDC2", False),
    "bottle": ("verde botella", "verde", "#1E3B2F", True),
    "olive": ("verde oliva", "verde", "#5B6236", False),
    "burgundy": ("bordó", "bordó", "#5A1A2A", True),
    "brown": ("marrón chocolate", "marrón", "#4A2E1F", False),
    "camel": ("camel", "camel", "#B98A55", False),
    "beige": ("beige arena", "beige", "#CDB894", False),
    "ivory": ("blanco roto", "blanco", "#ECE6DA", False),
    "white": ("blanco", "blanco", "#F7F7F5", False),
    "sky": ("celeste", "celeste", "#9FC3E3", False),
    "pink": ("rosa", "rosa", "#E8B4C0", False),
    "print": ("estampado tropical", "estampado", "#4F8A5B", False),
    "check": ("a cuadros", "cuadros", "#7A3B3B", False),
}

# fabric key -> (name, season, base price, formal?, description of the fabric)
JACKET_FABRICS = {
    "linen": ("lino", "summer", 175000, False, "Lino liviano y fresco para días de calor"),
    "linen_blend": ("mezcla lino", "summer", 189000, True, "Mezcla de lino y lana fría que se arruga menos"),
    "tropical": ("tropical", "summer", 198000, True, "Lana tropical liviana, formal y respirable"),
    "cotton": ("algodón", "summer", 125000, False, "Algodón liviano, de corte relajado"),
    "seersucker": ("seersucker", "summer", 139000, False, "Seersucker rayado, fresco y desestructurado"),
    "wool": ("lana", "winter", 215000, True, "Lana peinada de abrigo medio"),
    "flannel": ("franela", "winter", 189000, False, "Franela de lana, cálida y de textura suave"),
    "tweed": ("tweed", "winter", 174000, False, "Tweed de textura marcada, de estilo campestre"),
    "corduroy": ("pana", "winter", 158000, False, "Pana de canutillo, informal y abrigada"),
    "velvet": ("terciopelo", "winter", 259000, True, "Terciopelo de brillo suave para fiestas de invierno"),
}

# (fabric, color) pairs, chosen so every color appears in fabrics where it is plausible.
JACKET_MODELS = [
    ("tropical", "black"), ("wool", "black"), ("linen_blend", "black"), ("velvet", "black"),
    ("tropical", "navy"), ("linen_blend", "navy"), ("wool", "navy"), ("linen", "navy"), ("flannel", "navy"),
    ("tropical", "midnight"), ("linen", "midnight"), ("wool", "midnight"), ("velvet", "midnight"),
    ("cotton", "royal"), ("linen", "royal"),
    ("tropical", "charcoal"), ("linen_blend", "charcoal"), ("wool", "charcoal"), ("flannel", "charcoal"),
    ("tropical", "grey"), ("wool", "grey"), ("flannel", "grey"), ("tweed", "grey"),
    ("linen", "light_grey"), ("cotton", "light_grey"), ("seersucker", "light_grey"),
    ("linen_blend", "bottle"), ("tropical", "bottle"), ("velvet", "bottle"), ("wool", "bottle"),
    ("corduroy", "olive"), ("cotton", "olive"), ("tweed", "olive"),
    ("velvet", "burgundy"), ("wool", "burgundy"), ("linen_blend", "burgundy"),
    ("tweed", "brown"), ("corduroy", "brown"), ("flannel", "brown"),
    ("wool", "camel"), ("cotton", "camel"), ("linen", "camel"),
    ("linen", "beige"), ("cotton", "beige"), ("seersucker", "beige"),
    ("linen", "ivory"), ("cotton", "ivory"), ("linen", "white"),
    ("linen", "sky"), ("seersucker", "sky"), ("cotton", "sky"),
]

SHIRT_FABRICS = {
    "poplin": ("poplín", "summer", 52000, True, "Poplín de algodón, liso y de cuello firme"),
    "linen_cotton": ("lino-algodón", "summer", 54900, True, "Lino y algodón, fresca para el verano"),
    "oxford": ("oxford", "summer", 46000, False, "Oxford de algodón con botones en el cuello"),
    "linen": ("lino", "summer", 49000, False, "Lino puro, informal y fresco"),
    "twill": ("twill", "winter", 56000, True, "Twill de algodón de trama diagonal, para la noche"),
    "flannel": ("franela", "winter", 42900, False, "Franela abrigada y casual"),
}

SHIRT_MODELS = [
    ("poplin", "white"), ("linen_cotton", "white"), ("twill", "white"), ("oxford", "white"), ("linen", "white"),
    ("poplin", "sky"), ("oxford", "sky"), ("linen", "sky"), ("twill", "sky"),
    ("poplin", "pink"), ("oxford", "pink"), ("linen", "pink"),
    ("poplin", "black"), ("twill", "black"),
    ("poplin", "light_grey"), ("twill", "light_grey"),
    ("linen", "beige"), ("linen_cotton", "beige"), ("oxford", "navy"), ("linen", "navy"),
    ("linen", "print"), ("linen_cotton", "print"),
    ("flannel", "check"), ("flannel", "burgundy"), ("flannel", "olive"),
]

# Free Pexels photos (pexels.com/license), by garment and color group; all checked with HTTP HEAD.
PHOTOS = {
    "jacket": {
        "black": [3848681, 5689163, 653429, 18323729, 11600280],
        "tuxedo": [37263534, 29133443, 28531265],
        "blue": [2767159, 1093926, 6981885, 8440479, 18675126, 34687888, 17093685],
        "light_blue": [936043, 10112436, 11357069],
        "grey": [8371721, 1188047, 14379330, 2173354, 1405963, 8370863],
        "beige": [3184328, 9154686, 9154709, 18031039, 10679231],
        "burgundy": [2865977, 35082003, 4826351],
        "green": [18765234, 18765235, 8091670, 14258488, 30033742],
        "brown": [18726876, 5868722, 13211527, 7778197, 9464623],
        "white": [14072788, 29797332, 8555392],
        "camel": [23885853, 7429546],
    },
    "trousers": {
        "black": [769729, 4421758, 6981885],
        "beige": [12056637, 8525633, 17089178, 11000250, 12661575, 7576509],
        "grey": [17941227, 35414994, 8250140, 2897528, 27046025, 6326214, 34299170],
        "blue": [19383843, 18675127],
        "white": [18731638, 17901281, 11749598, 8249228],
    },
    "shoes": {
        "black": [999455, 292999],
        "brown": [5669253, 12031206, 293406, 1122605],
        "boat": [186035],
        "boots": [4637874, 20224157, 11478987, 6310116, 4357439],
        "sneakers": [10497369, 9660927, 7176970, 2539757],
    },
    "shirt": {
        "white": [901424, 3986129, 716411, 1043474],
        "blue": [11276481, 3973335],
        "check": [1040871, 769732, 8133068],
        "print": [13096946, 18292596, 18532349],
        "black": [7580992, 11763896, 11091557],
        "pink": [3777568, 4665732, 12963852],
        "beige": [8422384],
    },
}
PHOTO_GROUP = {
    "jacket": {"black": "black", "navy": "blue", "midnight": "blue", "royal": "light_blue", "charcoal": "grey",
               "grey": "grey", "light_grey": "grey", "bottle": "green", "olive": "green", "burgundy": "burgundy",
               "brown": "brown", "camel": "camel", "beige": "beige", "ivory": "white", "white": "white",
               "sky": "light_blue"},
    "shirt": {"white": "white", "sky": "blue", "navy": "blue", "pink": "pink", "black": "black", "light_grey": "white",
              "beige": "beige", "print": "print", "check": "check", "burgundy": "check", "olive": "check"},
}

# Trousers: fabric key -> (name, season, base price, dress?, description)
TROUSERS_FABRICS = {
    "dress_wool": ("de vestir en lana fría", "all", 89000, True, "Lana fría de caída recta, con raya"),
    "tropical": ("de vestir tropical", "summer", 84000, True, "Lana tropical liviana para el verano"),
    "gabardine": ("de gabardina", "all", 69000, True, "Gabardina de algodón, versátil"),
    "chino": ("chino de algodón", "summer", 54000, False, "Chino de algodón con algo de elastano"),
    "linen": ("de lino", "summer", 62000, False, "Lino fresco, de corte relajado"),
    "flannel": ("de franela", "winter", 79000, False, "Franela de lana, abrigada"),
    "corduroy": ("de pana", "winter", 66000, False, "Pana de canutillo, informal"),
    "tuxedo": ("de smoking con banda de raso", "all", 119000, True, "Pantalón de smoking con banda lateral de raso"),
}
TROUSERS_MODELS = [
    ("dress_wool", "black"), ("dress_wool", "charcoal"), ("dress_wool", "grey"), ("dress_wool", "navy"),
    ("tropical", "black"), ("tropical", "charcoal"), ("tropical", "navy"), ("tropical", "light_grey"),
    ("gabardine", "black"), ("gabardine", "navy"), ("gabardine", "beige"), ("gabardine", "grey"),
    ("chino", "beige"), ("chino", "camel"), ("chino", "navy"), ("chino", "olive"), ("chino", "white"),
    ("chino", "sky"), ("linen", "white"), ("linen", "beige"), ("linen", "ivory"), ("linen", "light_grey"),
    ("flannel", "grey"), ("flannel", "charcoal"), ("corduroy", "brown"), ("corduroy", "olive"),
    ("tuxedo", "black"), ("tuxedo", "midnight"),
]
# Shoes: style key -> (name, season, base price, formal?, description)
SHOE_STYLES = {
    "oxford": ("Zapatos Oxford", "all", 129000, True, "Oxford de cuero con cordones, el zapato más formal"),
    "derby": ("Zapatos Derby", "all", 115000, True, "Derby de cuero con cordones, formal y cómodo"),
    "patent": ("Zapatos de charol", "all", 149000, True, "Charol brillante, para smoking y etiqueta"),
    "monk": ("Zapatos Monk de hebilla", "all", 139000, True, "Monk de cuero con hebilla, elegante"),
    "loafer": ("Mocasines de cuero", "all", 109000, False, "Mocasín sin cordones, para el día o un cóctel"),
    "suede_loafer": ("Mocasines de gamuza", "summer", 99000, False, "Gamuza suave, ideal para casamiento de día"),
    "boat": ("Náuticos", "summer", 89000, False, "Náuticos de cuero, informales y frescos"),
    "chelsea": ("Botas Chelsea", "winter", 135000, False, "Bota Chelsea con elásticos, para el invierno"),
    "sneaker": ("Zapatillas urbanas de cuero", "all", 99000, False, "Zapatillas de cuero lisas, solo para lo informal"),
}
SHOE_MODELS = [
    ("oxford", "black"), ("oxford", "brown"), ("oxford", "burgundy"), ("derby", "black"), ("derby", "brown"),
    ("patent", "black"), ("monk", "black"), ("monk", "brown"), ("loafer", "black"), ("loafer", "brown"),
    ("loafer", "burgundy"), ("suede_loafer", "camel"), ("suede_loafer", "navy"), ("suede_loafer", "beige"),
    ("boat", "brown"), ("boat", "navy"), ("chelsea", "black"), ("chelsea", "brown"), ("chelsea", "camel"),
    ("sneaker", "white"), ("sneaker", "black"),
]
SHOE_PHOTO = {"sneaker": "sneakers", "boat": "boat", "chelsea": "boots"}

# The shirt is feminine in Spanish: "camisa blanca", "camisa estampada".
FEMININE = dict([("negro", "negra"), ("blanco", "blanca"), ("estampado tropical", "estampada tropical"),
                 ("blanco roto", "blanca rota")])

JACKET_SIZES = ["44", "46", "48", "50", "52", "54", "56", "58"]
SHIRT_SIZES = ["XS", "S", "M", "L", "XL", "XXL"]


def photo(garment: str, color: str, n: int, tuxedo: bool = False) -> str:
    group = "tuxedo" if tuxedo else PHOTO_GROUP[garment][color]
    ids = PHOTOS[garment][group]
    pid = ids[n % len(ids)]
    return f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?auto=compress&cs=tinysrgb&w=600"


def stock(rng: random.Random, sizes: list[str]) -> dict:
    """Most sizes in stock, a few sold out (0) and a few never made (absent), like a real store."""
    out = {}
    for size in sizes:
        roll = rng.random()
        if roll < 0.12:
            continue
        out[size] = 0 if roll < 0.24 else rng.randint(1, 6)
    return out or {sizes[len(sizes) // 2]: 1}


def jacket(n: int, fabric_key: str, color_key: str, rng: random.Random, tuxedo: bool = False) -> dict:
    fabric, season, base, formal_fabric, fabric_text = JACKET_FABRICS[fabric_key]
    color, color_name, hex_color, dark = COLORS[color_key]
    night = (dark and formal_fabric) or tuxedo
    kind = "Smoking" if tuxedo else ("Blazer" if fabric_key in ("cotton", "seersucker") else "Saco")
    name = f"{kind} {fabric} {color}"
    if night:
        occasion = ("Apto para casamiento de noche y eventos formales"
                    + ("; es la opción más formal, de etiqueta" if tuxedo else ""))
    elif season == "summer":
        occasion = "Ideal para casamiento de día, evento al aire libre o cóctel; demasiado claro o informal para la noche"
    else:
        occasion = "Para oficina, salidas informales o eventos de día en invierno; no es de etiqueta"
    pairs = ("Combina con pantalón negro de vestir y camisa blanca" if dark
             else "Combina con pantalón claro o jean y camisa celeste o blanca")
    price = int(round((base + rng.randint(-15, 25) * 1000 + (60000 if tuxedo else 0)) / 100) * 100)
    if tuxedo:
        occasions = ["night_wedding", "formal"]
    elif night:
        occasions = ["night_wedding", "formal", "cocktail", "office"]
    elif season == "summer":
        occasions = ["day_wedding", "outdoor", "cocktail"]
    else:
        occasions = ["office", "casual"]
    return {
        "id": f"SAC-{1000 + n}", "type": "jacket", "name": name, "color": hex_color, "color_name": color_name,
        "price": price, "stock": stock(rng, JACKET_SIZES), "fits_night_wedding": bool(night), "season": season,
        "description": f"{name}. {fabric_text}. Color {color}. {occasion}. {pairs}.",
        "image": photo("jacket", color_key, n, tuxedo),
        "occasions": occasions,
    }


def shirt(n: int, fabric_key: str, color_key: str, rng: random.Random) -> dict:
    fabric, season, base, formal_fabric, fabric_text = SHIRT_FABRICS[fabric_key]
    color, color_name, hex_color, _ = COLORS[color_key]
    color = FEMININE.get(color, color)
    plain = color_key in ("white", "sky", "pink", "light_grey", "black")
    night = formal_fabric and plain
    name = f"Camisa {fabric} {color}"
    occasion = ("Camisa clara y lisa, apta para casamiento de noche debajo de un saco oscuro" if night and color_key != "black"
                else "Camisa negra de noche, para un look monocromo con saco negro" if night
                else "Informal: para el día, una salida o un evento al aire libre; no para casamiento de noche")
    price = int(round((base + rng.randint(-6, 10) * 1000) / 100) * 100)
    if night:
        occasions = ["night_wedding", "formal", "cocktail", "office", "day_wedding"]
    elif color_key in ("print", "check", "burgundy", "olive"):
        occasions = ["casual", "outdoor"]
    else:
        occasions = ["day_wedding", "outdoor", "cocktail", "office", "casual"]
    return {
        "id": f"CAM-{3000 + n}", "type": "shirt", "name": name, "color": hex_color, "color_name": color_name,
        "price": price, "stock": stock(rng, SHIRT_SIZES), "fits_night_wedding": bool(night), "season": season,
        "description": f"{name}. {fabric_text}. {occasion}.",
        "image": photo("shirt", color_key, n),
        "occasions": occasions,
    }


EXTRA_GUIDES = [
    {"id": "GUIA-20", "text": "Etiqueta o black tie: smoking negro o azul noche con camisa blanca y moño; es lo más formal para un casamiento de noche."},
    {"id": "GUIA-21", "text": "Saco negro: elegante y versátil de noche; con camisa blanca o celeste, evitar marrón."},
    {"id": "GUIA-22", "text": "Casamiento de día: colores claros como beige, celeste, gris perla o blanco roto, en lino o algodón; sin smoking."},
    {"id": "GUIA-23", "text": "Fiestas de invierno de noche: terciopelo bordó, verde botella o azul noche con camisa clara."},
    {"id": "GUIA-24", "text": "Camisas: blanca y celeste son las más versátiles; rosa suaviza un saco oscuro; estampadas y a cuadros, solo de día."},
    {"id": "GUIA-25", "text": "Pantalón: de noche, de vestir negro o gris carbón con saco oscuro; de día, chino beige o de lino claro."},
    {"id": "GUIA-26", "text": "Zapatos: de noche Oxford o Derby negros, y charol con smoking; de día mocasines o náuticos; zapatillas nunca en un casamiento."},
]


def trousers(n: int, fabric_key: str, color_key: str, rng: random.Random) -> dict:
    fabric, season, base, dress, fabric_text = TROUSERS_FABRICS[fabric_key]
    color, color_name, hex_color, dark = COLORS[color_key]
    night = dress and dark
    name = f"Pantalón {fabric} {color}"
    if fabric_key == "tuxedo":
        occasions, occasion = ["night_wedding", "formal"], "Para smoking: lo más formal de noche"
    elif night:
        occasions, occasion = ["night_wedding", "formal", "cocktail", "office"], "Apto para casamiento de noche"
    elif season == "winter":
        occasions, occasion = ["office", "casual"], "Para oficina o salidas de invierno"
    else:
        occasions, occasion = ["day_wedding", "outdoor", "cocktail", "casual"], "Para casamiento de día o eventos al aire libre"
    group = {"black": "black", "midnight": "black", "charcoal": "grey", "grey": "grey", "light_grey": "grey",
             "navy": "blue", "sky": "blue", "white": "white", "ivory": "white"}.get(color_key, "beige")
    ids = PHOTOS["trousers"][group]
    pid = ids[n % len(ids)]
    price = int(round((base + rng.randint(-8, 15) * 1000) / 100) * 100)
    return {
        "id": f"PAN-{4000 + n}", "type": "trousers", "name": name, "color": hex_color, "color_name": color_name,
        "price": price, "stock": stock(rng, ["38", "40", "42", "44", "46", "48", "50", "52"]),
        "fits_night_wedding": bool(night), "season": season,
        "description": f"{name}. {fabric_text}. Color {color}. {occasion}.",
        "image": f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?auto=compress&cs=tinysrgb&w=600",
        "occasions": occasions,
    }


def shoe(n: int, style_key: str, color_key: str, rng: random.Random) -> dict:
    style, season, base, formal, style_text = SHOE_STYLES[style_key]
    color, color_name, hex_color, _ = COLORS[color_key]
    plural = dict([("negro", "negros"), ("blanco", "blancos"), ("marrón chocolate", "marrones")])
    color = plural.get(color, color)
    night = formal and color_key in ("black", "burgundy") or style_key == "patent"
    name = f"{style} {color}"
    if night:
        occasions, occasion = ["night_wedding", "formal", "cocktail", "office"], "Aptos para casamiento de noche"
    elif style_key in ("oxford", "derby", "monk"):
        occasions, occasion = ["day_wedding", "office", "cocktail"], "Formales de día; de noche mejor en negro"
    elif style_key in ("loafer", "suede_loafer", "boat"):
        occasions, occasion = ["day_wedding", "outdoor", "cocktail", "casual"], "Para el día, un cóctel o el aire libre"
    else:
        occasions, occasion = ["casual", "office"], "Informales; no para casamientos"
    group = SHOE_PHOTO.get(style_key, "black" if color_key == "black" else "brown")
    ids = PHOTOS["shoes"][group]
    pid = ids[n % len(ids)]
    price = int(round((base + rng.randint(-10, 20) * 1000) / 100) * 100)
    return {
        "id": f"ZAP-{5000 + n}", "type": "shoes", "name": name, "color": hex_color, "color_name": color_name,
        "price": price, "stock": stock(rng, ["38", "39", "40", "41", "42", "43", "44", "45", "46"]),
        "fits_night_wedding": bool(night), "season": season,
        "description": f"{name}. {style_text}. {occasion}.",
        "image": f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?auto=compress&cs=tinysrgb&w=600",
        "occasions": occasions,
    }


def _variants(models, make, rng, count, suffixes):
    """``count`` products: every model once, then the models again with a suffix (a cut or a last)."""
    items = []
    for i in range(count):
        key, color = models[i % len(models)]
        item = make(i + 1, key, color, rng)
        if i >= len(models):
            suffix = suffixes[(i // len(models) - 1) % len(suffixes)]
            item["name"] += f" {suffix}"
            item["description"] = item["description"].replace(".", f", {suffix}.", 1)
        items.append(item)
    return items


def build(out: Path = OUT) -> dict:
    rng = random.Random(SEED)
    jackets, n = [], 1
    for fabric_key, color_key in JACKET_MODELS:
        jackets.append(jacket(n, fabric_key, color_key, rng))
        n += 1
    # Tuxedos and more black jackets, then repeat the dark formal models in other cuts until 100 jackets.
    for fabric_key, color_key in [("tropical", "black"), ("wool", "black"), ("tropical", "midnight"),
                                  ("wool", "midnight"), ("velvet", "black"), ("velvet", "burgundy")]:
        jackets.append(jacket(n, fabric_key, color_key, rng, tuxedo=True))
        n += 1
    # 50 of each garment: the 44 jacket models minus a few repeats, plus the 6 tuxedos.
    # Drop seven winter repeats so the light day jackets stay: 44 models + 6 tuxedos.
    dropped = {("flannel", "navy"), ("wool", "midnight"), ("flannel", "charcoal"), ("wool", "grey"),
               ("tweed", "olive"), ("flannel", "brown"), ("cotton", "olive")}
    keep = [j for j, model in zip(jackets, JACKET_MODELS) if model not in dropped]
    jackets = keep + jackets[len(JACKET_MODELS):]
    shirts = _variants(SHIRT_MODELS, shirt, rng, 50, ["slim"])
    pants = _variants(TROUSERS_MODELS, trousers, rng, 50, ["slim", "recto"])
    shoes = _variants(SHOE_MODELS, shoe, rng, 50, ["horma ancha", "suela de goma"])

    out.mkdir(parents=True, exist_ok=True)
    catalog = {"jackets": jackets, "shirts": shirts, "trousers": pants, "shoes": shoes}
    guides = json.loads((ROOT / "data" / "guides.json").read_text(encoding="utf-8"))
    guides["guides"] = guides["guides"] + EXTRA_GUIDES
    everything = jackets + shirts + pants + shoes
    popularity = {"period": "units sold in the last 90 days (simulated)",
                  "units_sold": {p["id"]: rng.randint(0, 40) for p in everything}}
    for name, content in (("catalog.json", catalog), ("guides.json", guides), ("popularity.json", popularity)):
        (out / name).write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.copy(ROOT / "data" / "profiles.json", out / "profiles.json")
    return catalog


if __name__ == "__main__":
    built = build()
    print(f"{OUT}: " + ", ".join(f"{len(items)} {group}" for group, items in built.items()))
