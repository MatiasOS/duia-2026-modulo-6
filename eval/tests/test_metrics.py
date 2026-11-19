import unittest

from eval import compare
from eval.contract import CaseTrace, Etapa, Turn
from eval.metrics import deterministic as d
from eval.metrics import latency


class KendallTau(unittest.TestCase):
    def test_extremos(self):
        self.assertEqual(d.kendall_tau(list("abcd"), list("abcd")), 1.0)
        self.assertEqual(d.kendall_tau(list("abcd"), list("dcba")), -1.0)

    def test_se_calcula_sobre_los_items_compartidos(self):
        self.assertEqual(d.kendall_tau(list("abcd"), ["a", "b", "x", "y"]), 1.0)
        self.assertEqual(d.kendall_tau(["a", "x", "b"], ["b", "y", "a"]), -1.0)

    def test_indefinido_con_menos_de_dos_compartidos(self):
        self.assertIsNone(d.kendall_tau(list("abcd"), []))
        self.assertIsNone(d.kendall_tau(["a", "b"], ["a", "z"]))


class Ndcg(unittest.TestCase):
    RELEVANCIA = {"a": 3.0, "b": 2.0, "c": 0.0}

    def test_orden_ideal_y_peor_orden(self):
        self.assertEqual(d.ndcg_at_k(["a", "b", "c"], self.RELEVANCIA, 3), 1.0)
        self.assertLess(d.ndcg_at_k(["c", "b", "a"], self.RELEVANCIA, 3), 1.0)

    def test_los_repetidos_no_inflan(self):
        self.assertLessEqual(d.ndcg_at_k(["a", "a", "a"], self.RELEVANCIA, 3), 1.0)

    def test_indefinido_sin_relevantes(self):
        self.assertIsNone(d.ndcg_at_k(["a"], {"a": 0.0}, 3))


class Recuperacion(unittest.TestCase):
    def test_recall_y_precision(self):
        self.assertEqual(d.recall_at_k(["a", "x", "b"], {"a", "b", "c"}, 3), 2 / 3)
        self.assertEqual(d.precision_at_k(["a", "x", "b"], {"a", "b", "c"}, 3), 2 / 3)
        self.assertEqual(d.reciprocal_rank(["x", "a"], {"a"}), 0.5)
        self.assertEqual(d.reciprocal_rank(["x"], {"a"}), 0.0)

    def test_indefinidos(self):
        self.assertIsNone(d.recall_at_k(["a"], set(), 3))
        self.assertIsNone(d.precision_at_k(["a"], {"a"}, 0))


class PrimerViable(unittest.TestCase):
    def test_deja_afuera_las_consultas_sin_nada_viable(self):
        resultados = [(["a", "b"], {"a"}), (["a", "b"], {"b"}), (["a", "b"], set())]
        self.assertEqual(d.first_viable_rate(resultados), 0.5)

    def test_indefinido_si_ninguna_consulta_tiene_viables(self):
        self.assertIsNone(d.first_viable_rate([(["a"], set())]))


class Fairness(unittest.TestCase):
    def test_cobertura_y_precio_por_grupo(self):
        grupos = d.fairness_by_group([("50", True, 100.0), ("50", False, None), ("54", False, None)])
        self.assertEqual(grupos["50"], {"consultas": 2, "cobertura": 0.5, "precio_promedio": 100.0})
        self.assertEqual(grupos["54"], {"consultas": 1, "cobertura": 0.0, "precio_promedio": None})


class Latencia(unittest.TestCase):
    def test_tiempos_por_caso_suma_los_turnos(self):
        trace = CaseTrace("x", [
            Turn(1, "a", etapas=[Etapa("retrieval", 100.0)], duracion_total_ms=100.0, duracion_medida_ms=110.0),
            Turn(2, "b", etapas=[Etapa("retrieval", 7.0)], duracion_total_ms=7.0, duracion_medida_ms=9.0),
        ])
        tiempos = latency.tiempos_por_caso([trace])["x"]
        self.assertEqual(tiempos, {"total_ms": 107.0, "medido_ms": 119.0, "etapas": {"retrieval": 107.0}})

    def test_p95_solo_con_muestras_suficientes(self):
        self.assertIsNone(latency.stats([95.0, 105.0, 110.0])["p95"])
        self.assertEqual(latency.stats([float(i) for i in range(1, 101)])["p95"], 95.0)
        self.assertIsNone(latency.stats([]))

    def test_medido_es_none_si_falta_un_turno(self):
        self.assertIsNone(latency.duracion_medida(CaseTrace("x", [Turn(1, "a")])))


class Acuerdo(unittest.TestCase):
    def test_pearson_indefinido_no_es_nan(self):
        self.assertIsNone(compare.pearson([1, 1, 1, 1, 1], [0.9, 1, 0.8, 1, 1]))
        self.assertIsNone(compare.mean_abs_diff([1.0], [1.0, 2.0]))

    def test_con_pocos_casos_solo_informa_la_diferencia(self):
        par = compare.compare_scores({"faithfulness": {"ragas": [1, 0.5, 1, 0, 1], "custom": [1, 1, 1, 0, 0.5]}})
        self.assertEqual(par["faithfulness"][0]["n"], 5)
        self.assertAlmostEqual(par["faithfulness"][0]["mad"], 0.2)
        self.assertIsNone(par["faithfulness"][0]["pearson"])


if __name__ == "__main__":
    unittest.main()
