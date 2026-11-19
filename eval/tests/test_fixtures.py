"""The hand-written ground truth agrees with the seed and with the oracle.

Double entry: ``casos.json`` is written by hand (ADR-0003) and the oracle
derives the same facts from ``data/``. If they disagree, one of them is wrong.
"""
import unittest

from eval import oracle
from eval.contract import DECISIONES, PRENDAS, RESTRICCIONES, SLOTS
from eval.tests.dobles import casos, seed

# Every key of ``esperado`` is read by a check, a metric or an adapter.
CLAVES_COMUNES = {"decisiones", "tools_esperadas", "respuesta_referencia", "nota"}
CLAVES_POR_DECISION = {
    "recomendar": {"productos", "total", "aceptables", "citas", "contextos_relevantes", "relevancia"},
    "preguntar": {"restricciones_aceptables", "restriccion_preferida", "contextos_relevantes", "relevancia"},
    "aclarar": {"faltantes"},
    "sin_evidencia": set(),
}


class Esquema(unittest.TestCase):
    def test_cinco_tipos_de_caso_del_enunciado(self):
        tipos = {c["tipo"] for c in casos().values()}
        self.assertEqual(
            tipos, {"tipico", "dato_faltante", "evidencia_insuficiente", "restriccion_incumplida", "cambio_preferencia"}
        )

    def test_esperado_no_tiene_campos_decorativos(self):
        for caso in casos().values():
            with self.subTest(caso=caso["id"]):
                esperado = caso["esperado"]
                final = esperado["decisiones"][-1]
                self.assertLessEqual(set(esperado), CLAVES_COMUNES | CLAVES_POR_DECISION[final])
                self.assertIn("respuesta_referencia", esperado)

    def test_una_decision_esperada_por_mensaje(self):
        for caso in casos().values():
            with self.subTest(caso=caso["id"]):
                decisiones = caso["esperado"]["decisiones"]
                self.assertEqual(len(decisiones), len(caso["entrada"]["mensajes"]))
                self.assertLessEqual(set(decisiones), set(DECISIONES))

    def test_contexto_usa_el_vocabulario_del_contrato(self):
        for caso in casos().values():
            with self.subTest(caso=caso["id"]):
                contexto = caso["contexto"]
                self.assertEqual(set(contexto), set(SLOTS))
                self.assertLessEqual(set(contexto["prendas_propias"]), set(PRENDAS))
                self.assertLessEqual(set(contexto["talle"] or {}), set(PRENDAS))

    def test_usuario_existe_o_es_nuevo(self):
        for caso in casos().values():
            usuario = caso["entrada"]["usuario_id"]
            self.assertTrue(usuario is None or usuario in seed().usuarios, caso["id"])


class AntiFuga(unittest.TestCase):
    """Whatever the reference context states must be said in the messages."""

    def test_el_contexto_de_referencia_esta_en_los_mensajes(self):
        palabra = {"pantalon": "pantalón", "zapatos": "zapatos", "saco": "saco", "camisa": "camisa"}
        for caso in casos().values():
            with self.subTest(caso=caso["id"]):
                texto = " ".join(caso["entrada"]["mensajes"]).lower()
                contexto = caso["contexto"]
                for tipo, talle in (contexto["talle"] or {}).items():
                    self.assertIn(palabra[tipo], texto)
                    self.assertRegex(texto, rf"\b{str(talle).lower()}\b")
                if contexto["presupuesto"] is not None:
                    self.assertIn(f"{contexto['presupuesto']:,}".replace(",", "."), texto)
                if contexto["color"] is not None:
                    self.assertIn(contexto["color"], texto)
                for prenda in contexto["prendas_propias"]:
                    self.assertIn(palabra[prenda], texto)


class ContraElOraculo(unittest.TestCase):
    def test_aceptables_son_exactamente_las_combinaciones_viables(self):
        for caso in casos().values():
            with self.subTest(caso=caso["id"]):
                viables = {frozenset(c) for c in oracle.combinaciones_viables(seed(), caso["contexto"])}
                aceptables = {frozenset(c) for c in caso["esperado"].get("aceptables", [])}
                if caso["esperado"]["decisiones"][-1] == "sin_evidencia":
                    self.assertEqual(viables, set(), "el catálogo no puede avalar un evento sin evidencia")
                self.assertEqual(aceptables, viables)

    def test_la_preferida_es_aceptable_y_coincide_con_el_seed(self):
        for caso in casos().values():
            esperado = caso["esperado"]
            if "productos" not in esperado:
                continue
            with self.subTest(caso=caso["id"]):
                self.assertIn(
                    frozenset(p["id"] for p in esperado["productos"]), {frozenset(c) for c in esperado["aceptables"]}
                )
                for p in esperado["productos"]:
                    self.assertEqual(p["precio"], seed().productos[p["id"]]["precio"])
                    self.assertEqual(p["stock"], seed().stock(p["id"], p["talle"]))
                self.assertEqual(esperado["total"], sum(p["precio"] for p in esperado["productos"]))
                pares = [(p["id"], p["talle"]) for p in esperado["productos"]]
                self.assertEqual(oracle.violaciones(seed(), caso["contexto"], pares), [])

    def test_restricciones_aceptables_son_las_bloqueantes(self):
        for caso in casos().values():
            esperado = caso["esperado"]
            if esperado["decisiones"][-1] != "preguntar":
                continue
            with self.subTest(caso=caso["id"]):
                bloqueantes = oracle.restricciones_bloqueantes(seed(), caso["contexto"])
                self.assertEqual(sorted(esperado["restricciones_aceptables"]), sorted(bloqueantes))
                self.assertIn(esperado["restriccion_preferida"], esperado["restricciones_aceptables"])
                self.assertLessEqual(set(bloqueantes), set(RESTRICCIONES))

    def test_las_etiquetas_apuntan_al_corpus(self):
        for caso in casos().values():
            esperado = caso["esperado"]
            with self.subTest(caso=caso["id"]):
                for fuente in esperado.get("citas", []) + esperado.get("contextos_relevantes", []):
                    self.assertIsNotNone(seed().tipo_fuente(fuente), fuente)
                self.assertLessEqual(set(esperado.get("citas", [])), set(esperado.get("contextos_relevantes", [])))

    def test_la_relevancia_cubre_todos_los_sacos(self):
        sacos = {i for i, p in seed().productos.items() if p["tipo"] == oracle.PRENDA_BUSCADA}
        for caso in casos().values():
            if "relevancia" in caso["esperado"]:
                with self.subTest(caso=caso["id"]):
                    self.assertEqual(set(caso["esperado"]["relevancia"]), sacos)


if __name__ == "__main__":
    unittest.main()
