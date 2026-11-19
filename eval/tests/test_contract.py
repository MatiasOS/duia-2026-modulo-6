import json
import unittest

from eval import harness
from eval.contract import Assistant, CaseTrace, Producto
from eval.mock_adversario import MockAdversario
from eval.mock_assistant import MockAssistant
from eval.tests.dobles import Espia, casos, trace_del_mock


class RoundTrip(unittest.TestCase):
    def test_trace_sobrevive_a_json(self):
        for caso_id in casos():
            with self.subTest(caso=caso_id):
                trace = trace_del_mock(caso_id)
                recargado = CaseTrace.from_dict(json.loads(json.dumps(trace.to_dict())))
                self.assertEqual(recargado, trace)

    def test_from_dict_reconstruye_productos(self):
        trace = trace_del_mock("caso_tipico")
        recargado = CaseTrace.from_dict(json.loads(json.dumps(trace.to_dict())))
        productos = recargado.turnos[-1].recommendation.productos
        self.assertTrue(productos)
        self.assertTrue(all(isinstance(p, Producto) for p in productos))


class Interfaz(unittest.TestCase):
    def test_los_mocks_implementan_assistant(self):
        self.assertIsInstance(MockAssistant(), Assistant)
        self.assertIsInstance(MockAdversario(), Assistant)

    def test_cargar_assistant_rechaza_lo_que_no_implementa_el_contrato(self):
        with self.assertRaises(TypeError):
            harness.cargar_assistant("eval.contract:DECISIONES")
        with self.assertRaises(ValueError):
            harness.cargar_assistant("eval.mock_assistant")


class AntiFuga(unittest.TestCase):
    def test_el_asistente_solo_recibe_usuario_y_mensajes(self):
        for caso in casos().values():
            with self.subTest(caso=caso["id"]):
                espia = Espia()
                trace = harness.run_case(espia, caso)
                self.assertEqual(espia.usuarios, [caso["entrada"]["usuario_id"]])
                self.assertEqual(espia.mensajes, caso["entrada"]["mensajes"])
                self.assertEqual(len(trace.turnos), len(caso["entrada"]["mensajes"]))

    def test_el_harness_mide_cada_turno(self):
        trace = trace_del_mock("caso_tipico")
        self.assertTrue(all(t.duracion_medida_ms is not None and t.duracion_medida_ms >= 0 for t in trace.turnos))


if __name__ == "__main__":
    unittest.main()
