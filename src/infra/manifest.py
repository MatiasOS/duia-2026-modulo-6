"""The storage manifest: which data each part of the storage was built from.

The storage is derived from ``data/`` (the stock base from ``catalog.json``; the RAG index
from ``catalog.json``, ``guides.json`` and the embedding model), but the files alone do
not say from which data. A build into the wrong ``STORAGE_DIR``, a part rebuilt from
another dataset, or a ``data/*.json`` edited without rebuilding left a storage that
started without error and answered from another catalog (issue #31).

Each build records its part in ``manifest.json`` once that part is built: the data folder,
a hash of every file the part is built from, and, for the index, the embedding model. The
data is hashed before the build reads it, so an edit made meanwhile shows as a difference
instead of passing for built.
``differences`` compares the record with the current ``DATA_DIR`` and says what changed.
The content decides a match, not the folder: the folder is only reported, and the JSON is
hashed in canonical form, so indentation and line endings are not a change. A storage
without a manifest, or with one that cannot be read, counts as a difference.

The manifest reads only ``settings.data_dir``; never the evaluation's ground truth.
"""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from src.infra.config import ROOT, Settings

MANIFEST_NAME = "manifest.json"

PARTS = {"stock": ("stock base", ("catalog.json",)), "index": ("RAG index", ("catalog.json", "guides.json"))}
"""Each part of the storage: its label in messages and the data files it is built from."""


class StorageMismatchError(RuntimeError):
    """The storage was built from other data than ``DATA_DIR``, or its parts from different data: rebuild it."""


def _shown(path: Path) -> str:
    """``path`` as messages show it: relative to the repository when inside it, absolute otherwise."""
    try:
        return Path(path).relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _fingerprint(path: Path) -> str:
    """The sha256 of the JSON document at ``path`` in canonical form."""
    with open(path, encoding="utf-8") as f:
        canonical = json.dumps(json.load(f), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _unreadable(settings: Settings) -> list[str]:
    """The data files the storage is built from that cannot be read as JSON, each with why and how to find out more."""
    problems = []
    for name in dict.fromkeys(name for _, names in PARTS.values() for name in names):
        try:
            _fingerprint(settings.data_dir / name)
        except (OSError, ValueError) as error:
            problems.append(f"{_shown(settings.data_dir / name)} cannot be read ({error}): "
                            "check the data with python -m src.infra.validate")
    return problems


def _current(settings: Settings, part: str) -> dict:
    """What ``part`` would record if it were built now from ``settings``."""
    record = {"data_dir": _shown(settings.data_dir)}
    for name in PARTS[part][1]:
        record[name] = _fingerprint(settings.data_dir / name)
    if part == "index":
        record["embedding_model"] = settings.embedding_model
    return record


def _read(settings: Settings) -> Optional[dict]:
    """The manifest as a dict; None when it cannot be read or is not a JSON object."""
    try:
        document = json.loads((settings.storage_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _write(settings: Settings, part: str, entry: dict) -> None:
    """Write ``entry`` as ``part``'s record, keeping the other part; a manifest that cannot be read is replaced."""
    path = settings.storage_dir / MANIFEST_NAME
    document = (_read(settings) if path.is_file() else None) or {}
    document[part] = entry
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(partial, path)


@contextmanager
def recording(settings: Settings, part: str) -> Iterator[None]:
    """Record ``part`` (``"stock"`` or ``"index"``) as built from ``settings`` once the block that builds it finishes.

    The data is hashed when the block starts, before the build reads it: an edit made while the
    part is being built leaves a record that differs from the data, so the next check asks for a
    rebuild. A block that raises records nothing, and the previous record stays.
    """
    entry = _current(settings, part)
    yield
    _write(settings, part, entry)


def differences(settings: Settings) -> list[str]:
    """Why the storage does not match ``settings``: one reason per part (the stock base, then the index); empty if it does.

    A data file that cannot be read is named first, on its own: nothing can be compared with it,
    and the build would refuse it too.
    """
    problems = _unreadable(settings)
    if problems:
        return problems
    storage = _shown(settings.storage_dir)
    if not (settings.storage_dir / MANIFEST_NAME).is_file():
        return [f"{storage} has no {MANIFEST_NAME}: it was built before the manifest existed, or by hand"]
    document = _read(settings)
    if document is None:
        return [f"{storage}/{MANIFEST_NAME} cannot be read"]
    reasons = []
    for part, (label, _) in PARTS.items():
        recorded = document.get(part)
        if not isinstance(recorded, dict):
            reasons.append(f"the {label} is not recorded in {MANIFEST_NAME}")
            continue
        current = _current(settings, part)
        changed = [key.replace("_", " ") for key, value in current.items()
                   if key != "data_dir" and recorded.get(key) != value]
        if changed:
            reasons.append(f"the {label} was built from '{recorded.get('data_dir')}' and DATA_DIR is "
                           f"'{current['data_dir']}': {', '.join(changed)} changed")
    return reasons


def rebuild_hint(settings: Settings) -> str:
    """The command that rebuilds this storage from this ``DATA_DIR``."""
    return (f"Rebuild it with: STORAGE_DIR={_shown(settings.storage_dir)} DATA_DIR={_shown(settings.data_dir)} "
            "python -m src.infra.build")


def check(settings: Settings) -> None:
    """Raise ``StorageMismatchError`` naming every difference and the rebuild command; return if the storage matches."""
    reasons = differences(settings)
    if reasons:
        raise StorageMismatchError(
            f"storage {_shown(settings.storage_dir)} does not match DATA_DIR '{_shown(settings.data_dir)}': "
            f"{'; '.join(reasons)}. {rebuild_hint(settings)}"
        )
