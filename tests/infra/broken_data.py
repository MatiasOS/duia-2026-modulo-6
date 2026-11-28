"""Malformed copies of the seed that the validator must refuse without raising."""
import json
from pathlib import Path
from typing import Callable

BROKEN_DATA: dict[str, tuple[str, Callable]] = {
    "description null": ("catalog.json", lambda c: c["jackets"][0].update(description=None)),
    "guide text null": ("guides.json", lambda g: g["guides"][0].update(text=None)),
    "name null": ("catalog.json", lambda c: c["jackets"][0].update(name=None)),
    "no guides": ("guides.json", lambda _: {"guides": []}),
    "no guides key": ("guides.json", lambda g: {"items": g["guides"]}),
    "catalog is a list": ("catalog.json", lambda _: []),
    "entry is a string": ("catalog.json", lambda c: c["jackets"].append("SAC-0999")),
    "price_range of one number": ("profiles.json", lambda p: p["users"][0].update(price_range=[100000])),
}
"""Case label -> (file in the data folder, change). A change edits the loaded JSON in place or returns a new root."""


def break_data(data_dir: Path, case: str) -> None:
    """Apply one of ``BROKEN_DATA`` to the files in ``data_dir``."""
    name, change = BROKEN_DATA[case]
    path = data_dir / name
    data = json.loads(path.read_text(encoding="utf-8"))
    replaced = change(data)
    path.write_text(json.dumps(data if replaced is None else replaced, ensure_ascii=False), encoding="utf-8")
