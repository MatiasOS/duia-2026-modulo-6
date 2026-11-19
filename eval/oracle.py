"""Viability oracle: what can be bought under a reference context, per the seed.

Evaluator-side and agent-independent (ADR-0003, ADR-0005). Given a context
(the hand-written ``caso["contexto"]``) and ``data/``, it answers which
restrictions a product violates, which combinations are viable and which
restrictions block the request. The test suite cross-checks the fixtures'
hand-written expectations against it, so neither is trusted alone.

Scope of the PoC: the user searches a ``saco`` and may add complements. The
requested color applies to the searched garment only. A combination has one
product per garment type the user gave a size for.
"""
from __future__ import annotations

import itertools

from eval.contract import RESTRICCIONES
from eval.seed import Seed

PRENDA_BUSCADA = "saco"

# Events the catalog can vouch for, and the product flag that does it.
FLAG_POR_EVENTO = {"casamiento_noche": "apto_casamiento_noche"}

SIN_IGNORAR: frozenset[str] = frozenset()


def tipos_pedidos(ctx: dict) -> list[str]:
    """Garment types the user gave a size for, in the order given."""
    return [tipo for tipo, talle in (ctx.get("talle") or {}).items() if talle is not None]


def motivos(producto: dict, ctx: dict, ignorar: frozenset[str] = SIN_IGNORAR) -> list[str]:
    """Restrictions (RESTRICCIONES order) the product violates under ``ctx``."""
    violadas = set()

    talle = (ctx.get("talle") or {}).get(producto["tipo"])
    if talle is None or producto["stock"].get(str(talle), 0) <= 0:
        violadas.add("talle")

    presupuesto = ctx.get("presupuesto")
    if presupuesto is not None and producto["precio"] > presupuesto:
        violadas.add("presupuesto")

    color = ctx.get("color")
    if color and producto["tipo"] == PRENDA_BUSCADA and producto["color_nombre"] != color:
        violadas.add("color")

    evento = ctx.get("evento")
    if evento is not None:
        # An event the catalog has no flag for cannot be vouched for.
        flag = FLAG_POR_EVENTO.get(evento)
        if flag is None or not producto.get(flag, False):
            violadas.add("ocasion")

    estacion = ctx.get("estacion")
    if estacion and producto["temporada"] != estacion:
        violadas.add("temporada")

    return [r for r in RESTRICCIONES if r in violadas and r not in ignorar]


def viables_de_tipo(seed: Seed, ctx: dict, tipo: str, ignorar: frozenset[str] = SIN_IGNORAR) -> list[dict]:
    """Products of a garment type that violate nothing on their own."""
    return [p for p in seed.productos.values() if p["tipo"] == tipo and not motivos(p, ctx, ignorar)]


def combinaciones_viables(seed: Seed, ctx: dict, ignorar: frozenset[str] = SIN_IGNORAR) -> list[tuple[str, ...]]:
    """Every buyable combination: one viable product per requested type, total within budget."""
    tipos = tipos_pedidos(ctx)
    if not tipos:
        return []
    presupuesto = None if "presupuesto" in ignorar else ctx.get("presupuesto")
    por_tipo = [viables_de_tipo(seed, ctx, tipo, ignorar) for tipo in tipos]
    return [
        tuple(p["id"] for p in combo)
        for combo in itertools.product(*por_tipo)
        if presupuesto is None or sum(p["precio"] for p in combo) <= presupuesto
    ]


def restricciones_bloqueantes(seed: Seed, ctx: dict) -> list[str]:
    """Restrictions whose single relaxation makes some combination viable.

    Empty when a combination is already viable, and also when no single
    relaxation is enough.
    """
    if combinaciones_viables(seed, ctx):
        return []
    return [r for r in RESTRICCIONES if combinaciones_viables(seed, ctx, frozenset({r}))]


def violaciones(seed: Seed, ctx: dict, productos: list[tuple[str, object]]) -> list[str]:
    """Why a recommended combination ``[(id, talle), …]`` is not viable. Empty if it is."""
    pedido = ctx.get("talle") or {}
    encontradas: list[str] = []
    por_tipo: dict[str, str] = {}
    total = 0

    for producto_id, talle in productos:
        producto = seed.productos.get(producto_id)
        if producto is None:
            encontradas.append(f"{producto_id}: no existe en el catálogo")
            continue
        tipo = producto["tipo"]
        total += producto["precio"]
        if tipo in por_tipo:
            encontradas.append(f"{producto_id}: segundo producto de tipo {tipo} (ya está {por_tipo[tipo]})")
        por_tipo[tipo] = producto_id

        if pedido.get(tipo) is None:
            encontradas.append(f"{producto_id}: el usuario no dio talle de {tipo}")
            sin_evaluar = {"talle", "presupuesto"}
        else:
            if str(talle) != str(pedido[tipo]):
                encontradas.append(f"{producto_id}: talle {talle} distinto del pedido ({pedido[tipo]})")
            sin_evaluar = {"presupuesto"}  # the budget is judged on the total
        for motivo in motivos(producto, ctx, frozenset(sin_evaluar)):
            encontradas.append(f"{producto_id}: incumple {motivo}")

    for tipo in tipos_pedidos(ctx):
        if tipo not in por_tipo:
            encontradas.append(f"falta un producto de tipo {tipo}")

    presupuesto = ctx.get("presupuesto")
    if presupuesto is not None and total > presupuesto:
        encontradas.append(f"total ${total} supera el presupuesto ${presupuesto}")
    return encontradas


def cobertura_por_talle(
    seed: Seed,
    presupuestos: list[int],
    tipo: str = PRENDA_BUSCADA,
    evento: str = "casamiento_noche",
    estacion: str = "verano",
) -> list[tuple[str, bool, float | None]]:
    """Rows ``(talle, has_viable, cheapest_viable_price)`` over a talle × budget grid.

    Agent-independent: it measures what the catalog offers each size group. The
    grid covers every even size between the smallest and largest in stock, so
    sizes the catalog skips show up as uncovered.
    """
    talles = sorted(
        int(t) for p in seed.productos.values() if p["tipo"] == tipo for t in p["stock"] if t.isdigit()
    )
    if not talles:
        return []
    filas = []
    for talle in range(talles[0], talles[-1] + 1, 2):
        for presupuesto in presupuestos:
            ctx = {"evento": evento, "estacion": estacion, "talle": {tipo: talle}, "presupuesto": presupuesto}
            precios = [p["precio"] for p in viables_de_tipo(seed, ctx, tipo)]
            filas.append((str(talle), bool(precios), min(precios) if precios else None))
    return filas
