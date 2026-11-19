import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from eval import run_benchmark
from eval.tests import dobles


def correr(*argumentos: str) -> tuple[int, Path, str]:
    """Run the benchmark into a temp dir. Returns (exit code, output dir, stdout)."""
    salida = Path(tempfile.mkdtemp(prefix="benchmark-"))
    consola = io.StringIO()
    with contextlib.redirect_stdout(consola):
        codigo = run_benchmark.main(["--salida", str(salida), "--run-id", "test", *argumentos])
    return codigo, salida, consola.getvalue()


class Benchmark(unittest.TestCase):
    def test_el_mock_aprueba_y_deja_la_evidencia(self):
        codigo, salida, consola = correr()
        self.assertEqual(codigo, 0)
        self.assertIn("RESULTADO: 5/5 casos aprobados", consola)

        resultados = json.loads((salida / "resultados.json").read_text(encoding="utf-8"))
        self.assertEqual(resultados["resumen"]["casos_aprobados"], 5)
        for caso in resultados["casos"]:
            # the four things the enunciado asks to record per case
            self.assertTrue(caso["entrada"]["mensajes"])
            self.assertTrue(caso["esperado"])
            self.assertTrue(caso["observado"]["respuestas"][-1])
            self.assertTrue(caso["repeticiones"][0]["checks"])

        traces = json.loads((salida / "traces.json").read_text(encoding="utf-8"))
        self.assertEqual(len(traces), 5)
        reporte = (salida / "reporte.md").read_text(encoding="utf-8")
        for caso in resultados["casos"]:
            self.assertIn(caso["entrada"]["mensajes"][0], reporte)

    def test_el_adversario_desaprueba_con_exit_code_distinto_de_cero(self):
        codigo, _, consola = correr("--assistant", "eval.mock_adversario:assistant")
        self.assertEqual(codigo, 1)
        self.assertIn("RESULTADO: 0/5 casos aprobados", consola)

    def test_un_asistente_que_explota_no_aborta_la_corrida(self):
        codigo, salida, consola = correr("--assistant", "eval.tests.dobles:explota")
        self.assertEqual(codigo, 1)
        self.assertIn("RuntimeError: sin conexión con el LLM", consola)
        resultados = json.loads((salida / "resultados.json").read_text(encoding="utf-8"))
        self.assertEqual(len(resultados["casos"]), 5)

    def test_cada_caso_corre_una_vez_por_repeticion(self):
        dobles.espia.usuarios.clear()
        codigo, salida, _ = correr("--assistant", "eval.tests.dobles:espia", "--repeticiones", "2")
        self.assertEqual(codigo, 0)
        self.assertEqual(len(dobles.espia.usuarios), 5 * 2)
        resultados = json.loads((salida / "resultados.json").read_text(encoding="utf-8"))
        self.assertTrue(all(len(c["repeticiones"]) == 2 for c in resultados["casos"]))


if __name__ == "__main__":
    unittest.main()
