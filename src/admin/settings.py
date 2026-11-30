"""Settings editable from the admin page, with the code's values as defaults.

``storage/admin_settings.json`` holds only what was changed; everything else
falls back to the defaults below, which are read from the modules that use
them (so the code stays the single place where a default is written). The API
key never lives here: it stays in ``.env``.

Sections:

* ``llm``: agent model, temperature, output cap and mode (auto/on/off).
* ``assistant``: name, description and welcome message shown on the chat page.
* ``prompts``: the answer prompt (RAG) and the extraction prompt (understanding).
* ``replies``: fixed replies and questions the assistant writes.
* ``retrieval``: evidence and facet thresholds, sheets per garment, guides per query.
* ``ranking``: hybrid weights and the order in which constraints are negotiable.
* ``rules``: color, size, season and event vocabularies of the rule reader.

``apply(settings)`` pushes the effective values into the modules that read them;
calling it with the defaults restores the code's behavior.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import math
import os
import threading
from pathlib import Path
from typing import Any, Optional

from eval.contract import SEASONS
from src.agent import ranking, replies, rules, understanding
from src.rag import prompt, retriever
from src.rag import config as rag_config

SECTIONS = ("llm", "assistant", "prompts", "replies", "retrieval", "ranking", "recommendations", "rules")


def defaults() -> dict:
    """The code's values, captured once at import time (before any override is applied)."""
    return copy.deepcopy(_DEFAULTS)


def _capture() -> dict:
    """The code's values. The LLM mode is the constant ``auto``: ``AGENT_LLM`` is not a default.

    ``OutfitAssistant.load()`` applies ``AGENT_LLM`` as an override of the admin mode, so the page
    shows ``auto`` and "Restaurar" restores ``auto`` while the variable still governs the run.
    """
    env = rag_config.load_llm_settings()
    return {
        "llm": {
            "mode": "auto",
            "model": env.model,
            "temperature": env.temperature,
            "max_tokens": env.max_tokens,
        },
        "assistant": {
            "name": "Asistente de vestuario",
            "description": "Te ayuda a armar un conjunto para una fiesta combinando lo que ya tenés con el catálogo "
                           "de la tienda. Cada producto que recomienda muestra su ID, talle, stock y precio "
                           "verificados en la base.",
            "welcome": "Contame para qué evento es, tu talle, tu presupuesto y qué prendas ya tenés.",
        },
        "prompts": {
            "answer_system": prompt.SYSTEM_PROMPT,
            "extraction": understanding.EXTRACTION_PROMPT,
        },
        "replies": {
            "no_evidence": replies.NO_EVIDENCE_TEMPLATE,
            "wedding_time": replies.WEDDING_TIME_QUESTION,
            "questions": dict(replies.QUESTION_BY_SLOT),
            "change_questions": dict(replies.CHANGE_QUESTION),
        },
        "retrieval": {
            "evidence_threshold": retriever.EVIDENCE_THRESHOLD,
            "facet_threshold": retriever.FACET_THRESHOLD,
            "sheets_per_garment": retriever.SHEETS_PER_GARMENT,
            "guides_per_query": retriever.GUIDES_PER_QUERY,
        },
        "ranking": {
            "weights_with_history": dict(ranking.WEIGHTS_WITH_HISTORY),
            "weights_new_user": dict(ranking.WEIGHTS_NEW_USER),
            "negotiability": list(ranking.NEGOTIABILITY),
        },
        "recommendations": {"count": ranking.OPTIONS_COUNT},
        "rules": {
            "color_words": dict(rules.COLOR_WORDS),
            "size_words": dict(rules.SIZE_WORDS),
            "season_months": dict(rules.SEASON_MONTHS),
            "other_event_words": list(rules.OTHER_EVENT_WORDS),
        },
    }


_DEFAULTS = _capture()


def merge(base: dict, override: dict) -> dict:
    """``base`` with ``override`` on top; nested dicts merge, everything else replaces."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key not in _REPLACED_WHOLE:
            out[key] = merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


_REPLACED_WHOLE = {"color_words", "size_words", "season_months"}
"""Vocabularies are replaced as a whole: deleting a word in the admin must delete it.

Reply questions are not: they merge key by key, so a slot the file lacks takes the code's question.
"""


class SettingsError(ValueError):
    """A value the assistant cannot use (a negative threshold, an unknown mode...)."""


def _number(value: object, key: str, kind: type = float) -> float | int:
    """``value`` as a ``kind`` (float or int), or a ``SettingsError`` naming ``key`` when it is not a finite number (a bool is not one)."""
    try:
        if isinstance(value, bool):
            raise TypeError
        number = kind(value)
        if not math.isfinite(number):
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise SettingsError(f"{key} must be a number") from None
    return number


def _text(value: object, key: str, empty_ok: bool = False) -> str:
    """``value`` when it is text (and not blank unless ``empty_ok``), or a ``SettingsError`` naming ``key``."""
    if not isinstance(value, str):
        raise SettingsError(f"{key} must be text")
    if not empty_ok and not value.strip():
        raise SettingsError(f"{key} cannot be empty")
    return value


def _questions(value: object, key: str) -> None:
    """Raise a ``SettingsError`` naming ``key`` unless ``value`` maps each name to non-empty text."""
    if not isinstance(value, dict):
        raise SettingsError(f"{key} must map each name to a question")
    for name, question in value.items():
        _text(question, f"{key}.{name}")


def _word_map(value: object, key: str) -> dict[str, str]:
    """``value`` when it maps each non-empty word to non-empty text, or a ``SettingsError`` naming ``key`` and the word."""
    if not isinstance(value, dict):
        raise SettingsError(f"{key} must map each word to its meaning")
    for word, meaning in value.items():
        _text(word, f"{key} word")
        _text(meaning, f"{key}.{word}")
    return value


def validate(settings: dict) -> None:
    """Raise ``SettingsError`` naming the key when a value in ``settings`` cannot run; the page answers it with a 400."""
    llm = settings["llm"]
    if llm["mode"] not in ("auto", "on", "off"):
        raise SettingsError("llm.mode must be auto, on or off")
    _text(llm["model"], "llm.model")
    if not 0 <= _number(llm["temperature"], "llm.temperature") <= 2:
        raise SettingsError("llm.temperature must be between 0 and 2")
    if _number(llm["max_tokens"], "llm.max_tokens", int) < 64:
        raise SettingsError("llm.max_tokens must be at least 64")
    for key in ("name", "description", "welcome"):
        _text(settings["assistant"][key], f"assistant.{key}", empty_ok=True)
    r = settings["retrieval"]
    for key in ("evidence_threshold", "facet_threshold"):
        if not -1 <= _number(r[key], f"retrieval.{key}") <= 1:
            raise SettingsError(f"retrieval.{key} must be a cosine similarity between -1 and 1")
    for key in ("sheets_per_garment", "guides_per_query"):
        if _number(r[key], f"retrieval.{key}", int) < 1:
            raise SettingsError(f"retrieval.{key} must be at least 1")
    rk = settings["ranking"]
    for key in ("weights_with_history", "weights_new_user"):
        weights = rk[key]
        if not isinstance(weights, dict) or set(weights) != {"context", "profile", "popularity"}:
            raise SettingsError(f"ranking.{key} needs non-negative context, profile and popularity")
        if any(_number(v, f"ranking.{key}.{name}") < 0 for name, v in weights.items()):
            raise SettingsError(f"ranking.{key} needs non-negative context, profile and popularity")
    order = rk["negotiability"]
    expected = sorted(ranking.NEGOTIABILITY_DEFAULT)
    if not isinstance(order, list) or not all(isinstance(name, str) for name in order) or sorted(order) != expected:
        raise SettingsError(f"ranking.negotiability must order exactly {expected}")
    for key in ("answer_system", "extraction"):
        _text(settings["prompts"][key], f"prompts.{key}")
    try:
        settings["prompts"]["extraction"].format(colors="x", context="x", last_reply="x")
    except (KeyError, IndexError, ValueError, AttributeError, TypeError) as e:
        raise SettingsError("prompts.extraction may only use {colors}, {context} and {last_reply}; "
                            f"write other braces doubled ({e})") from None
    if not 1 <= _number(settings["recommendations"]["count"], "recommendations.count", int) <= 6:
        raise SettingsError("recommendations.count must be between 1 and 6")
    if "{event}" not in _text(settings["replies"]["no_evidence"], "replies.no_evidence"):
        raise SettingsError("replies.no_evidence must keep the {event} placeholder")
    _text(settings["replies"]["wedding_time"], "replies.wedding_time")
    for key in ("questions", "change_questions"):
        _questions(settings["replies"][key], f"replies.{key}")
    vocabulary = settings["rules"]
    _word_map(vocabulary["color_words"], "rules.color_words")
    for word, size in _word_map(vocabulary["size_words"], "rules.size_words").items():
        if size.upper() not in rules.SHIRT_SIZES:
            raise SettingsError(f"rules.size_words.{word} must be one of {', '.join(rules.SHIRT_SIZES)}")
    for month, season in _word_map(vocabulary["season_months"], "rules.season_months").items():
        if season not in SEASONS:
            raise SettingsError(f"rules.season_months.{month} must be one of {', '.join(SEASONS)}")
    words = vocabulary["other_event_words"]
    if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
        raise SettingsError("rules.other_event_words must be a list of words")


def apply(settings: dict) -> None:
    """Push the effective settings into the modules that read them."""
    prompt.SYSTEM_PROMPT = settings["prompts"]["answer_system"]
    understanding.EXTRACTION_PROMPT = settings["prompts"]["extraction"]
    rep = settings["replies"]
    replies.NO_EVIDENCE_TEMPLATE = rep["no_evidence"]
    replies.WEDDING_TIME_QUESTION = rep["wedding_time"]
    replies.QUESTION_BY_SLOT = dict(rep["questions"])
    replies.CHANGE_QUESTION = dict(rep["change_questions"])
    rk = settings["ranking"]
    ranking.WEIGHTS_WITH_HISTORY = {k: float(v) for k, v in rk["weights_with_history"].items()}
    ranking.WEIGHTS_NEW_USER = {k: float(v) for k, v in rk["weights_new_user"].items()}
    ranking.NEGOTIABILITY = tuple(rk["negotiability"])
    ranking.OPTIONS_COUNT = int(settings["recommendations"]["count"])
    rules.configure(settings["rules"])


def altered_sections(settings: dict, mode_from_page: bool = True) -> list[str]:
    """The sections of ``settings`` whose value differs from the code's, in ``SECTIONS`` order.

    Unlike ``SettingsStore.changed_sections`` (what the file holds), a section saved
    untouched from the page does not count: it runs the code's values. With
    ``mode_from_page=False`` (``AGENT_LLM`` or the caller chose the LLM mode) the saved
    mode never runs, so it does not count either.
    """
    base = defaults()
    if not mode_from_page:
        settings = merge(settings, {"llm": {"mode": base["llm"]["mode"]}})
    return [section for section in SECTIONS if settings[section] != base[section]]


def prompt_hash(settings: dict) -> str:
    """A short fingerprint of the two prompts in ``settings``: the same prompts give the same hash on every start."""
    prompts = settings["prompts"]
    text = prompts["answer_system"] + "\0" + prompts["extraction"]
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def prompt_version(settings: dict) -> str:
    """``PROMPT_VERSION`` while the prompts are the ones written in the code; with ``+custom`` once the page replaced one."""
    if settings["prompts"] == defaults()["prompts"]:
        return prompt.PROMPT_VERSION
    return f"{prompt.PROMPT_VERSION}+custom"


class SettingsStore:
    """Overrides on disk; ``effective()`` is defaults + overrides."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def overrides(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def effective(self) -> dict:
        return merge(defaults(), self.overrides())

    def update(self, section: str, values: dict) -> dict:
        """Replace one section's overrides with the part of ``values`` that differs from the code's.

        The merged result is validated first. A value equal to the code's default is not stored, so
        it keeps following the code (and ``.env``); the section key stays even when nothing differs,
        so ``changed_sections`` still lists a section saved from the page. A nested value is kept
        whole when any part of it differs.
        """
        if section not in SECTIONS:
            raise SettingsError(f"unknown section {section!r}; one of {SECTIONS}")
        with self._lock:
            overrides = self.overrides()
            overrides[section] = values
            candidate = merge(defaults(), overrides)
            validate(candidate)
            missing = object()
            section_defaults = defaults()[section]
            overrides[section] = {
                key: value for key, value in values.items()
                if candidate[section][key] != section_defaults.get(key, missing)}
            self._write(overrides)
            return candidate

    def reset(self, section: Optional[str] = None) -> dict:
        """Back to the code's values: one section, or everything."""
        with self._lock:
            overrides = self.overrides() if section else {}
            overrides.pop(section, None)
            self._write(overrides)
            return merge(defaults(), overrides)

    def restore(self, overrides: dict) -> None:
        """Put back a full set of overrides, as ``overrides()`` read it; none leaves no file."""
        with self._lock:
            if overrides:
                self._write(overrides)
            else:
                self.path.unlink(missing_ok=True)

    def changed_sections(self) -> list[str]:
        return [s for s in SECTIONS if s in self.overrides()]

    def _write(self, overrides: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_suffix(".partial")
        partial.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(partial, self.path)


def llm_settings(effective: dict) -> Any:
    """The LLMSettings of the agent: the environment's, with the page's model, temperature and cap on top.

    The timeout is not a setting of the page: it comes only from ``GROQ_TIMEOUT``.
    """
    llm = effective["llm"]
    return dataclasses.replace(rag_config.load_llm_settings(), model=llm["model"],
                               temperature=float(llm["temperature"]), max_tokens=int(llm["max_tokens"]))
