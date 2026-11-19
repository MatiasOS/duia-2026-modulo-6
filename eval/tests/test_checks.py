"""The checks pass a correct agent and fail a wrong one, whatever its prose says."""
import unittest

from eval import harness
from eval.contract import CaseTrace, ContextoPedido, Etapa, Producto, Recommendation, ToolCall, Turn
from eval.metrics.checks import aprobado
from eval.metrics.conformance import check_conformidad
from eval.metrics.deterministic import check_case, metricas_ranking, metricas_retrieval
from eval.mock_assistant import MockAssistant
from eval.tests.dobles import casos, seed, trace_del_mock


def conformidad(caso_id: str, trace: CaseTrace) -> dict:
    return check_conformidad(casos()[caso_id]["entrada"]["mensajes"], trace, seed())


def fallidos(checks: dict) -> set[str]:
    return {nombre for nombre, c in checks.items() if not c["paso"]}


class ElMockAprueba(unittest.TestCase):
    def test_todos_los_casos_pasan_conformidad_y_checks(self):
        for caso_id, caso in casos().items():
            with self.subTest(caso=caso_id):
                trace = trace_del_mock(caso_id)
                self.assertEqual(fallidos(conformidad(caso_id, trace)), set())
                self.assertEqual(fallidos(check_case(caso, trace, seed())), set())


class RespuestasQueSuenanBien(unittest.TestCase):
    """The answers that passed the old keyword checks (review finding A6)."""

    def trace(self, caso_id, respuesta, recommendation=None, decision="recomendar"):
        mensajes = casos()[caso_id]["entrada"]["mensajes"]
        return CaseTrace(caso_id, [
            Turn(i, m, response=respuesta, decision=decision, recommendation=recommendation, contexto=ContextoPedido())
            for i, m in enumerate(mensajes, start=1)
        ])

    def test_nombrar_el_talle_no_es_pedirlo(self):
        trace = self.trace("dato_faltante", "No hace falta tu talle. Llevate el SAC-0602 de terciopelo.")
        checks = check_case(casos()["dato_faltante"], trace, seed())
        self.assertLessEqual({"decisiones", "faltantes"}, fallidos(checks))
        self.assertFalse(aprobado(checks))

    def test_nombrar_el_presupuesto_no_es_identificar_la_restriccion(self):
        rec = Recommendation(productos=[Producto("SAC-0388", 56, 1, 198500)], total=198500)
        trace = self.trace("restriccion_incumplida", "Tu presupuesto alcanza. ¿Te lo envuelvo? Llevate el SAC-0388.", rec)
        checks = check_case(casos()["restriccion_incumplida"], trace, seed())
        self.assertLessEqual({"decisiones", "sin_productos", "restriccion"}, fallidos(checks))

    def test_decir_no_encontre_no_es_declarar_falta_de_evidencia(self):
        rec = Recommendation(productos=[Producto("SAC-0602", 50, 1, 259000)], total=259000)
        trace = self.trace("evidencia_insuficiente", "No encontré motivos para dudar: el SAC-0602 es ideal.", rec)
        checks = check_case(casos()["evidencia_insuficiente"], trace, seed())
        self.assertLessEqual({"decisiones", "no_recomienda"}, fallidos(checks))

    def test_la_decision_correcta_con_la_restriccion_equivocada_falla(self):
        trace = trace_del_mock("restriccion_incumplida")
        trace.turnos[-1].recommendation.motivo = "talle"
        checks = check_case(casos()["restriccion_incumplida"], trace, seed())
        self.assertEqual(fallidos(checks), {"restriccion", "restriccion_preferida"})


class CualquierCombinacionViableAprueba(unittest.TestCase):
    """Review finding A4: the ground truth accepts every viable outfit."""

    def test_la_alternativa_mas_barata_aprueba_y_solo_difiere_de_la_preferida(self):
        trace = trace_del_mock("caso_tipico")
        trace.turnos[-1].recommendation = Recommendation(
            productos=[Producto("SAC-0451", 50, 2, 189000), Producto("CAM-1150", "M", 7, 38900)],
            propias=["pantalon", "zapatos"], total=227900,
        )
        checks = check_case(casos()["caso_tipico"], trace, seed())
        self.assertTrue(checks["combinacion_viable"]["paso"])
        self.assertEqual(fallidos(checks), {"combinacion_preferida"})
        self.assertFalse(checks["combinacion_preferida"]["dura"])
        self.assertTrue(aprobado(checks))
        self.assertEqual(fallidos(conformidad("caso_tipico", trace)), set())

    def test_una_combinacion_fuera_de_presupuesto_no_aprueba(self):
        trace = trace_del_mock("cambio_preferencia")
        trace.turnos[-1].recommendation = Recommendation(
            productos=[Producto("SAC-0451", 50, 2, 189000), Producto("CAM-1102", "M", 12, 54900)],
            propias=["pantalon", "zapatos"], total=243900,
        )
        checks = check_case(casos()["cambio_preferencia"], trace, seed())
        self.assertIn("supera el presupuesto", checks["combinacion_viable"]["detalle"])
        self.assertFalse(aprobado(checks))


class SoloSeJuzgaElTurnoFinal(unittest.TestCase):
    """Review finding D5: an earlier recommendation is not the current one."""

    def test_una_recomendacion_de_un_turno_anterior_no_cuenta(self):
        caso = {**casos()["dato_faltante"], "entrada": {"usuario_id": None, "mensajes": ["a", "b"]}}
        caso["esperado"] = {**caso["esperado"], "decisiones": ["recomendar", "aclarar"]}
        trace = CaseTrace("dato_faltante", [
            Turn(1, "a", decision="recomendar", recommendation=Recommendation(total=1)),
            Turn(2, "b", decision="aclarar", faltantes=["talle"],
                 contexto=ContextoPedido(evento="casamiento_noche", estacion="verano", prendas_propias=["pantalon"])),
        ])
        checks = check_case(caso, trace, seed())
        self.assertTrue(checks["no_recomienda"]["paso"])
        self.assertTrue(aprobado(checks))

    def test_el_contexto_final_conserva_lo_dicho_en_el_primer_turno(self):
        final = trace_del_mock("cambio_preferencia").turnos[-1].contexto
        self.assertEqual(final.talle, {"saco": 50, "camisa": "M"})
        self.assertEqual((final.color, final.presupuesto), ("verde", 230000))

    def test_olvidar_el_talle_falla(self):
        trace = trace_del_mock("cambio_preferencia")
        trace.turnos[-1].contexto.talle = {}
        self.assertIn("contexto.talle", fallidos(check_case(casos()["cambio_preferencia"], trace, seed())))


class Conformidad(unittest.TestCase):
    """Each contract invariant fails when, and only when, it is broken."""

    def romper(self, caso_id, mutar) -> set[str]:
        trace = trace_del_mock(caso_id)
        mutar(trace)
        return fallidos(conformidad(caso_id, trace))

    def test_un_turno_por_mensaje(self):
        self.assertEqual(self.romper("caso_tipico", lambda tr: tr.turnos.pop(0)), {"turnos"})

    def test_decision_fuera_del_vocabulario(self):
        def mutar(tr):
            tr.turnos[0].decision = "saludar"
        # "forma" fails too: faltantes is only allowed when the decision is "aclarar"
        self.assertEqual(self.romper("dato_faltante", mutar), {"decision", "forma"})

    def test_etapa_no_canonica(self):
        def mutar(tr):
            tr.turnos[-1].etapas.append(Etapa("pensar", 0.0))
        self.assertEqual(self.romper("caso_tipico", mutar), {"etapas"})

    def test_recomendar_sin_pasar_por_stock(self):
        def mutar(tr):
            tr.turnos[-1].etapas = [e for e in tr.turnos[-1].etapas if e.nombre != "stock"]
        self.assertEqual(self.romper("caso_tipico", mutar), {"etapas"})

    def test_decision_y_recommendation_no_coinciden(self):
        def mutar(tr):
            tr.turnos[-1].recommendation = None
        self.assertEqual(self.romper("caso_tipico", mutar), {"forma"})

    def test_aclarar_sin_decir_que_falta(self):
        def mutar(tr):
            tr.turnos[0].faltantes = []
        self.assertEqual(self.romper("dato_faltante", mutar), {"forma"})

    def test_precio_inventado(self):
        def mutar(tr):
            rec = tr.turnos[-1].recommendation
            rec.productos[0].precio -= 50000
            rec.total -= 50000
        self.assertEqual(self.romper("caso_tipico", mutar), {"productos_reales", "stock_consultado"})

    def test_producto_recomendado_sin_consultar_stock(self):
        def mutar(tr):
            tr.turnos[-1].tool_calls = [tc for tc in tr.turnos[-1].tool_calls if tc.argumentos["sku"] != "CAM-1102"]
        self.assertEqual(self.romper("caso_tipico", mutar), {"stock_consultado"})

    def test_resultado_de_la_tool_que_no_coincide_con_la_base(self):
        def mutar(tr):
            tr.turnos[-1].tool_calls.append(ToolCall("consultar_stock", {"sku": "SAC-0417", "talle": 50}, {"stock": 9, "precio": 1}))
        self.assertEqual(self.romper("caso_tipico", mutar), {"stock_consultado"})

    def test_firma_distinta_de_la_tool(self):
        def mutar(tr):
            tr.turnos[-1].tool_calls.append(ToolCall("consultar_stock", {"talle": 56, "presupuesto": 120000}, {"filas": 0}))
        self.assertEqual(self.romper("caso_tipico", mutar), {"stock_consultado"})

    def test_citar_lo_que_no_se_recupero(self):
        def mutar(tr):
            tr.turnos[-1].citas.append("GUIA-09")
        self.assertEqual(self.romper("caso_tipico", mutar), {"fuentes"})

    def test_rankings_sobre_conjuntos_distintos(self):
        def mutar(tr):
            tr.turnos[-1].rankings.hibrido.pop()
        self.assertEqual(self.romper("caso_tipico", mutar), {"rankings"})

    def test_no_exponer_el_contexto(self):
        def mutar(tr):
            tr.turnos[-1].contexto = None
        self.assertEqual(self.romper("caso_tipico", mutar), {"contexto"})

    def test_declarar_mas_tiempo_que_el_medido(self):
        def mutar(tr):
            tr.turnos[-1].duracion_total_ms = tr.turnos[-1].duracion_medida_ms + 1000
        self.assertEqual(self.romper("caso_tipico", mutar), {"duraciones"})


class MetricasPorCaso(unittest.TestCase):
    def test_retrieval_solo_donde_hay_etiquetas(self):
        self.assertIsNone(metricas_retrieval(casos()["dato_faltante"], trace_del_mock("dato_faltante")))
        m = metricas_retrieval(casos()["caso_tipico"], trace_del_mock("caso_tipico"))
        self.assertEqual(m["recall"], 1.0)
        self.assertLess(m["precision"], 1.0)

    def test_el_hibrido_pone_primero_algo_viable_y_la_semantica_no(self):
        m = metricas_ranking(casos()["caso_tipico"], trace_del_mock("caso_tipico"), seed())
        self.assertEqual(m["viables"], ["SAC-0388", "SAC-0451"])
        self.assertEqual(m["semantica"]["orden"][0], "SAC-0417")
        self.assertIn(m["hibrido"]["orden"][0], m["viables"])
        self.assertGreater(m["hibrido"]["ndcg_utilidad"], m["semantica"]["ndcg_utilidad"])

    def test_sin_viables_la_utilidad_es_indefinida(self):
        m = metricas_ranking(casos()["restriccion_incumplida"], trace_del_mock("restriccion_incumplida"), seed())
        self.assertEqual(m["viables"], [])
        self.assertIsNone(m["hibrido"]["ndcg_utilidad"])


class ElPerfilCambiaLaEleccion(unittest.TestCase):
    """Review finding B2: the user id is an input, so personalization is testable."""

    def elegido(self, usuario_id):
        caso = {**casos()["caso_tipico"]}
        caso["entrada"] = {**caso["entrada"], "usuario_id": usuario_id}
        trace = harness.run_case(MockAssistant(seed()), caso)
        return trace.turnos[-1].recommendation.productos[0].id

    def test_cada_usuario_recibe_el_saco_de_su_color(self):
        self.assertEqual(self.elegido("U-2041"), "SAC-0388")  # prefers azul
        self.assertEqual(self.elegido("U-3187"), "SAC-0451")  # prefers verde


if __name__ == "__main__":
    unittest.main()
