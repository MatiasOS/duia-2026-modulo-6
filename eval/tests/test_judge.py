import json
import unittest

from eval.judge import juez
from eval.metrics import backends
from eval.tests.dobles import casos, trace_del_mock


def respuesta_del_juez(veredictos: dict[str, str]) -> str:
    return json.dumps({c: {"veredicto": v, "razon": "porque sí"} for c, v in veredictos.items()})


def juez_perfecto(prompt: str) -> str:
    """Answers with the hand labels of whichever calibration example it is shown."""
    ejemplo = next(e for e in juez.cargar_calibracion() if e["entrada"]["respuesta"] in prompt)
    return respuesta_del_juez(ejemplo["etiquetas"])


def juez_complaciente(prompt: str) -> str:
    return "Claro, acá va:\n" + respuesta_del_juez(dict.fromkeys(juez.CRITERIOS, "si"))


class Evidencia(unittest.TestCase):
    def test_incluye_los_resultados_de_stock(self):
        evidencia = juez.construir_evidencia(trace_del_mock("caso_tipico").turnos[-1])
        self.assertIn("[consultar_stock(sku=SAC-0388, talle=50)] stock=3, precio=198500", evidencia)
        self.assertTrue(any(e.startswith("[GUIA-07] (guia)") for e in evidencia))


class Prompt(unittest.TestCase):
    def test_lleva_la_conversacion_la_evidencia_y_la_respuesta(self):
        trace = trace_del_mock("cambio_preferencia")
        prompt = juez.construir_prompt(juez.entrada_del_juez(trace))
        self.assertNotIn("{{", prompt)
        for turno in trace.turnos:
            self.assertIn(f"user: {turno.user_input}", prompt)
        self.assertIn(f"assistant: {trace.turnos[0].response}", prompt)
        self.assertIn(trace.turnos[-1].response, prompt)
        self.assertIn("consultar_stock(sku=SAC-0451, talle=50)", prompt)

    def test_prompt_y_rubrica_nombran_cada_criterio(self):
        for archivo in ("prompt.md", "rubrica.md"):
            texto = (juez.DIR / archivo).read_text(encoding="utf-8")
            for criterio in juez.CRITERIOS:
                with self.subTest(archivo=archivo, criterio=criterio):
                    self.assertIn(f"`{criterio}`", texto)


class Interpretar(unittest.TestCase):
    def test_acepta_json_rodeado_de_texto(self):
        veredictos = juez.interpretar(juez_complaciente(""))
        self.assertEqual({v["veredicto"] for v in veredictos.values()}, {"si"})

    def test_rechaza_lo_malformado(self):
        incompleto = respuesta_del_juez({"respuesta_fundada": "si"})
        fuera_de_escala = respuesta_del_juez(dict.fromkeys(juez.CRITERIOS, "quizás"))
        for salida in ("no sé", "{rota", incompleto, fuera_de_escala):
            with self.subTest(salida=salida[:20]):
                with self.assertRaises(ValueError):
                    juez.interpretar(salida)


class Calibracion(unittest.TestCase):
    def test_cada_ejemplo_esta_etiquetado_en_todos_los_criterios(self):
        ejemplos = juez.cargar_calibracion()
        self.assertEqual(len({e["id"] for e in ejemplos}), len(ejemplos))
        for ejemplo in ejemplos:
            with self.subTest(ejemplo=ejemplo["id"]):
                self.assertEqual(set(ejemplo["etiquetas"]), set(juez.CRITERIOS))
                self.assertLessEqual(set(ejemplo["etiquetas"].values()), set(juez.VEREDICTOS))
                self.assertIn("revisado_por", ejemplo)
                self.assertIn(ejemplo["caso"], casos())

    def test_cada_criterio_tiene_ejemplos_que_pasan_y_que_fallan(self):
        ejemplos = juez.cargar_calibracion()
        for criterio in juez.CRITERIOS:
            with self.subTest(criterio=criterio):
                self.assertLessEqual({"si", "no"}, {e["etiquetas"][criterio] for e in ejemplos})

    def test_un_juez_que_coincide_tiene_acuerdo_total(self):
        resultado = juez.calibrar(juez_perfecto)
        self.assertEqual(set(resultado["acuerdo"].values()), {1.0})
        self.assertEqual(resultado["desacuerdos"], [])

    def test_un_juez_complaciente_queda_expuesto(self):
        resultado = juez.calibrar(juez_complaciente)
        self.assertTrue(all(acuerdo < 1.0 for acuerdo in resultado["acuerdo"].values()))
        self.assertIn(
            {"ejemplo": "tipico_precio_inventado", "criterio": "respuesta_fundada", "humano": "no", "juez": "si",
             "razon_del_juez": "porque sí"},
            resultado["desacuerdos"],
        )


class Adaptadores(unittest.TestCase):
    def test_fila_ragas_usa_referencia_en_texto_y_el_pedido_completo(self):
        caso, trace = casos()["cambio_preferencia"], trace_del_mock("cambio_preferencia")
        fila = backends.fila_ragas(caso, trace)
        self.assertEqual(set(fila), {"user_input", "retrieved_contexts", "response", "reference"})
        self.assertIsInstance(fila["reference"], str)
        self.assertIn("talle 50", fila["user_input"])
        self.assertTrue(any("consultar_stock" in c for c in fila["retrieved_contexts"]))

    def test_caso_deepeval_trae_las_tools_esperadas(self):
        caso, trace = casos()["caso_tipico"], trace_del_mock("caso_tipico")
        campos = backends.caso_deepeval(caso, trace)
        self.assertEqual(
            campos["expected_tools"][0], {"name": "consultar_stock", "input_parameters": {"sku": "SAC-0388", "talle": 50}}
        )
        self.assertTrue(campos["tools_called"])

    def test_compute_avisa_que_es_extension(self):
        with self.assertRaises(NotImplementedError):
            backends.compute("faithfulness", "ragas", trace_del_mock("caso_tipico"), casos()["caso_tipico"])
        with self.assertRaises(ValueError):
            backends.compute("tool_correctness", "ragas", trace_del_mock("caso_tipico"), casos()["caso_tipico"])


if __name__ == "__main__":
    unittest.main()
