"""Code is written in English (AGENTS.md, hard rule 9).

A guard, not a proof: it checks identifiers, dictionary keys, JSON keys and
file names against the Spanish words this domain tends to slip into. Comments,
docstrings and emitted text are covered by the rule but not by this test.

Spanish stays where the reader needs it: documentation, the assistant's
replies and domain data (product names, guide texts, case messages). Those are
values, never names, so nothing here looks at them.
"""
import ast
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODE_DIRS = ("eval", "src")
DATA_DIRS = ("data", "eval/fixtures", "eval/judge")

SPANISH = frozenset("""
    aceptables aclarar adversario aprobado archivo argumentos bloqueantes calibracion calibrar camisa camisas
    candidato candidatos cargar caso casos catalogo cerrar chequeo citas clave cobertura combinacion combinaciones
    compras conformidad consulta contexto corrida corridas criterio criterios descripcion dobles duracion ejecutar
    ejemplo ejemplos elegir entender entrada espia esperado estacion estado etapa etapas etiquetas evaluar evento
    evidencia fallas faltantes ficha fichas fuente fuentes guia guias herramienta hibrido imprimir juez juzgar
    linea lineas medida mensaje mensajes motivo motivos nombre nota nuevo ocasion pantalon pedido perfil perfiles
    pesos popularidad precio precios pregunta preguntar prenda prendas presupuesto producto productos propias
    puntuar razon recomendacion recomendar recuperar relevancia reloj repeticion repeticiones reporte respuesta
    respuestas restriccion restricciones resultado resultados resumen revision rubrica ruta saco sacos salida
    semantica talle talles temporada texto tipo titulo turno turnos uso usuario usuarios valor ventas veredicto
    viables violaciones zapatos
""".split())


def words(name: str) -> set[str]:
    """Lowercase words of a snake_case, CamelCase or free-text name."""
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    return {w.lower() for w in re.findall(r"[^\W\d_]+", spaced)}


def spanish_in(names) -> dict[str, list[str]]:
    """Names that hold a Spanish word or a non-ASCII letter -> what was found."""
    found = {}
    for name in names:
        hits = sorted(words(name) & SPANISH) + ([] if name.isascii() else ["non-ASCII"])
        if hits:
            found[name] = hits
    return found


def python_names(tree: ast.AST) -> set[str]:
    """Identifiers and string keys of a module: what a reader would call code."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
        elif isinstance(node, ast.Dict):
            names.update(k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str))
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            names.add(node.slice.value)
    return names


def json_keys(data) -> set[str]:
    """Schema keys of a JSON document. Keys that are data ids (SAC-0388, 46) are left out."""
    keys = set()
    if isinstance(data, dict):
        for key, value in data.items():
            if not re.search(r"[\dA-Z]", key):
                keys.add(key)
            keys |= json_keys(value)
    elif isinstance(data, list):
        for item in data:
            keys |= json_keys(item)
    return keys


def files(directories, suffix: str) -> list[Path]:
    return sorted(
        p for d in directories for p in (ROOT / d).rglob(f"*{suffix}") if "__pycache__" not in p.parts
    )


class CodeIsInEnglish(unittest.TestCase):
    def test_python_identifiers_and_keys(self):
        for path in files(CODE_DIRS, ".py"):
            with self.subTest(file=str(path.relative_to(ROOT))):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                self.assertEqual(spanish_in(python_names(tree)), {})

    def test_json_keys(self):
        for path in files(DATA_DIRS, ".json"):
            with self.subTest(file=str(path.relative_to(ROOT))):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(spanish_in(json_keys(data)), {})

    def test_file_names(self):
        named = [p for d in (*CODE_DIRS, "data") for p in (ROOT / d).rglob("*") if "__pycache__" not in p.parts]
        self.assertEqual(spanish_in(p.stem for p in named), {})

    def test_the_guard_catches_spanish(self):
        tree = ast.parse("def cargar_casos(ruta):\n    return {'titulo': ruta}\n")
        self.assertEqual(set(spanish_in(python_names(tree))), {"cargar_casos", "ruta", "titulo"})
        document = json.loads('{"año": 1, "SAC-0388": {"precio": 2}}')
        self.assertEqual(set(spanish_in(json_keys(document))), {"año", "precio"})
        self.assertEqual(spanish_in(["load_cases", "RequestContext", "viable_combination"]), {})


if __name__ == "__main__":
    unittest.main()
