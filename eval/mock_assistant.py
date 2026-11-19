"""Mock assistant: a deterministic, LLM-free stand-in that honors the contract.

It lets the harness run before the real agent exists, and it shows that every
benchmark case can be solved from the user messages alone. It parses with
regexes, retrieves by word overlap and ranks with the policy of ADR-0005.

It is a test double for the evaluation, not a model of answer quality: the
real agent replaces every stage with an LLM, a vector store and a stock tool.
"""
from __future__ import annotations

import copy
import itertools
import re
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import asdict, replace
from typing import Optional

from eval import oracle
from eval.contract import (
    RESTRICCIONES,
    TOOL_STOCK,
    Candidato,
    Context,
    ContextoPedido,
    Etapa,
    Producto,
    Rankings,
    Recommendation,
    ToolCall,
    Turn,
)
from eval.seed import Seed, cargar

K_FICHAS_POR_TIPO = 8

# Hybrid score weights (ADR-0005). Popularity stands in for "similar users":
# the seed has no co-purchase data.
PESOS_CON_HISTORIAL = {"contexto": 0.6, "perfil": 0.24, "popularidad": 0.16}
PESOS_USUARIO_NUEVO = {"contexto": 0.75, "perfil": 0.0, "popularidad": 0.25}

# Which blocking restriction to name first: the most negotiable one (ADR-0005).
NEGOCIABILIDAD = ("presupuesto", "color", "temporada", "talle", "ocasion")

TEXTO_EVENTO = {"casamiento_noche": "casamiento de noche"}
OTRO_EVENTO = r"\b(gala|fiesta|disfraces|cumpleaños|cóctel|coctel)\b"
MESES = {"verano": ("diciembre", "enero", "febrero"), "invierno": ("junio", "julio", "agosto")}  # hemisferio sur
COLORES_PEDIBLES = r"\ben\s+(azul|verde|gris|blanco|beige|bordó|celeste|marrón|negro)\b"
COLOR_DE_PRENDA = r"\b(negros?|azul(?:es)?|gris(?:es)?|marr[oó]n(?:es)?|blancos?|beige)\b"
PATRON_PROPIA = {"pantalon": (r"pantal[oó]n", "pantalón"), "zapatos": (r"zapatos", "zapatos")}

STOPWORDS = frozenset(
    "a al como con de del e el en es la las lo los mi mis no o para pero por que se son su tu tus u un una y".split()
)
PREGUNTA_POR_SLOT = {
    "evento": "para qué evento es",
    "talle": "qué talle de saco usás",
    "presupuesto": "cuánto querés gastar como máximo",
}
NOMBRE_RESTRICCION = {
    "talle": "el talle",
    "presupuesto": "el presupuesto",
    "color": "el color",
    "ocasion": "la ocasión",
    "temporada": "la temporada",
}


def _tokens(texto: str) -> frozenset[str]:
    """Lowercase, accent-free, singularized content words."""
    plano = unicodedata.normalize("NFD", texto.lower())
    plano = "".join(c for c in plano if unicodedata.category(c) != "Mn")
    palabras = (p[:-1] if len(p) > 3 and p.endswith("s") else p for p in re.findall(r"[a-z]+", plano))
    return frozenset(palabras) - STOPWORDS


def _pesos(n: int) -> str:
    return "$" + f"{n:,}".replace(",", ".")


class _Reloj:
    """Times the stages of one turn."""

    def __init__(self) -> None:
        self.inicio = time.perf_counter()
        self.etapas: list[Etapa] = []

    @contextmanager
    def etapa(self, nombre: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            fin = time.perf_counter()
            self.etapas.append(Etapa(nombre, (fin - t0) * 1000, (t0 - self.inicio) * 1000))

    def total_ms(self) -> float:
        return (time.perf_counter() - self.inicio) * 1000


class MockAssistant:
    def __init__(self, seed: Optional[Seed] = None) -> None:
        self.seed = seed or cargar()
        self._tokens_de = {
            **{i: _tokens(p["descripcion"]) for i, p in self.seed.productos.items()},
            **{i: _tokens(g["texto"]) for i, g in self.seed.guias.items()},
        }
        self._max_ventas = max(self.seed.popularidad.values())

    # --- interface ---------------------------------------------------------

    def nuevo_estado(self, usuario_id: Optional[str] = None) -> dict:
        return {
            "usuario_id": usuario_id,
            "contexto": ContextoPedido(),
            "propias": {},      # garment type -> how the user described it
            "evento_texto": "",  # the user's words, for events the catalog does not model
            "turno": 0,
        }

    def run_turn(self, estado: dict, mensaje: str) -> tuple[dict, Turn]:
        estado = copy.deepcopy(estado)
        estado["turno"] += 1
        ctx: ContextoPedido = estado["contexto"]
        reloj = _Reloj()
        turno = Turn(turn_id=estado["turno"], user_input=mensaje)

        with reloj.etapa("entender_pedido"):
            self._entender(estado, mensaje)
        turno.contexto = copy.deepcopy(ctx)

        if ctx.evento is None:
            return self._cerrar(estado, turno, reloj, *self._aclarar(ctx))

        with reloj.etapa("retrieval"):
            turno.consulta_retrieval = self._consulta(estado)
            fichas, guias, semantico = self._recuperar(estado, turno.consulta_retrieval)
            turno.retrieved_contexts = sorted(fichas + guias, key=lambda c: -(c.score or 0.0))

        # Precedence (ADR-0005): sin_evidencia > aclarar > preguntar > recomendar.
        evento_cubierto = ctx.evento in TEXTO_EVENTO and any(
            _tokens(TEXTO_EVENTO[ctx.evento]) <= self._tokens_de[g.id] for g in guias
        )
        if not evento_cubierto:
            respuesta = (
                "No encontré guías de estilo que cubran ese evento, así que no tengo evidencia "
                "suficiente para fundamentar una recomendación. ¿Me contás qué nivel de formalidad "
                "tiene o a qué evento se parece?"
            )
            return self._cerrar(estado, turno, reloj, "sin_evidencia", respuesta)
        if ctx.talle.get(oracle.PRENDA_BUSCADA) is None:
            return self._cerrar(estado, turno, reloj, *self._aclarar(ctx))

        turno.citas = [g.id for g in guias]
        candidatos = [self.seed.productos[f.id] for f in fichas]
        ctx_dict = asdict(ctx)

        with reloj.etapa("perfil"):
            usuario = self.seed.usuarios.get(estado["usuario_id"])

        with reloj.etapa("stock"):
            turno.tool_calls = [self._consultar_stock(p["id"], ctx.talle[p["tipo"]]) for p in candidatos]

        with reloj.etapa("ranking"):
            turno.candidatos = [self._puntuar(p, ctx_dict, usuario, semantico[p["id"]]) for p in candidatos]
            turno.rankings = self._rankear(turno.candidatos)
            elegidos = self._elegir(turno.candidatos, turno.rankings, ctx_dict)

        with reloj.etapa("generar_respuesta"):
            propias = list(ctx.prendas_propias)
            if elegidos:
                productos = [
                    Producto(id=p["id"], talle=ctx.talle[p["tipo"]],
                             stock=self.seed.stock(p["id"], ctx.talle[p["tipo"]]), precio=p["precio"])
                    for p in elegidos
                ]
                turno.recommendation = Recommendation(
                    productos=productos, propias=propias, total=sum(p.precio for p in productos)
                )
                turno.decision = "recomendar"
                turno.response = self._texto_recomendacion(estado, turno, elegidos, guias)
            else:
                motivo, turno.response = self._texto_sin_combinacion(candidatos, ctx_dict)
                turno.recommendation = Recommendation(propias=propias, viable=False, motivo=motivo)
                turno.decision = "preguntar"

        return self._cerrar(estado, turno, reloj, turno.decision, turno.response)

    # --- stages ------------------------------------------------------------

    def _entender(self, estado: dict, mensaje: str) -> None:
        """Update the context with whatever slots the message states."""
        ctx: ContextoPedido = estado["contexto"]
        texto = mensaje.lower()

        if "casamiento" in texto and "noche" in texto:
            ctx.evento = "casamiento_noche"
        elif re.search(OTRO_EVENTO, texto):
            ctx.evento, estado["evento_texto"] = "otro", mensaje
        for estacion, meses in MESES.items():
            if estacion in texto or any(mes in texto for mes in meses):
                ctx.estacion = estacion

        if m := re.search(r"talle\s+(\d{2})\b", texto):
            ctx.talle[oracle.PRENDA_BUSCADA] = int(m.group(1))
        if m := re.search(r"camisa\s+(?:talle\s+)?(xxl|xl|xs|s|m|l)\b", texto):
            ctx.talle["camisa"] = m.group(1).upper()
        if m := re.search(r"\$\s?(\d{1,3}(?:\.\d{3})+|\d+)", texto):
            ctx.presupuesto = int(m.group(1).replace(".", ""))
        if m := re.search(COLORES_PEDIBLES, texto):
            ctx.color = m.group(1)

        for oracion in re.split(r"[.!?]", texto):
            for tipo, (patron, nombre) in PATRON_PROPIA.items():
                if re.search(patron, oracion):
                    color = re.search(COLOR_DE_PRENDA, oracion)
                    estado["propias"][tipo] = f"{nombre} {color.group(1)}" if color else nombre
                    if tipo not in ctx.prendas_propias:
                        ctx.prendas_propias.append(tipo)

    def _aclarar(self, ctx: ContextoPedido) -> tuple[str, str, list[str]]:
        faltantes = [] if ctx.evento is not None else ["evento"]
        if ctx.talle.get(oracle.PRENDA_BUSCADA) is None:
            faltantes.append("talle")
        if ctx.presupuesto is None:
            faltantes.append("presupuesto")
        preguntas = " y ".join(PREGUNTA_POR_SLOT[s] for s in faltantes)
        return "aclarar", f"Para buscarte opciones necesito saber {preguntas}. ¿Me lo contás?", faltantes

    def _consulta(self, estado: dict) -> str:
        """The standalone query: what is searched, for what, with which own garments."""
        ctx: ContextoPedido = estado["contexto"]
        partes = [" y ".join(self._tipos_buscados(ctx))]
        partes.append("para " + (TEXTO_EVENTO.get(ctx.evento) or estado["evento_texto"]))
        if ctx.estacion:
            partes.append(f"en {ctx.estacion}")
        if estado["propias"]:
            partes.append("con " + " y ".join(estado["propias"].values()))
        if ctx.color:
            partes.append(f"color {ctx.color}")
        return " ".join(partes)

    @staticmethod
    def _tipos_buscados(ctx: ContextoPedido) -> list[str]:
        return [oracle.PRENDA_BUSCADA] + [t for t in ctx.talle if t != oracle.PRENDA_BUSCADA]

    def _recuperar(self, estado: dict, consulta: str) -> tuple[list[Context], list[Context], dict[str, float]]:
        """Top fichas per searched type, and every guide that covers a facet of the request."""
        ctx: ContextoPedido = estado["contexto"]
        q = _tokens(consulta)
        semantico = {i: len(q & tokens) / len(q) for i, tokens in self._tokens_de.items()}

        fichas = []
        for tipo in self._tipos_buscados(ctx):
            del_tipo = [p for p in self.seed.productos.values() if p["tipo"] == tipo]
            del_tipo.sort(key=lambda p: -semantico[p["id"]])
            fichas += [
                Context(id=p["id"], tipo="ficha", texto=p["descripcion"], score=round(semantico[p["id"]], 3))
                for p in del_tipo[:K_FICHAS_POR_TIPO]
            ]

        facetas = [_tokens(TEXTO_EVENTO[ctx.evento])] if ctx.evento in TEXTO_EVENTO else []
        facetas += [_tokens(descripcion) for descripcion in estado["propias"].values()]
        if ctx.estacion:
            facetas.append(_tokens(ctx.estacion))
        ids_guias = dict.fromkeys(
            i for faceta in facetas for i in self.seed.guias if faceta <= self._tokens_de[i]
        )
        guias = [
            Context(id=i, tipo="guia", texto=self.seed.guias[i]["texto"], score=round(semantico[i], 3))
            for i in ids_guias
        ]
        return fichas, guias, semantico

    def _consultar_stock(self, sku: str, talle) -> ToolCall:
        """The stock tool: (sku, talle) -> (stock, precio), read from the structured base."""
        resultado = {"stock": self.seed.stock(sku, talle), "precio": self.seed.productos[sku]["precio"]}
        return ToolCall(nombre=TOOL_STOCK, argumentos={"sku": sku, "talle": talle}, resultado=resultado)

    def _puntuar(self, producto: dict, ctx: dict, usuario: Optional[dict], semantico: float) -> Candidato:
        motivos = oracle.motivos(producto, ctx)
        contexto = 1 - len(motivos) / len(RESTRICCIONES)
        popularidad = self.seed.popularidad.get(producto["id"], 0) / self._max_ventas

        perfil = None
        if usuario is not None:
            minimo, maximo = usuario["rango_precio"]
            partes = [1.0 if minimo <= producto["precio"] <= maximo else 0.0]
            if not ctx.get("color"):  # what the user says in the chat overrides the profile color
                partes.append(1.0 if producto["color_nombre"] in usuario["colores"] else 0.0)
            perfil = sum(partes) / len(partes)

        pesos = PESOS_CON_HISTORIAL if usuario is not None else PESOS_USUARIO_NUEVO
        hibrido = (
            pesos["contexto"] * contexto + pesos["perfil"] * (perfil or 0.0) + pesos["popularidad"] * popularidad
        )
        return Candidato(
            id=producto["id"], viable=not motivos, motivos=motivos,
            score_semantico=round(semantico, 3), score_contexto=round(contexto, 3),
            score_perfil=None if perfil is None else round(perfil, 3), score_hibrido=round(hibrido, 3),
        )

    def _rankear(self, candidatos: list[Candidato]) -> Rankings:
        """Three orders of the searched garment's candidates.

        Hard restrictions filter, the rest orders (ADR-0005): the hybrid order
        puts every viable candidate before any non-viable one.
        """
        buscados = [c for c in candidatos if self.seed.productos[c.id]["tipo"] == oracle.PRENDA_BUSCADA]
        semantica = sorted(buscados, key=lambda c: -c.score_semantico)
        return Rankings(
            semantica=[c.id for c in semantica],
            contexto=[c.id for c in sorted(semantica, key=lambda c: -c.score_contexto)],
            hibrido=[c.id for c in sorted(semantica, key=lambda c: (not c.viable, -c.score_hibrido))],
        )

    def _elegir(self, candidatos: list[Candidato], rankings: Rankings, ctx: dict) -> list[dict]:
        """First combination within budget: best hybrid garment, then the most similar complements."""
        por_id = {c.id: c for c in candidatos}
        buscados = [self.seed.productos[i] for i in rankings.hibrido if por_id[i].viable]
        complementos = []
        for tipo in oracle.tipos_pedidos(ctx):
            if tipo == oracle.PRENDA_BUSCADA:
                continue
            del_tipo = [c for c in candidatos if c.viable and self.seed.productos[c.id]["tipo"] == tipo]
            del_tipo.sort(key=lambda c: -c.score_semantico)
            complementos.append([self.seed.productos[c.id] for c in del_tipo])

        presupuesto = ctx.get("presupuesto")
        for combo in itertools.product(buscados, *complementos):
            if presupuesto is None or sum(p["precio"] for p in combo) <= presupuesto:
                return list(combo)
        return []

    # --- answers -----------------------------------------------------------

    def _texto_recomendacion(self, estado: dict, turno: Turn, elegidos: list[dict], guias: list[Context]) -> str:
        ctx: ContextoPedido = estado["contexto"]
        descripciones = [
            f"{p['id']} ({p['nombre']}, talle {ctx.talle[p['tipo']]}, {_pesos(p['precio'])})" for p in elegidos
        ]
        partes = [f"Del catálogo te propongo {' con '.join(descripciones)}: total {_pesos(turno.recommendation.total)}."]
        if estado["propias"]:
            partes.append(f"Combina con lo que ya tenés: {' y '.join(estado['propias'].values())}.")
        primero = turno.rankings.semantica[0]
        if primero != elegidos[0]["id"]:
            motivos = next(c.motivos for c in turno.candidatos if c.id == primero)
            if motivos:
                bloqueos = " y ".join(NOMBRE_RESTRICCION[m] for m in motivos)
                partes.append(f"El más parecido a tu pedido, {primero}, queda afuera por {bloqueos}.")
        partes += [f"{g.texto} ({g.id})" for g in guias]
        return " ".join(partes)

    def _texto_sin_combinacion(self, candidatos: list[dict], ctx: dict) -> tuple[str, str]:
        """The blocking restriction to name and the question, grounded on the checked candidates."""
        consultados = replace(self.seed, productos={p["id"]: p for p in candidatos})
        bloqueantes = oracle.restricciones_bloqueantes(consultados, ctx)
        if bloqueantes:
            motivo = min(bloqueantes, key=NEGOCIABILIDAD.index)
        else:
            violadas = [m for p in candidatos for m in oracle.motivos(p, ctx)]
            motivo = max(RESTRICCIONES, key=violadas.count)

        texto = f"No hay una combinación que cumpla todo a la vez. Lo que bloquea es {NOMBRE_RESTRICCION[motivo]}"
        opciones = oracle.combinaciones_viables(consultados, ctx, frozenset({motivo}))
        if opciones:
            precios = [sum(self.seed.productos[i]["precio"] for i in combo) for combo in opciones]
            ids = ", ".join(sorted({i for combo in opciones for i in combo}))
            texto += f": sin esa condición hay {len(opciones)} opción(es) desde {_pesos(min(precios))} ({ids})"
            if motivo == "presupuesto":
                texto += f", y tu máximo es {_pesos(ctx['presupuesto'])}"
        return motivo, texto + ". ¿Qué cambio aceptarías?"

    @staticmethod
    def _cerrar(estado: dict, turno: Turn, reloj: _Reloj, decision: str, respuesta: str,
                faltantes: Optional[list[str]] = None) -> tuple[dict, Turn]:
        if not any(e.nombre == "generar_respuesta" for e in reloj.etapas):
            with reloj.etapa("generar_respuesta"):
                pass
        turno.decision, turno.response = decision, respuesta
        turno.faltantes = faltantes or []
        turno.etapas = reloj.etapas
        turno.duracion_total_ms = reloj.total_ms()
        return estado, turno


assistant = MockAssistant()
