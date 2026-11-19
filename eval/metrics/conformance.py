"""Conformance checks: does a trace honor the contract and the seed?

These need no ground truth. They verify the invariants of docs/CONTRACT.md on
any trace: one turn per message, closed vocabularies, canonical stages, and
that every recommended product is real and was verified through the stock
tool (AGENTS.md hard rule 4).
"""
from __future__ import annotations

from eval.contract import (
    DECISIONES,
    ETAPAS_CANONICAS,
    PRENDAS,
    RESTRICCIONES,
    SLOTS,
    TOOL_STOCK,
    CaseTrace,
    Turn,
)
from eval.metrics.checks import desde_fallas
from eval.seed import Seed

# Self-reported durations may differ from the harness clock by this much.
TOLERANCIA_MS = 1.0
TOLERANCIA_RELATIVA = 0.05


def _excede(valor: float, tope: float) -> bool:
    return valor > tope * (1 + TOLERANCIA_RELATIVA) + TOLERANCIA_MS


def _turnos(mensajes: list[str], trace: CaseTrace) -> list[str]:
    fallas = []
    if len(trace.turnos) != len(mensajes):
        fallas.append(f"{len(trace.turnos)} turnos para {len(mensajes)} mensajes")
    for i, (turno, mensaje) in enumerate(zip(trace.turnos, mensajes), start=1):
        if turno.turn_id != i:
            fallas.append(f"turno {i}: turn_id={turno.turn_id}")
        if turno.user_input != mensaje:
            fallas.append(f"turno {i}: user_input no es el mensaje del usuario")
    return fallas


def _decision(t: Turn) -> list[str]:
    fallas = []
    if t.decision not in DECISIONES:
        fallas.append(f"decision {t.decision!r} fuera de {DECISIONES}")
    if not t.response.strip():
        fallas.append("response vacía")
    return fallas


def _etapas(t: Turn) -> list[str]:
    fallas = []
    nombres = [e.nombre for e in t.etapas]
    desconocidas = [n for n in nombres if n not in ETAPAS_CANONICAS]
    if desconocidas:
        fallas.append(f"etapas no canónicas {desconocidas}")
    if len(set(nombres)) != len(nombres):
        fallas.append("etapas repetidas")
    conocidas = [n for n in nombres if n in ETAPAS_CANONICAS]
    if conocidas != sorted(conocidas, key=ETAPAS_CANONICAS.index):
        fallas.append(f"etapas fuera del orden canónico {conocidas}")

    requeridas = {"entender_pedido", "generar_respuesta"}
    if t.decision == "recomendar":
        requeridas = set(ETAPAS_CANONICAS)
    elif t.decision == "preguntar":
        requeridas |= {"stock"}
    faltan = [n for n in ETAPAS_CANONICAS if n in requeridas and n not in nombres]
    if faltan:
        fallas.append(f"faltan etapas {faltan}")
    if any(e.duracion_ms < 0 or e.inicio_ms < 0 for e in t.etapas):
        fallas.append("duración o inicio negativos")
    return fallas


def _forma(t: Turn) -> list[str]:
    """The decision fixes the shape of recommendation and faltantes."""
    fallas = []
    rec = t.recommendation
    if t.decision == "recomendar":
        if rec is None or not rec.viable or not rec.productos or rec.motivo is not None:
            fallas.append("recomendar exige recommendation viable, con productos y sin motivo")
    elif t.decision == "preguntar":
        if rec is None or rec.viable or rec.productos:
            fallas.append("preguntar exige recommendation no viable y sin productos")
        elif rec.motivo not in RESTRICCIONES:
            fallas.append(f"motivo {rec.motivo!r} fuera de {RESTRICCIONES}")
    elif rec is not None:
        fallas.append(f"{t.decision or 'sin decisión'} exige recommendation nula")

    if t.decision == "aclarar":
        if not t.faltantes:
            fallas.append("aclarar exige faltantes")
    elif t.faltantes:
        fallas.append("faltantes solo se informa al aclarar")
    ajenos = [s for s in t.faltantes if s not in SLOTS]
    if ajenos:
        fallas.append(f"faltantes {ajenos} fuera de {SLOTS}")
    return fallas


def _contexto(t: Turn) -> list[str]:
    if t.contexto is None:
        return ["no expone el contexto extraído"]
    fallas = []
    ajenas = [p for p in t.contexto.prendas_propias if p not in PRENDAS]
    if ajenas:
        fallas.append(f"prendas_propias {ajenas} fuera de {PRENDAS}")
    ajenos = [k for k in t.contexto.talle if k not in PRENDAS]
    if ajenos:
        fallas.append(f"talle de {ajenos} fuera de {PRENDAS}")
    return fallas


def _productos(t: Turn, seed: Seed) -> list[str]:
    """Every recommended product is real: id, price and stock match the seed."""
    rec = t.recommendation
    if rec is None:
        return []
    fallas = []
    for p in rec.productos:
        real = seed.productos.get(p.id)
        if real is None:
            fallas.append(f"{p.id} no existe en el catálogo")
            continue
        if p.precio != real["precio"]:
            fallas.append(f"{p.id} precio {p.precio} vs {real['precio']} real")
        stock_real = seed.stock(p.id, p.talle)
        if p.stock != stock_real:
            fallas.append(f"{p.id} talle {p.talle} stock {p.stock} vs {stock_real} real")
        if stock_real <= 0:
            fallas.append(f"{p.id} sin stock en talle {p.talle}")
    if rec.total != sum(p.precio for p in rec.productos):
        fallas.append(f"total {rec.total} distinto de la suma de precios")
    ajenas = [p for p in rec.propias if p not in PRENDAS]
    if ajenas:
        fallas.append(f"propias {ajenas} fuera de {PRENDAS}")
    return fallas


def _stock(t: Turn, seed: Seed) -> list[str]:
    """Stock calls are well-formed and truthful, and cover each recommended product."""
    fallas = []
    consultados: dict[tuple[str, str], dict] = {}
    for tc in t.tool_calls:
        if tc.nombre != TOOL_STOCK:
            continue
        if not {"sku", "talle"} <= set(tc.argumentos) or not {"stock", "precio"} <= set(tc.resultado):
            fallas.append(f"{TOOL_STOCK} con firma distinta de (sku, talle) -> (stock, precio)")
            continue
        sku, talle = tc.argumentos["sku"], str(tc.argumentos["talle"])
        consultados[(sku, talle)] = tc.resultado
        real = seed.productos.get(sku)
        if real is not None and (
            tc.resultado["stock"] != seed.stock(sku, talle) or tc.resultado["precio"] != real["precio"]
        ):
            fallas.append(f"resultado de {TOOL_STOCK}({sku}, {talle}) no coincide con la base")

    rec = t.recommendation
    for p in rec.productos if rec else []:
        resultado = consultados.get((p.id, str(p.talle)))
        if resultado is None:
            fallas.append(f"{p.id} talle {p.talle} recomendado sin {TOOL_STOCK}")
        elif resultado["stock"] != p.stock or resultado["precio"] != p.precio:
            fallas.append(f"{p.id} difiere de lo que devolvió {TOOL_STOCK}")
    return fallas


def _fuentes(t: Turn, seed: Seed) -> list[str]:
    fallas = []
    recuperados = set()
    for c in t.retrieved_contexts:
        recuperados.add(c.id)
        tipo = seed.tipo_fuente(c.id)
        if tipo is None:
            fallas.append(f"{c.id} no está en el corpus")
        elif c.tipo != tipo:
            fallas.append(f"{c.id} tipo {c.tipo!r}, es {tipo!r}")
    no_recuperadas = [c for c in t.citas if c not in recuperados]
    if no_recuperadas:
        fallas.append(f"cita {no_recuperadas} sin haberlas recuperado")
    return fallas


def _rankings(t: Turn, seed: Seed) -> list[str]:
    fallas = []
    if t.rankings is not None:
        ordenes = {n: getattr(t.rankings, n) for n in ("semantica", "contexto", "hibrido")}
        if any(len(set(o)) != len(o) for o in ordenes.values()):
            fallas.append("ids repetidos en un ranking")
        if len({frozenset(o) for o in ordenes.values()}) != 1:
            fallas.append("los tres rankings no ordenan el mismo conjunto")
        ajenos = sorted({i for o in ordenes.values() for i in o if i not in seed.productos})
        if ajenos:
            fallas.append(f"{ajenos} no existen en el catálogo")
        if t.candidatos:
            sin_detalle = sorted(set(ordenes["hibrido"]) - {c.id for c in t.candidatos})
            if sin_detalle:
                fallas.append(f"{sin_detalle} rankeados sin candidato")
    for c in t.candidatos:
        if any(m not in RESTRICCIONES for m in c.motivos):
            fallas.append(f"{c.id} motivos {c.motivos} fuera de {RESTRICCIONES}")
        if c.viable == bool(c.motivos):
            fallas.append(f"{c.id} viable={c.viable} con motivos {c.motivos}")
    return fallas


def _duraciones(t: Turn) -> list[str]:
    fallas = []
    suma = sum(e.duracion_ms for e in t.etapas)
    if _excede(suma, t.duracion_total_ms):
        fallas.append(f"las etapas suman {suma:.1f} ms y el turno declara {t.duracion_total_ms:.1f} ms")
    if t.duracion_medida_ms is not None and _excede(t.duracion_total_ms, t.duracion_medida_ms):
        fallas.append(
            f"declara {t.duracion_total_ms:.1f} ms y el harness midió {t.duracion_medida_ms:.1f} ms"
        )
    return fallas


def check_conformidad(mensajes: list[str], trace: CaseTrace, seed: Seed) -> dict[str, dict]:
    """Contract invariants over a whole trace. All hard; name -> check."""
    por_turno = {
        "decision": _decision,
        "etapas": _etapas,
        "forma": _forma,
        "contexto": _contexto,
        "productos_reales": lambda t: _productos(t, seed),
        "stock_consultado": lambda t: _stock(t, seed),
        "fuentes": lambda t: _fuentes(t, seed),
        "rankings": lambda t: _rankings(t, seed),
        "duraciones": _duraciones,
    }
    checks = {"turnos": desde_fallas(_turnos(mensajes, trace))}
    for nombre, regla in por_turno.items():
        fallas = [f"turno {t.turn_id}: {f}" for t in trace.turnos for f in regla(t)]
        checks[nombre] = desde_fallas(fallas)
    return checks
