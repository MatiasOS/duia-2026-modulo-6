# Cómo cargar productos, guías y perfiles nuevos

Hay dos juegos de datos. `data/` es el set chico que usa el benchmark: no lo cambies sin actualizar `eval/fixtures/cases.json`. `data/full/` es el catálogo de instalación de 200 prendas que levanta `run.py`, y es el que se edita desde el admin. Para regenerarlo desde cero: `python -m src.infra.demo_catalog`.

Cada producto declara en `occasions` los eventos para los que sirve: una lista con `night_wedding`, `day_wedding`, `cocktail`, `office`, `outdoor`, `casual` o `formal`. Es la única fuente (ADR-0010): un producto sin `occasions` no sirve para ningún evento. Para un casamiento de noche, el asistente se queda con los productos que declaran `night_wedding`. Para otro evento, reconoce la ocasión en las palabras del usuario («casamiento de día», «cóctel», «entrevista») y se queda con los productos que la declaran.

La forma más simple es el panel **/admin** (<http://localhost:8501/admin>): tabla editable, importación CSV, imágenes y guías, con validación y reconstrucción automáticas. Lo que sigue describe el formato y el camino manual.

Todo sale de `data/`. `storage/` (la base de stock y el índice RAG) se genera a partir de esos archivos y no se edita a mano.

## El ciclo

```bash
# 1. editar data/*.json
python -m src.infra.validate          # 2. revisar: errores bloquean, avisos no
python run.py --rebuild               # 3. reconstruir stock + índice y levantar todo
#    (o solo reconstruir: python -m src.infra.build)
python -m unittest discover -s eval/tests -t .   # 4. el benchmark sigue alineado con los datos
```

`src.infra.build` corre el validador primero y no construye nada si hay errores. Si cambia algo que afecta a los casos del benchmark, actualizá `eval/fixtures/cases.json` en el mismo cambio (regla 7 de `AGENTS.md`); `eval/tests/test_fixtures.py` falla si quedan desalineados.

## Un producto (`data/catalog.json`)

Va en el grupo de su tipo: `jackets`, `shirts`, `trousers` o `shoes`:

```json
{
  "id": "SAC-0999",
  "type": "jacket",
  "name": "Saco lino negro",
  "color": "#111111",
  "color_name": "negro",
  "price": 199000,
  "stock": {"48": 1, "50": 2, "52": 0},
  "occasions": ["night_wedding", "formal"],
  "season": "summer",
  "description": "Saco de lino negro, liviano y formal, para casamiento de noche en verano. Combina con camisa clara."
}
```

| Campo | Regla |
| --- | --- |
| `id` | Único. `SAC-` para sacos, `CAM-` para camisas, `PAN-` para pantalones y `ZAP-` para zapatos, más números |
| `type` | `jacket`, `shirt`, `trousers` o `shoes`. El catálogo de instalación (`data/full/`) vende los cuatro. El set del benchmark (`data/`) solo tiene sacos y camisas: en sus casos, el pantalón y los zapatos son prendas propias del usuario |
| `price` | Entero en pesos, sin puntos: `199000` |
| `stock` | `{talle: unidades}`. Sacos, pantalones y zapatos con talle numérico (`"50"`), camisas `XS`–`XXL`. Un talle con 0 es "agotado en ese talle" |
| `season` | `summer`, `winter` o `all` (sirve todo el año; en el catálogo de instalación lo usan pantalones y zapatos) |
| `occasions` | Opcional. Lista de ocasiones para las que sirve la prenda (`night_wedding`, `day_wedding`, `cocktail`, `office`, `outdoor`, `casual`, `formal`). Sin ella, la prenda no sirve para ningún evento |
| `color_name` | Color en minúsculas y en español; es el que se compara con el color pedido |
| `description` | La ficha que indexa el RAG: describí tela, color, uso y con qué combina |

Para que los usuarios nuevos lo vean ordenado por popularidad, agregá `"SAC-0999": <unidades>` en `data/popularity.json`. Si no, cuenta como 0.

## Una guía de estilo (`data/guides.json`)

```json
{"id": "GUIA-20", "text": "Gala o black tie: smoking negro o azul noche, camisa blanca y moño; zapatos de charol."}
```

- El `id` es `GUIA-` más un número, único.
- Una guía es una regla corta, de una o dos oraciones. Cada guía se indexa entera (no hay chunking).
- **Las guías deciden la evidencia.** Si el evento del usuario no se parece lo suficiente a ninguna guía (similitud < 0,55), el asistente responde "sin evidencia". Una guía de "gala" probablemente haga que "gala" deje de ser `no_evidence` (depende de la similitud: medila). Ojo: el benchmark tiene un caso de "gala de disfraces espacial en la playa" que espera `no_evidence`, así que hay que volver a correr el benchmark.
- Para que una guía se cite por faceta, tiene que responder bien a "qué telas usar en verano/invierno" o a "colores que combinan con &lt;prenda&gt;" (`docs/RAG.md`).

## Un evento nuevo de punta a punta

Un evento nuevo es una ocasión más: no lleva columnas nuevas (ADR-0010). Para sumar, por ejemplo, un bautismo:

1. Agregar `baptism` a `OCCASIONS` en `src/infra/validate.py`, la lista única de ocasiones. Después, sumar su patrón en `OCCASION_PATTERNS` de `src/agent/rules.py` (cómo la nombra el usuario) y, si la frase del usuario puntúa bajo contra la guía, su frase en `OCCASION_PHRASE` del mismo archivo. Por último, su etiqueta en `OCCASION_LABEL` de `src/ui/pages/admin.py`; un test controla que la página ofrezca las mismas ocasiones que acepta el validador. Y su nombre en `OCCASION_NAMES` de `src/infra/representations.py`, con el que se escriben las líneas por las que se busca cada ficha (otro test controla que no falte).
2. Declararla en `occasions` de los productos que sirven, desde el admin o en `data/full/catalog.json`.
3. Escribir la guía del evento.

Si además el benchmark tiene que evaluarlo como evento propio, es un cambio de contrato: `EVENTS` en `eval/contract.py` y `docs/CONTRACT.md`, coordinado con la evaluación (regla 6), más el oráculo y un caso en `eval/fixtures/cases.json`.

## Un perfil (`data/profiles.json`)

```json
{"id": "U-5000", "purchases": 3, "colors": ["gris", "azul"], "price_range": [100000, 220000], "similar_users": 4}
```

Los colores tienen que existir en el catálogo y el rango va `[mínimo, máximo]`. El perfil aparece solo en el selector de la página.
