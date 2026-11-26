"""Our own labeled queries to check the retriever and calibrate the evidence threshold.

Written by hand from ``data/`` (one correct source per query) for this check. They
are NOT the benchmark cases: ``eval/fixtures/`` is the evaluation's ground truth and
nothing in ``src/`` reads it, so the events below were chosen without looking at it.

The corpus has 25 documents, so the numbers they produce indicate an order of
magnitude, not a distribution (the Chroma notebook says the same of its Recall@3).
"""
from __future__ import annotations

GUIDE_QUERIES = [
    ("¿Qué me pongo para un casamiento de noche?", "GUIA-07"),
    ("Voy de invitado a una boda nocturna, ¿saco claro u oscuro?", "GUIA-07"),
    ("¿Qué colores van bien con un pantalón negro?", "GUIA-12"),
    ("Tengo un pantalón negro, ¿de qué color compro el saco?", "GUIA-12"),
    ("¿Qué telas conviene usar en verano?", "GUIA-03"),
    ("Hace mucho calor, ¿lino o lana?", "GUIA-03"),
    ("Tengo una entrevista de trabajo, ¿cómo me visto?", "GUIA-01"),
    ("Voy a un evento al aire libre de día, ¿qué colores uso?", "GUIA-05"),
    ("¿Qué me conviene vestir en invierno?", "GUIA-09"),
    ("Salgo después del trabajo, algo informal pero cuidado", "GUIA-15"),
    ("Cóctel después de la oficina: ¿saco con o sin corbata?", "GUIA-15"),
    ("Quiero ir cómodo un sábado, ¿qué camisa uso?", "GUIA-18"),
]
"""(query, id of the correct guide). The guides are searched with ``kind="guide"``."""

SHEET_QUERIES = [
    ("saco de terciopelo para invierno", "SAC-0602", "jacket"),
    ("saco de lana gris oscuro abrigado", "SAC-0187", "jacket"),
    ("blazer fresco y claro para un evento de día", "SAC-0705", "jacket"),
    ("algo abrigado y rústico para ir a la oficina en invierno", "SAC-0733", "jacket"),
    ("saco de pana informal para el fin de semana", "SAC-0761", "jacket"),
    ("saco sport sin estructura para after office", "SAC-0748", "jacket"),
    ("saco tropical azul marino liviano", "SAC-0388", "jacket"),
    ("camisa de franela a cuadros", "CAM-1225", "shirt"),
    ("camisa con estampa tropical para la playa", "CAM-1210", "shirt"),
    ("camisa de manga corta para la oficina en verano", "CAM-1240", "shirt"),
]
"""(query, id of the correct sheet, garment type).

The sheets are searched with ``kind="sheet"`` and the garment as a filter, which is how the
retriever searches them.
"""

COVERED_EVENTS = [
    "casamiento de noche",
    "boda de noche",
    "entrevista de trabajo",
    "evento de día al aire libre",
    "salida casual de fin de semana",
]
"""Events the guides clearly cover, to place the evidence threshold.

The event alone is searched among the guides: see evidence.py.
"""
UNCOVERED_EVENTS = [
    "funeral",
    "fiesta de egresados en un salón",
    "recital de rock",
    "partido de fútbol con amigos",
    "excursión de trekking en la montaña",
    "bautismo en una iglesia",
    "carrera de maratón",
]
"""Events the guides clearly do not cover, to place the evidence threshold."""

BORDERLINE_EVENTS = [
    ("cóctel después de la oficina", "covered"),
    ("cóctel o after office", "covered"),
    ("casamiento de día en el campo", "uncovered"),
    ("boda civil por la mañana", "uncovered"),
    ("cena de trabajo formal", "uncovered"),
]
"""Events where the similarity misleads: (phrase, what is true of the corpus).

They are measured and reported in docs/RAG.md, not asserted, because no threshold gets them all.
"cóctel después de la oficina" is covered by GUIA-15, but the short phrase lands on GUIA-01;
"casamiento de día en el campo" is not covered, but scores high against GUIA-07 (night wedding).
"""
