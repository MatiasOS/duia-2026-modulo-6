"""Benchmark runner.

Runs every case through an assistant once per repetition, persists the traces,
evaluates them from what was persisted, and writes the entrada / esperado /
observado / resultado record the enunciado requires.

    python3 eval/run_benchmark.py                                    # mock
    python3 eval/run_benchmark.py --assistant src.agente:assistant   # real agent
    python3 eval/run_benchmark.py --repeticiones 3 --run-id entrega

Output goes to ``eval/results/<run_id>/``: ``traces.json``, ``resultados.json``
and ``reporte.md``. Exit code 0 only when every case passes its hard checks in
every repetition, so the benchmark works as a regression suite.
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, ""):
    # Run as a script: import through the repo root like everyone else, and
    # drop eval/ from the path so ``contract`` is never imported twice.
    sys.path[:] = [str(ROOT)] + [p for p in sys.path if Path(p or ".").resolve() != ROOT / "eval"]

from eval import harness, oracle  # noqa: E402
from eval.contract import CaseTrace  # noqa: E402
from eval.metrics import deterministic, latency  # noqa: E402
from eval.metrics.checks import aprobado  # noqa: E402
from eval.metrics.conformance import check_conformidad  # noqa: E402
from eval.seed import Seed, cargar  # noqa: E402

CASOS = ROOT / "eval" / "fixtures" / "casos.json"
RESULTADOS = ROOT / "eval" / "results"
ASSISTANT_POR_DEFECTO = "eval.mock_assistant:assistant"
ORDENES = ("semantica", "contexto", "hibrido")


def cargar_casos(ruta: Path = CASOS) -> list[dict]:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)["casos"]


# --- run -------------------------------------------------------------------

def ejecutar(assistant, casos: list[dict], repeticiones: int) -> list[dict]:
    """One trace per case and repetition. A crash is recorded, never raised."""
    corridas = []
    for repeticion in range(1, repeticiones + 1):
        for caso in casos:
            corrida = {"caso_id": caso["id"], "repeticion": repeticion, "trace": None, "error": None}
            try:
                corrida["trace"] = harness.run_case(assistant, caso).to_dict()
            except Exception as e:  # the benchmark must survive a broken case
                corrida["error"] = f"{type(e).__name__}: {e}"
            corridas.append(corrida)
    return corridas


# --- evaluate --------------------------------------------------------------

def _observado(trace: CaseTrace) -> dict:
    final = trace.turnos[-1]
    return {
        "decisiones": [t.decision for t in trace.turnos],
        "respuestas": [t.response for t in trace.turnos],
        "final": {
            k: v
            for k, v in CaseTrace(trace.caso_id, [final]).to_dict()["turnos"][0].items()
            if k in ("contexto", "recommendation", "faltantes", "citas")
        },
    }


def evaluar(casos: list[dict], corridas: list[dict], seed: Seed) -> list[dict]:
    """Per case: the checks of every repetition plus the metrics of the first one."""
    resultados = []
    for caso in casos:
        repeticiones, primera = [], None
        for corrida in (c for c in corridas if c["caso_id"] == caso["id"]):
            evaluada = {"repeticion": corrida["repeticion"], "error": corrida["error"], "conformidad": {}, "checks": {}}
            if corrida["trace"] is not None and corrida["trace"]["turnos"]:
                trace = CaseTrace.from_dict(corrida["trace"])
                primera = primera or trace
                evaluada["conformidad"] = check_conformidad(caso["entrada"]["mensajes"], trace, seed)
                evaluada["checks"] = deterministic.check_case(caso, trace, seed)
                evaluada["aprobado"] = aprobado(evaluada["conformidad"]) and aprobado(evaluada["checks"])
            else:
                evaluada["error"] = corrida["error"] or "el trace no tiene turnos"
                evaluada["aprobado"] = False
            repeticiones.append(evaluada)
        resultados.append({
            "id": caso["id"],
            "titulo": caso["titulo"],
            "tipo": caso["tipo"],
            "entrada": caso["entrada"],
            "esperado": caso["esperado"],
            "observado": _observado(primera) if primera else None,
            "repeticiones": repeticiones,
            "aprobadas": sum(r["aprobado"] for r in repeticiones),
            "aprobado": all(r["aprobado"] for r in repeticiones),
            "retrieval": deterministic.metricas_retrieval(caso, primera) if primera else None,
            "ranking": deterministic.metricas_ranking(caso, primera, seed) if primera else None,
        })
    return resultados


def _commit() -> str | None:
    try:
        salida = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return salida.stdout.strip() or None


def resumir(casos: list[dict], corridas: list[dict], resultados: list[dict], seed: Seed, args, run_id: str) -> dict:
    traces = [CaseTrace.from_dict(c["trace"]) for c in corridas if c["trace"] is not None]
    rankeados = [r["ranking"] for r in resultados if r["ranking"]]
    presupuestos = sorted({c["contexto"]["presupuesto"] for c in casos if c["contexto"]["presupuesto"]})
    usos = [t.uso for tr in traces for t in tr.turnos if t.uso]
    return {
        "run_id": run_id,
        "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
        "assistant": args.assistant,
        "repeticiones": args.repeticiones,
        "python": platform.python_version(),
        "commit": _commit(),
        "meta_agente": next((tr.meta for tr in traces if tr.meta), {}),
        "casos": len(resultados),
        "casos_aprobados": sum(r["aprobado"] for r in resultados),
        "primer_viable": {
            orden: deterministic.first_viable_rate([(r[orden]["orden"], set(r["viables"])) for r in rankeados])
            for orden in ORDENES
        },
        "latencia": {
            "turnos_medidos": latency.turnos_agregados(traces),
            "etapas_declaradas": latency.etapas_agregadas(traces),
        },
        "uso": {
            clave: sum(u.get(clave, 0) for u in usos)
            for clave in sorted({k for u in usos for k in u if isinstance(u[k], (int, float))})
        },
        "fairness_por_talle": {
            "presupuestos": presupuestos,
            "grupos": deterministic.fairness_by_group(oracle.cobertura_por_talle(seed, presupuestos)),
        },
    }


# --- report ----------------------------------------------------------------

def _n(valor, formato: str = ".3f") -> str:
    return "n/d" if valor is None else format(valor, formato)


def _pesos(monto: float) -> str:
    return "$" + f"{monto:,.0f}".replace(",", ".")


def _marca(check: dict) -> str:
    if check["paso"]:
        return "PASÓ"
    return "FALLÓ" if check["dura"] else "DIFIERE"


def _lineas_checks(evaluada: dict) -> list[str]:
    """Console lines for one repetition: failures in full, passing groups collapsed."""
    lineas = []
    for grupo, colapsar in (("conformidad", ""), ("checks", "contexto.")):
        checks = evaluada[grupo]
        colapsables = [n for n in checks if n.startswith(colapsar)]
        if colapsables and all(checks[n]["paso"] for n in colapsables):
            etiqueta = "invariantes del contrato" if grupo == "conformidad" else "slots coinciden con la referencia"
            lineas.append(f"    - {grupo}.{colapsar.rstrip('.') or '*'}: PASÓ · {len(colapsables)} {etiqueta}")
        else:
            colapsables = []
        lineas += [
            f"    - {grupo}.{nombre}: {_marca(check)} · {check['detalle']}"
            for nombre, check in checks.items()
            if nombre not in colapsables
        ]
    return lineas


def _lineas_metricas(resumen: dict, resultados: list[dict]) -> list[str]:
    """Metric sections, shared by the console and the markdown report."""
    lineas = ["", "## Recuperación (turno final, contra `contextos_relevantes`)", ""]
    con_retrieval = [r for r in resultados if r["retrieval"]]
    for r in con_retrieval:
        m = r["retrieval"]
        lineas.append(
            f"- {r['id']}: {m['recuperados']} recuperados · recall {_n(m['recall'])} · "
            f"precision {_n(m['precision'])} · MRR {_n(m['mrr'])}"
        )
    if not con_retrieval:
        lineas.append("- sin casos con retrieval etiquetado")

    lineas += ["", "## Ordenamiento: semántica vs. contexto vs. híbrido (NDCG@5)", ""]
    for r in (r for r in resultados if r["ranking"]):
        m = r["ranking"]
        lineas.append(f"- {r['id']}: τ(semántica, híbrido) {_n(m['tau_semantica_hibrido'])} · viables {m['viables'] or 'ninguno'}")
        for orden in ORDENES:
            lineas.append(
                f"    - {orden}: primero {m[orden]['orden'][0] if m[orden]['orden'] else '—'} · "
                f"NDCG estilo {_n(m[orden]['ndcg_estilo'])} · NDCG utilidad {_n(m[orden]['ndcg_utilidad'])}"
            )
    tasas = " · ".join(f"{orden} {_n(resumen['primer_viable'][orden], '.0%')}" for orden in ORDENES)
    lineas.append(f"- % de consultas con el primero viable (solo donde hay algo viable): {tasas}")

    fairness = resumen["fairness_por_talle"]
    lineas += ["", "## Cobertura del catálogo por talle (casamiento de noche, verano)", ""]
    lineas.append(f"Presupuestos de la grilla: {fairness['presupuestos']}. No depende del agente: mide el stock.")
    lineas.append("")
    for talle, g in fairness["grupos"].items():
        precio = g["precio_promedio"]
        mas_barato = "sin saco viable" if precio is None else f"saco viable más barato, en promedio {_pesos(precio)}"
        lineas.append(f"- talle {talle}: cobertura {g['cobertura']:.0%} de {g['consultas']} consultas · {mas_barato}")

    lat = resumen["latencia"]
    lineas += ["", "## Latencia", ""]
    t = lat["turnos_medidos"]
    if t:
        p95 = "n/d" if t["p95"] is None else f"{t['p95']:.2f} ms"
        lineas.append(
            f"- turno (medido por el harness): n={t['n']} · p50 {t['p50']:.2f} ms · media {t['mean']:.2f} ms · "
            f"p95 {p95} · máx {t['max']:.2f} ms"
        )
    for nombre, s in lat["etapas_declaradas"].items():
        lineas.append(
            f"- {nombre} (declarada por el agente): n={s['n']} · p50 {s['p50']:.2f} ms · "
            f"media {s['mean']:.2f} ms · máx {s['max']:.2f} ms"
        )
    lineas.append(f"- p95 se informa a partir de {latency.MIN_MUESTRAS_P95} muestras; con menos es el máximo.")
    uso = resumen["uso"]
    lineas.append("- uso: " + (", ".join(f"{k}={v}" for k, v in uso.items()) if uso else "el asistente no informa tokens ni costo"))
    return lineas


def imprimir(resumen: dict, resultados: list[dict]) -> None:
    print("=" * 78)
    print(f"BENCHMARK · {resumen['assistant']} · corrida {resumen['run_id']} · {resumen['repeticiones']} repetición(es)")
    print("=" * 78)
    for r in resultados:
        estado = "APROBADO" if r["aprobado"] else "DESAPROBADO"
        print(f"\n[{r['id']}] {r['titulo']} — {estado} ({r['aprobadas']}/{len(r['repeticiones'])} repeticiones)")
        primera = r["repeticiones"][0]
        if primera["error"]:
            print(f"    - ERROR: {primera['error']}")
        print("\n".join(_lineas_checks(primera)))
    print("\n".join(linea.replace("## ", "").replace("`", "") for linea in _lineas_metricas(resumen, resultados)))
    print("\n" + "=" * 78)
    print(f"RESULTADO: {resumen['casos_aprobados']}/{resumen['casos']} casos aprobados")


def reporte_md(resumen: dict, resultados: list[dict]) -> str:
    def bloque(dato) -> list[str]:
        return ["```json", json.dumps(dato, ensure_ascii=False, indent=2), "```"]

    lineas = [
        "# Benchmark · Asistente de vestuario",
        "",
        f"Corrida `{resumen['run_id']}` · {resumen['fecha']} · asistente `{resumen['assistant']}` · "
        f"{resumen['repeticiones']} repetición(es) · Python {resumen['python']} · commit `{resumen['commit'] or 'n/d'}`",
        "",
        f"**Resultado: {resumen['casos_aprobados']}/{resumen['casos']} casos aprobados.** "
        "Un caso aprueba cuando pasa todos los checks duros (conformidad con el contrato y checks del caso) "
        "en todas las repeticiones. Los checks blandos se informan como DIFIERE y no desaprueban.",
        "",
        "| Caso | Tipo | Decisiones observadas | Repeticiones aprobadas | Resultado |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in resultados:
        decisiones = " → ".join(r["observado"]["decisiones"]) if r["observado"] else "—"
        lineas.append(
            f"| `{r['id']}` | {r['tipo']} | {decisiones} | {r['aprobadas']}/{len(r['repeticiones'])} | "
            f"{'APROBADO' if r['aprobado'] else 'DESAPROBADO'} |"
        )

    for r in resultados:
        usuario = r["entrada"]["usuario_id"]
        quien = f"usuario `{usuario}`" if usuario else "usuario nuevo, sin historial"
        lineas += ["", f"## `{r['id']}` — {r['titulo']}", "", f"### Entrada ({quien})", ""]
        lineas += [f"{i}. {m}" for i, m in enumerate(r["entrada"]["mensajes"], start=1)]
        lineas += ["", "### Resultado esperado", ""] + bloque(r["esperado"])
        lineas += ["", "### Salida observada", ""]
        if r["observado"]:
            for i, (decision, respuesta) in enumerate(zip(r["observado"]["decisiones"], r["observado"]["respuestas"]), start=1):
                lineas += [f"{i}. **{decision}** — {respuesta}"]
            lineas += ["", "Turno final:", ""] + bloque(r["observado"]["final"])
        else:
            lineas.append("Sin trace.")
        lineas += ["", "### Resultado de la validación", ""]
        for evaluada in r["repeticiones"]:
            if len(r["repeticiones"]) > 1:
                lineas += [f"Repetición {evaluada['repeticion']}: {'aprobada' if evaluada['aprobado'] else 'desaprobada'}", ""]
            if evaluada["error"]:
                lineas += [f"**Error:** {evaluada['error']}", ""]
                continue
            lineas += ["| Check | Tipo | Resultado | Detalle |", "| --- | --- | --- | --- |"]
            for grupo in ("conformidad", "checks"):
                for nombre, check in evaluada[grupo].items():
                    detalle = check["detalle"].replace("|", "\\|")
                    lineas.append(
                        f"| `{grupo}.{nombre}` | {'duro' if check['dura'] else 'blando'} | {_marca(check)} | {detalle} |"
                    )
            lineas.append("")
    lineas += _lineas_metricas(resumen, resultados)
    return "\n".join(lineas) + "\n"


# --- entrypoint ------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Corre el benchmark del asistente de vestuario.")
    parser.add_argument("--assistant", default=ASSISTANT_POR_DEFECTO, help="modulo:atributo del asistente")
    parser.add_argument("--repeticiones", type=int, default=1, help="veces que se corre cada caso")
    parser.add_argument("--run-id", default=None, help="nombre de la corrida (por defecto, fecha y hora)")
    parser.add_argument("--salida", default=None, help="directorio de salida (por defecto eval/results/<run_id>)")
    args = parser.parse_args(argv)
    if args.repeticiones < 1:
        parser.error("--repeticiones debe ser al menos 1")

    casos, seed = cargar_casos(), cargar()
    assistant = harness.cargar_assistant(args.assistant)
    run_id = args.run_id or time.strftime("%Y%m%d-%H%M%S")
    salida = Path(args.salida) if args.salida else RESULTADOS / run_id
    salida.mkdir(parents=True, exist_ok=True)

    # Persist first, then evaluate what was persisted: the files are the evidence.
    ruta_traces = salida / "traces.json"
    ruta_traces.write_text(
        json.dumps(ejecutar(assistant, casos, args.repeticiones), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    corridas = json.loads(ruta_traces.read_text(encoding="utf-8"))

    resultados = evaluar(casos, corridas, seed)
    resumen = resumir(casos, corridas, resultados, seed, args, run_id)
    (salida / "resultados.json").write_text(
        json.dumps({"resumen": resumen, "casos": resultados}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (salida / "reporte.md").write_text(reporte_md(resumen, resultados), encoding="utf-8")

    imprimir(resumen, resultados)
    print(f"Evidencia: {salida}")
    return 0 if resumen["casos_aprobados"] == resumen["casos"] else 1


if __name__ == "__main__":
    sys.exit(main())
