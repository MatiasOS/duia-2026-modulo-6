"""Benchmark runner.

Loads the cases, runs each through the assistant, applies the deterministic
checks and metrics, and prints the entrada/esperado/observado/resultado table
the enunciado requires.

Run from the repo root:

    python eval/run_benchmark.py

Swap `mock_assistant` for the real assistant when it exists (one import line).
"""
from __future__ import annotations

import json
from pathlib import Path

import mock_assistant  # <- replace with the real assistant
from contract import CaseTrace
from metrics import deterministic, latency

ROOT = Path(__file__).resolve().parent.parent


def load_casos() -> list[dict]:
    with open(ROOT / "eval" / "fixtures" / "casos.json", encoding="utf-8") as f:
        return json.load(f)["casos"]


def main() -> None:
    casos = load_casos()
    print("=" * 78)
    print("BENCHMARK · Asistente de vestuario — resultados por caso")
    print("=" * 78)
    for caso in casos:
        trace = mock_assistant.run_case(caso)
        checks = deterministic.check_case(caso, trace)
        print(f"\n[{caso['id']}] {caso['titulo']}  (tipo: {caso['tipo']})")
        print(f"  esperado: {json.dumps(caso['esperado'], ensure_ascii=False)}")
        if trace.turnos and trace.turnos[-1].recommendation:
            r = trace.turnos[-1].recommendation
            obs = [{"id": p.id, "talle": p.talle, "stock": p.stock, "precio": p.precio} for p in r.productos]
            print(f"  observado: {json.dumps({'productos': obs, 'total': r.total, 'viable': r.viable, 'motivo': r.motivo}, ensure_ascii=False)}")
        else:
            print(f"  observado: {json.dumps(trace.to_dict(), ensure_ascii=False)[:200]}")
        for nombre, res in checks.items():
            marca = "PASÓ" if res["paso"] else "FALLÓ"
            print(f"    - {nombre}: {marca} · {res['detalle']}")

    # ranking metric example (semantic vs hybrid order agreement, caso_tipico)
    print("\n" + "=" * 78)
    print("EJEMPLO de métrica determinista de ranking (caso_tipico)")
    print("=" * 78)
    trace_tipico = mock_assistant.run_case(next(c for c in casos if c["id"] == "caso_tipico"))
    t = trace_tipico.turnos[-1]
    if t.rankings:
        tau = deterministic.kendall_tau(t.rankings.semantica, t.rankings.hibrido)
        print(f"  τ de Kendall (semántica vs híbrido): {tau:.3f}")
        relevancia: dict[str, float] = {"SAC-0388": 3.0, "SAC-0233": 3.0, "SAC-0451": 2.0, "SAC-0417": 2.0, "SAC-0512": 0.0, "SAC-0187": 0.0, "SAC-0602": 0.0, "SAC-0390": 0.0}
        print(f"  NDCG@5 (híbrido): {deterministic.ndcg_at_k(t.rankings.hibrido, relevancia, 5):.3f}")

    # latency per stage (aggregated over all cases)
    print("\n" + "=" * 78)
    print("LATENCIA por etapa (agregada sobre todos los casos del mock)")
    print("=" * 78)
    traces = [mock_assistant.run_case(c) for c in casos]
    agg = latency.etapas_agregadas(traces)
    if agg:
        for nombre, s in agg.items():
            print(f"  {nombre}: n={s['n']} · min {s['min']:.0f}ms · media {s['mean']:.0f}ms · p95 {s['p95']:.0f}ms · max {s['max']:.0f}ms")
    else:
        print("  (sin etapas instrumentadas en el mock)")
    for tr in traces:
        total = latency.duracion_total(tr)
        if total:
            print(f"  {tr.caso_id}: total {total:.0f}ms")


if __name__ == "__main__":
    main()
