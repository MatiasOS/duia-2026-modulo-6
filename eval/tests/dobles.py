"""Test doubles and shared fixtures for the evaluation's own tests."""
from __future__ import annotations

import functools
from typing import Optional

from eval import harness
from eval.contract import CaseTrace, Turn
from eval.mock_assistant import MockAssistant
from eval.run_benchmark import cargar_casos
from eval.seed import cargar


@functools.lru_cache(maxsize=None)
def seed():
    return cargar()


@functools.lru_cache(maxsize=None)
def casos() -> dict[str, dict]:
    return {c["id"]: c for c in cargar_casos()}


def trace_del_mock(caso_id: str) -> CaseTrace:
    """A fresh, conformant trace of the mock for a case (safe to mutate)."""
    return harness.run_case(MockAssistant(seed()), casos()[caso_id])


class Espia:
    """Wraps the mock and records everything the harness hands to the assistant."""

    def __init__(self) -> None:
        self._mock = MockAssistant(seed())
        self.usuarios: list[Optional[str]] = []
        self.mensajes: list[str] = []

    def nuevo_estado(self, usuario_id: Optional[str] = None) -> dict:
        self.usuarios.append(usuario_id)
        return self._mock.nuevo_estado(usuario_id)

    def run_turn(self, estado: dict, mensaje) -> tuple[dict, Turn]:
        self.mensajes.append(mensaje)
        return self._mock.run_turn(estado, mensaje)


class Explota:
    """An assistant that crashes on the first turn."""

    def nuevo_estado(self, usuario_id: Optional[str] = None) -> dict:
        return {}

    def run_turn(self, estado: dict, mensaje: str) -> tuple[dict, Turn]:
        raise RuntimeError("sin conexión con el LLM")


espia = Espia()
explota = Explota()
