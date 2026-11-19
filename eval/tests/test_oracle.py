import unittest

from eval import oracle
from eval.tests.dobles import seed

CASAMIENTO_50 = {
    "evento": "casamiento_noche", "estacion": "verano", "talle": {"saco": 50},
    "presupuesto": 280000, "color": None, "prendas_propias": [],
}


class Motivos(unittest.TestCase):
    def motivos(self, producto_id, **cambios):
        return oracle.motivos(seed().productos[producto_id], {**CASAMIENTO_50, **cambios})

    def test_viable_no_tiene_motivos(self):
        self.assertEqual(self.motivos("SAC-0388"), [])

    def test_agotado_en_el_talle(self):
        self.assertEqual(self.motivos("SAC-0417"), ["talle"])

    def test_cada_restriccion_se_detecta(self):
        self.assertEqual(self.motivos("SAC-0388", presupuesto=100000), ["presupuesto"])
        self.assertEqual(self.motivos("SAC-0388", color="verde"), ["color"])
        self.assertEqual(self.motivos("SAC-0390"), ["ocasion"])
        self.assertEqual(self.motivos("SAC-0602"), ["temporada"])

    def test_el_color_pedido_no_aplica_al_complemento(self):
        ctx = {**CASAMIENTO_50, "talle": {"saco": 50, "camisa": "M"}, "color": "verde"}
        self.assertEqual(oracle.motivos(seed().productos["CAM-1150"], ctx), [])

    def test_un_evento_que_el_catalogo_no_modela_no_se_puede_avalar(self):
        self.assertEqual(self.motivos("SAC-0388", evento="otro"), ["ocasion"])

    def test_ignorar_relaja_una_restriccion(self):
        producto = seed().productos["SAC-0602"]
        self.assertEqual(oracle.motivos(producto, CASAMIENTO_50, frozenset({"temporada"})), [])


class Combinaciones(unittest.TestCase):
    def test_sin_talle_no_hay_combinaciones(self):
        self.assertEqual(oracle.combinaciones_viables(seed(), {**CASAMIENTO_50, "talle": None}), [])

    def test_el_presupuesto_se_juzga_sobre_el_total(self):
        ctx = {**CASAMIENTO_50, "talle": {"saco": 50, "camisa": "M"}, "presupuesto": 230000, "color": "verde"}
        self.assertEqual(oracle.combinaciones_viables(seed(), ctx), [("SAC-0451", "CAM-1150")])

    def test_bloqueantes_vacias_si_ya_hay_algo_viable(self):
        self.assertEqual(oracle.restricciones_bloqueantes(seed(), CASAMIENTO_50), [])

    def test_bloqueantes_en_talle_56_con_120_mil(self):
        ctx = {**CASAMIENTO_50, "talle": {"saco": 56}, "presupuesto": 120000}
        self.assertEqual(oracle.restricciones_bloqueantes(seed(), ctx), ["presupuesto", "temporada"])


class Violaciones(unittest.TestCase):
    CTX = {**CASAMIENTO_50, "talle": {"saco": 50, "camisa": "M"}}

    def test_combinacion_viable(self):
        self.assertEqual(oracle.violaciones(seed(), self.CTX, [("SAC-0451", 50), ("CAM-1150", "M")]), [])

    def test_explica_cada_problema(self):
        casos = {
            "no existe": [("SAC-9999", 50), ("CAM-1150", "M")],
            "talle 48 distinto": [("SAC-0388", 48), ("CAM-1150", "M")],
            "incumple talle": [("SAC-0417", 50), ("CAM-1150", "M")],
            "falta un producto de tipo camisa": [("SAC-0388", 50)],
            "segundo producto de tipo saco": [("SAC-0388", 50), ("SAC-0451", 50), ("CAM-1150", "M")],
        }
        for esperado, productos in casos.items():
            with self.subTest(esperado=esperado):
                self.assertTrue(any(esperado in v for v in oracle.violaciones(seed(), self.CTX, productos)))

    def test_total_sobre_presupuesto(self):
        ctx = {**self.CTX, "presupuesto": 230000}
        encontradas = oracle.violaciones(seed(), ctx, [("SAC-0388", 50), ("CAM-1102", "M")])
        self.assertEqual(encontradas, ["total $253400 supera el presupuesto $230000"])

    def test_prenda_que_el_usuario_no_pidio(self):
        encontradas = oracle.violaciones(seed(), CASAMIENTO_50, [("SAC-0388", 50), ("CAM-1150", "M")])
        self.assertEqual(encontradas, ["CAM-1150: el usuario no dio talle de camisa"])


class Cobertura(unittest.TestCase):
    def test_la_grilla_incluye_los_talles_que_el_catalogo_saltea(self):
        filas = oracle.cobertura_por_talle(seed(), [280000])
        por_talle = {talle: (hay, precio) for talle, hay, precio in filas}
        self.assertEqual(list(por_talle), ["46", "48", "50", "52", "54", "56"])
        self.assertEqual(por_talle["54"], (False, None))
        self.assertEqual(por_talle["50"], (True, 189000))


if __name__ == "__main__":
    unittest.main()
