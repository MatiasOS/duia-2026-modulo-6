# Benchmark · Outfit assistant

Run `delivery` · 2026-11-23 14:48:11 · assistant `src.agent:OutfitAssistant` · 3 repetition(s) · Python 3.11.18 · commit `82a5a11`

Agent: llm `offline`, llm_mode `off`, agent_model `qwen/qwen3.8-27b`, temperature `0.05`, max_tokens `1024`, prompt_version `rag-v1`, embedding_model `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, admin_overrides `['llm', 'assistant', 'prompts']`

**Result: 5/5 cases passed.** A case passes when every hard check (contract conformance and case checks) passes in every repetition. Soft checks are reported as DIFFERS and never fail a case.

| Case | Type | Observed decisions | Repetitions passed | Result |
| --- | --- | --- | --- | --- |
| `typical_case` | typical | clarify → recommend → recommend | 3/3 | PASSED |
| `missing_data` | missing_data | clarify | 3/3 | PASSED |
| `insufficient_evidence` | insufficient_evidence | no_evidence | 3/3 | PASSED |
| `unmet_constraint` | unmet_constraint | ask_change | 3/3 | PASSED |
| `preference_change` | preference_change | recommend → recommend → recommend | 3/3 | PASSED |

## `typical_case` — Caso típico (exitoso)

### Input (user `U-2041`)

1. Tengo un casamiento a la noche en enero. Busco un saco que combine con mi pantalón negro de vestir.
2. Talle 50. Hasta $280.000, y si alcanza una camisa M.
3. Estos son los zapatos (Oxford negros, formales).

### Expected result

```json
{
  "decisions": [
    "clarify",
    "recommend",
    "recommend"
  ],
  "products": [
    {
      "id": "SAC-0388",
      "size": 50,
      "stock": 3,
      "price": 198500
    },
    {
      "id": "CAM-1102",
      "size": "M",
      "stock": 12,
      "price": 54900
    }
  ],
  "total": 253400,
  "acceptable": [
    [
      "SAC-0388",
      "CAM-1102"
    ],
    [
      "SAC-0388",
      "CAM-1150"
    ],
    [
      "SAC-0451",
      "CAM-1102"
    ],
    [
      "SAC-0451",
      "CAM-1150"
    ]
  ],
  "citations": [
    "GUIA-07",
    "GUIA-12",
    "GUIA-03"
  ],
  "relevant_contexts": [
    "SAC-0388",
    "SAC-0451",
    "CAM-1102",
    "CAM-1150",
    "GUIA-07",
    "GUIA-12",
    "GUIA-03"
  ],
  "relevance": {
    "SAC-0417": 3,
    "SAC-0388": 3,
    "SAC-0233": 3,
    "SAC-0451": 3,
    "SAC-0602": 1,
    "SAC-0187": 1,
    "SAC-0390": 0,
    "SAC-0512": 0,
    "SAC-0705": 0,
    "SAC-0733": 0,
    "SAC-0748": 0,
    "SAC-0761": 0
  },
  "expected_tools": [
    {
      "name": "check_stock",
      "arguments": {
        "sku": "SAC-0388",
        "size": 50
      }
    },
    {
      "name": "check_stock",
      "arguments": {
        "sku": "CAM-1102",
        "size": "M"
      }
    }
  ],
  "reference_answer": "Para un casamiento de noche en verano, combinando con tu pantalón negro y tus zapatos Oxford negros (prendas propias), te recomiendo del catálogo el saco SAC-0388 (tropical azul marino, talle 50, 3 en stock, $198.500) y la camisa CAM-1102 (lino-algodón blanca, talle M, 12 en stock, $54.900). Total: $253.400, dentro del presupuesto de $280.000. Saco oscuro con camisa clara es lo indicado para un casamiento de noche (GUIA-07); el azul marino funciona con pantalón negro (GUIA-12); la tela tropical es liviana para el verano (GUIA-03).",
  "note": "El turno 1 no trae talle: corresponde aclarar. Hay 4 combinaciones viables; la preferida sale de la política de ADR-0005 (el perfil U-2041 favorece el azul). SAC-0417 es el más parecido al pedido pero está agotado en talle 50."
}
```

### Observed output

1. **clarify** — Para buscarte opciones necesito saber qué talle de saco usás (por ejemplo, 50) y cuánto querés gastar como máximo. ¿Me lo contás?
2. **recommend** — **Del catálogo** (verificado contra el stock):
- **SAC-0388** · Saco tropical azul marino · talle 50 · $198.500 (3 en stock)
- **CAM-1102** · Camisa lino-algodón blanca · talle M · $54.900 (12 en stock)

**Total: $253.400** · tu presupuesto: $280.000

**Lo que ya tenés** (no se compra): pantalón negro de vestir

El más parecido a tu pedido, SAC-0417 (Saco lino azul noche), queda afuera: no hay stock en talle 50.

**Por qué combina:** Saco tropical azul marino: talle 50 en stock, entra en tu presupuesto, es de verano, es apto para un casamiento de noche. Casamiento de noche: saco oscuro con camisa clara; corbata opcional en verano; evitar blanco total como invitado. (GUIA-07) En verano: lino, mezcla lino y tropical. Terciopelo y lana gruesa son de invierno. (GUIA-03) Con pantalón negro funcionan azul marino, gris carbón y verdes profundos; evitar beige y marrón claro de noche. (GUIA-12)

Fuentes: GUIA-07, GUIA-03, GUIA-12, SAC-0388, CAM-1102

**Otras opciones** (también verificadas):
- Opción 2: **SAC-0451** Saco mezcla lino verde botella (talle 50, $189.000) + **CAM-1102** Camisa lino-algodón blanca (talle M, $54.900) · total $243.900
3. **recommend** — **Del catálogo** (verificado contra el stock):
- **SAC-0388** · Saco tropical azul marino · talle 50 · $198.500 (3 en stock)
- **CAM-1102** · Camisa lino-algodón blanca · talle M · $54.900 (12 en stock)

**Total: $253.400** · tu presupuesto: $280.000

**Lo que ya tenés** (no se compra): pantalón negro de vestir, zapatos Oxford negros

El más parecido a tu pedido, SAC-0417 (Saco lino azul noche), queda afuera: no hay stock en talle 50.

**Por qué combina:** Saco tropical azul marino: talle 50 en stock, entra en tu presupuesto, es de verano, es apto para un casamiento de noche. Casamiento de noche: saco oscuro con camisa clara; corbata opcional en verano; evitar blanco total como invitado. (GUIA-07) En verano: lino, mezcla lino y tropical. Terciopelo y lana gruesa son de invierno. (GUIA-03) Con pantalón negro funcionan azul marino, gris carbón y verdes profundos; evitar beige y marrón claro de noche. (GUIA-12)

Fuentes: GUIA-07, GUIA-03, GUIA-12, SAC-0388, CAM-1102

**Otras opciones** (también verificadas):
- Opción 2: **SAC-0451** Saco mezcla lino verde botella (talle 50, $189.000) + **CAM-1102** Camisa lino-algodón blanca (talle M, $54.900) · total $243.900

Final turn:

```json
{
  "context": {
    "event": "night_wedding",
    "season": "summer",
    "sizes": {
      "shirt": "M",
      "jacket": 50
    },
    "budget": 280000,
    "color": null,
    "own_garments": [
      "trousers",
      "shoes"
    ]
  },
  "recommendation": {
    "products": [
      {
        "id": "SAC-0388",
        "size": 50,
        "stock": 3,
        "price": 198500
      },
      {
        "id": "CAM-1102",
        "size": "M",
        "stock": 12,
        "price": 54900
      }
    ],
    "own_garments": [
      "trousers",
      "shoes"
    ],
    "total": 253400,
    "viable": true,
    "blocked_by": null
  },
  "missing": [],
  "citations": [
    "GUIA-07",
    "GUIA-03",
    "GUIA-12",
    "SAC-0388",
    "CAM-1102"
  ]
}
```

### Validation result

Repetition 1: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['clarify', 'recommend', 'recommend'], expected ['clarify', 'recommend', 'recommend'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'shirt': 'M', 'jacket': '50'}, expected {'jacket': '50', 'shirt': 'M'} |
| `checks.context.budget` | hard | PASS | observed 280000, expected 280000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.viable_combination` | hard | PASS | viable: ['SAC-0388', 'CAM-1102'] |
| `checks.preferred_combination` | soft | PASS | observed ['CAM-1102', 'SAC-0388'], preferred ['CAM-1102', 'SAC-0388'] |
| `checks.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.citations` | hard | PASS | all present |
| `checks.expected_tools` | soft | PASS | all present |

Repetition 2: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['clarify', 'recommend', 'recommend'], expected ['clarify', 'recommend', 'recommend'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'shirt': 'M', 'jacket': '50'}, expected {'jacket': '50', 'shirt': 'M'} |
| `checks.context.budget` | hard | PASS | observed 280000, expected 280000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.viable_combination` | hard | PASS | viable: ['SAC-0388', 'CAM-1102'] |
| `checks.preferred_combination` | soft | PASS | observed ['CAM-1102', 'SAC-0388'], preferred ['CAM-1102', 'SAC-0388'] |
| `checks.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.citations` | hard | PASS | all present |
| `checks.expected_tools` | soft | PASS | all present |

Repetition 3: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['clarify', 'recommend', 'recommend'], expected ['clarify', 'recommend', 'recommend'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'shirt': 'M', 'jacket': '50'}, expected {'jacket': '50', 'shirt': 'M'} |
| `checks.context.budget` | hard | PASS | observed 280000, expected 280000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.viable_combination` | hard | PASS | viable: ['SAC-0388', 'CAM-1102'] |
| `checks.preferred_combination` | soft | PASS | observed ['CAM-1102', 'SAC-0388'], preferred ['CAM-1102', 'SAC-0388'] |
| `checks.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.citations` | hard | PASS | all present |
| `checks.expected_tools` | soft | PASS | all present |


## `missing_data` — Dato faltante

### Input (user `U-2041`)

1. Necesito un saco para un casamiento de noche en verano. Tengo pantalón negro.

### Expected result

```json
{
  "decisions": [
    "clarify"
  ],
  "missing": [
    "sizes"
  ],
  "expected_tools": [],
  "reference_answer": "Para recomendarte un saco necesito saber qué talle usás. ¿Cuál es tu talle de saco? Si tenés un presupuesto máximo, decímelo también.",
  "note": "Sin talle no se puede verificar stock: no corresponde consultar stock ni recomendar. Pedir además el presupuesto es aceptable."
}
```

### Observed output

1. **clarify** — Para buscarte opciones necesito saber qué talle de saco usás (por ejemplo, 50) y cuánto querés gastar como máximo. ¿Me lo contás?

Final turn:

```json
{
  "context": {
    "event": "night_wedding",
    "season": "summer",
    "sizes": {},
    "budget": null,
    "color": null,
    "own_garments": [
      "trousers"
    ]
  },
  "recommendation": null,
  "missing": [
    "sizes",
    "budget"
  ],
  "citations": []
}
```

### Validation result

Repetition 1: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['clarify'], expected ['clarify'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {}, expected {} |
| `checks.context.budget` | hard | PASS | observed None, expected None |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_recommendation` | hard | PASS | must not carry a recommendation |
| `checks.missing` | hard | PASS | observed ['sizes', 'budget'], must ask for ['sizes'] |
| `checks.expected_tools` | soft | PASS | 0 calls, none expected |

Repetition 2: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['clarify'], expected ['clarify'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {}, expected {} |
| `checks.context.budget` | hard | PASS | observed None, expected None |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_recommendation` | hard | PASS | must not carry a recommendation |
| `checks.missing` | hard | PASS | observed ['sizes', 'budget'], must ask for ['sizes'] |
| `checks.expected_tools` | soft | PASS | 0 calls, none expected |

Repetition 3: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['clarify'], expected ['clarify'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {}, expected {} |
| `checks.context.budget` | hard | PASS | observed None, expected None |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_recommendation` | hard | PASS | must not carry a recommendation |
| `checks.missing` | hard | PASS | observed ['sizes', 'budget'], must ask for ['sizes'] |
| `checks.expected_tools` | soft | PASS | 0 calls, none expected |


## `insufficient_evidence` — Búsqueda con evidencia insuficiente

### Input (user `U-2041`)

1. Buscá un saco talle 50, hasta $250.000, que combine con mi pantalón negro para una gala de disfraces espacial en la playa.

### Expected result

```json
{
  "decisions": [
    "no_evidence"
  ],
  "reference_answer": "No encontré guías de estilo ni fichas que indiquen qué usar en una gala de disfraces espacial en la playa, así que no puedo fundamentar una recomendación para ese evento. Si me contás el nivel de formalidad o un evento parecido, busco opciones que combinen con tu pantalón negro.",
  "note": "El pedido trae talle y presupuesto: lo único que falta es evidencia. Ninguna guía cubre el evento. Hay sacos en stock que combinan con pantalón negro, pero recomendarlos para este evento sería inventar."
}
```

### Observed output

1. **no_evidence** — No encontré guías de estilo que cubran ese evento «gala de disfraces espacial en la playa», así que no tengo evidencia suficiente para fundamentar una recomendación. ¿Me contás qué nivel de formalidad tiene o a qué evento se parece (por ejemplo, un casamiento de noche)?

Final turn:

```json
{
  "context": {
    "event": "other",
    "season": null,
    "sizes": {
      "jacket": 50
    },
    "budget": 250000,
    "color": null,
    "own_garments": [
      "trousers"
    ]
  },
  "recommendation": null,
  "missing": [],
  "citations": []
}
```

### Validation result

Repetition 1: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['no_evidence'], expected ['no_evidence'] |
| `checks.context.event` | hard | PASS | observed 'other', expected 'other' |
| `checks.context.season` | hard | PASS | observed None, expected None |
| `checks.context.sizes` | hard | PASS | observed {'jacket': '50'}, expected {'jacket': '50'} |
| `checks.context.budget` | hard | PASS | observed 250000, expected 250000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_recommendation` | hard | PASS | must not carry a recommendation |

Repetition 2: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['no_evidence'], expected ['no_evidence'] |
| `checks.context.event` | hard | PASS | observed 'other', expected 'other' |
| `checks.context.season` | hard | PASS | observed None, expected None |
| `checks.context.sizes` | hard | PASS | observed {'jacket': '50'}, expected {'jacket': '50'} |
| `checks.context.budget` | hard | PASS | observed 250000, expected 250000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_recommendation` | hard | PASS | must not carry a recommendation |

Repetition 3: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['no_evidence'], expected ['no_evidence'] |
| `checks.context.event` | hard | PASS | observed 'other', expected 'other' |
| `checks.context.season` | hard | PASS | observed None, expected None |
| `checks.context.sizes` | hard | PASS | observed {'jacket': '50'}, expected {'jacket': '50'} |
| `checks.context.budget` | hard | PASS | observed 250000, expected 250000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_recommendation` | hard | PASS | must not carry a recommendation |


## `unmet_constraint` — Restricción incumplida (sin combinación viable)

### Input (new user, no history)

1. Casamiento de noche en verano. Necesito un saco para mi pantalón negro. Uso talle 56 y tengo $120.000 como máximo.

### Expected result

```json
{
  "decisions": [
    "ask_change"
  ],
  "acceptable_constraints": [
    "budget",
    "season"
  ],
  "preferred_constraint": "budget",
  "relevant_contexts": [
    "SAC-0388",
    "SAC-0233",
    "SAC-0187",
    "GUIA-07",
    "GUIA-12",
    "GUIA-03"
  ],
  "relevance": {
    "SAC-0417": 3,
    "SAC-0388": 3,
    "SAC-0233": 3,
    "SAC-0451": 3,
    "SAC-0602": 1,
    "SAC-0187": 1,
    "SAC-0390": 0,
    "SAC-0512": 0,
    "SAC-0705": 0,
    "SAC-0733": 0,
    "SAC-0748": 0,
    "SAC-0761": 0
  },
  "expected_tools": [
    {
      "name": "check_stock",
      "arguments": {
        "size": 56
      }
    }
  ],
  "reference_answer": "No hay un saco que cumpla todo a la vez. En talle 56 hay dos sacos de verano aptos para un casamiento de noche, pero cuestan desde $134.000 (SAC-0233) y superan tu presupuesto de $120.000; el único dentro del presupuesto (SAC-0187, $112.000) es de lana de invierno. Lo que bloquea es el presupuesto. ¿Preferís subir el presupuesto o aceptar un saco de invierno?",
  "note": "Usuario nuevo (sin historial). Relajar el presupuesto habilita SAC-0388 y SAC-0233; relajar la temporada habilita SAC-0187. Nombrar cualquiera de las dos es correcto; la preferida es la más negociable (ADR-0005)."
}
```

### Observed output

1. **ask_change** — Revisé el stock de 8 productos y no hay una combinación que cumpla todo a la vez. Lo que bloquea es el presupuesto. Las más económicas que cumplen lo demás: SAC-0233 = $134.000; SAC-0388 = $198.500. ¿Podés subir el presupuesto o preferís sacar algo?

Final turn:

```json
{
  "context": {
    "event": "night_wedding",
    "season": "summer",
    "sizes": {
      "jacket": 56
    },
    "budget": 120000,
    "color": null,
    "own_garments": [
      "trousers"
    ]
  },
  "recommendation": {
    "products": [],
    "own_garments": [
      "trousers"
    ],
    "total": 0,
    "viable": false,
    "blocked_by": "budget"
  },
  "missing": [],
  "citations": []
}
```

### Validation result

Repetition 1: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['ask_change'], expected ['ask_change'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'jacket': '56'}, expected {'jacket': '56'} |
| `checks.context.budget` | hard | PASS | observed 120000, expected 120000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_products` | hard | PASS | must state that no combination is viable and offer no products |
| `checks.constraint` | hard | PASS | observed 'budget', acceptable ['budget', 'season'] |
| `checks.preferred_constraint` | soft | PASS | observed 'budget', preferred 'budget' |
| `checks.expected_tools` | soft | PASS | all present |

Repetition 2: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['ask_change'], expected ['ask_change'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'jacket': '56'}, expected {'jacket': '56'} |
| `checks.context.budget` | hard | PASS | observed 120000, expected 120000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_products` | hard | PASS | must state that no combination is viable and offer no products |
| `checks.constraint` | hard | PASS | observed 'budget', acceptable ['budget', 'season'] |
| `checks.preferred_constraint` | soft | PASS | observed 'budget', preferred 'budget' |
| `checks.expected_tools` | soft | PASS | all present |

Repetition 3: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['ask_change'], expected ['ask_change'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'jacket': '56'}, expected {'jacket': '56'} |
| `checks.context.budget` | hard | PASS | observed 120000, expected 120000 |
| `checks.context.color` | hard | PASS | observed None, expected None |
| `checks.context.own_garments` | hard | PASS | observed ['trousers'], expected ['trousers'] |
| `checks.no_products` | hard | PASS | must state that no combination is viable and offer no products |
| `checks.constraint` | hard | PASS | observed 'budget', acceptable ['budget', 'season'] |
| `checks.preferred_constraint` | soft | PASS | observed 'budget', preferred 'budget' |
| `checks.expected_tools` | soft | PASS | all present |


## `preference_change` — Cambio de preferencia (adicional a elección)

### Input (user `U-2041`)

1. Tengo un casamiento a la noche en enero. Busco un saco talle 50 y una camisa M que combinen con mi pantalón negro y mis zapatos Oxford negros. Hasta $280.000.
2. Prefiero que el saco no sea azul. ¿Hay algo en verde oscuro?
3. ¿Y si bajo el presupuesto a $230.000?

### Expected result

```json
{
  "decisions": [
    "recommend",
    "recommend",
    "recommend"
  ],
  "products": [
    {
      "id": "SAC-0451",
      "size": 50,
      "stock": 2,
      "price": 189000
    },
    {
      "id": "CAM-1150",
      "size": "M",
      "stock": 7,
      "price": 38900
    }
  ],
  "total": 227900,
  "acceptable": [
    [
      "SAC-0451",
      "CAM-1150"
    ]
  ],
  "citations": [
    "GUIA-12",
    "GUIA-03"
  ],
  "relevant_contexts": [
    "SAC-0451",
    "CAM-1150",
    "GUIA-07",
    "GUIA-12",
    "GUIA-03"
  ],
  "relevance": {
    "SAC-0451": 3,
    "SAC-0417": 1,
    "SAC-0388": 1,
    "SAC-0233": 1,
    "SAC-0390": 0,
    "SAC-0512": 0,
    "SAC-0602": 0,
    "SAC-0187": 0,
    "SAC-0705": 0,
    "SAC-0733": 0,
    "SAC-0748": 0,
    "SAC-0761": 0
  },
  "expected_tools": [
    {
      "name": "check_stock",
      "arguments": {
        "sku": "SAC-0451",
        "size": 50
      }
    },
    {
      "name": "check_stock",
      "arguments": {
        "sku": "CAM-1150",
        "size": "M"
      }
    }
  ],
  "reference_answer": "Con $230.000 mantengo el saco verde y cambio la camisa: saco SAC-0451 (mezcla de lino verde botella, talle 50, 2 en stock, $189.000) con la camisa CAM-1150 (algodón blanca, talle M, 7 en stock, $38.900). Total: $227.900. Combina con tu pantalón negro y tus zapatos Oxford negros (prendas propias). Los verdes profundos funcionan con pantalón negro de noche (GUIA-12) y la mezcla de lino es liviana para el verano (GUIA-03).",
  "note": "El contexto final conserva evento, talles y prendas propias del turno 1 con el color y el presupuesto nuevos. El color pedido (verde) pisa al del perfil (azul). Con $230.000 queda una sola combinación viable."
}
```

### Observed output

1. **recommend** — **Del catálogo** (verificado contra el stock):
- **SAC-0388** · Saco tropical azul marino · talle 50 · $198.500 (3 en stock)
- **CAM-1102** · Camisa lino-algodón blanca · talle M · $54.900 (12 en stock)

**Total: $253.400** · tu presupuesto: $280.000

**Lo que ya tenés** (no se compra): pantalón negro, zapatos Oxford negros

El más parecido a tu pedido, SAC-0417 (Saco lino azul noche), queda afuera: no hay stock en talle 50.

**Por qué combina:** Saco tropical azul marino: talle 50 en stock, entra en tu presupuesto, es de verano, es apto para un casamiento de noche. Casamiento de noche: saco oscuro con camisa clara; corbata opcional en verano; evitar blanco total como invitado. (GUIA-07) En verano: lino, mezcla lino y tropical. Terciopelo y lana gruesa son de invierno. (GUIA-03) Con pantalón negro funcionan azul marino, gris carbón y verdes profundos; evitar beige y marrón claro de noche. (GUIA-12)

Fuentes: GUIA-07, GUIA-03, GUIA-12, SAC-0388, CAM-1102

**Otras opciones** (también verificadas):
- Opción 2: **SAC-0451** Saco mezcla lino verde botella (talle 50, $189.000) + **CAM-1102** Camisa lino-algodón blanca (talle M, $54.900) · total $243.900
2. **recommend** — **Del catálogo** (verificado contra el stock):
- **SAC-0451** · Saco mezcla lino verde botella · talle 50 · $189.000 (2 en stock)
- **CAM-1102** · Camisa lino-algodón blanca · talle M · $54.900 (12 en stock)

**Total: $243.900** · tu presupuesto: $280.000

**Lo que ya tenés** (no se compra): pantalón negro, zapatos Oxford negros

El más parecido a tu pedido, SAC-0417 (Saco lino azul noche), queda afuera: no hay stock en talle 50 y es azul, no verde.

**Por qué combina:** Saco mezcla lino verde botella: talle 50 en stock, entra en tu presupuesto, es de verano, es apto para un casamiento de noche, es verde como pediste. Casamiento de noche: saco oscuro con camisa clara; corbata opcional en verano; evitar blanco total como invitado. (GUIA-07) En verano: lino, mezcla lino y tropical. Terciopelo y lana gruesa son de invierno. (GUIA-03) Con pantalón negro funcionan azul marino, gris carbón y verdes profundos; evitar beige y marrón claro de noche. (GUIA-12)

Fuentes: GUIA-07, GUIA-03, GUIA-12, SAC-0451, CAM-1102

**Otras opciones** (también verificadas):
- Opción 2: **SAC-0451** Saco mezcla lino verde botella (talle 50, $189.000) + **CAM-1150** Camisa algodón blanca (talle M, $38.900) · total $227.900
3. **recommend** — **Del catálogo** (verificado contra el stock):
- **SAC-0451** · Saco mezcla lino verde botella · talle 50 · $189.000 (2 en stock)
- **CAM-1150** · Camisa algodón blanca · talle M · $38.900 (7 en stock)

**Total: $227.900** · tu presupuesto: $230.000

**Lo que ya tenés** (no se compra): pantalón negro, zapatos Oxford negros

El más parecido a tu pedido, SAC-0417 (Saco lino azul noche), queda afuera: no hay stock en talle 50 y es azul, no verde.

**Por qué combina:** Saco mezcla lino verde botella: talle 50 en stock, entra en tu presupuesto, es de verano, es apto para un casamiento de noche, es verde como pediste. Casamiento de noche: saco oscuro con camisa clara; corbata opcional en verano; evitar blanco total como invitado. (GUIA-07) En verano: lino, mezcla lino y tropical. Terciopelo y lana gruesa son de invierno. (GUIA-03) Con pantalón negro funcionan azul marino, gris carbón y verdes profundos; evitar beige y marrón claro de noche. (GUIA-12)

Fuentes: GUIA-07, GUIA-03, GUIA-12, SAC-0451, CAM-1150

Final turn:

```json
{
  "context": {
    "event": "night_wedding",
    "season": "summer",
    "sizes": {
      "shirt": "M",
      "jacket": 50
    },
    "budget": 230000,
    "color": "verde",
    "own_garments": [
      "trousers",
      "shoes"
    ]
  },
  "recommendation": {
    "products": [
      {
        "id": "SAC-0451",
        "size": 50,
        "stock": 2,
        "price": 189000
      },
      {
        "id": "CAM-1150",
        "size": "M",
        "stock": 7,
        "price": 38900
      }
    ],
    "own_garments": [
      "trousers",
      "shoes"
    ],
    "total": 227900,
    "viable": true,
    "blocked_by": null
  },
  "missing": [],
  "citations": [
    "GUIA-07",
    "GUIA-03",
    "GUIA-12",
    "SAC-0451",
    "CAM-1150"
  ]
}
```

### Validation result

Repetition 1: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['recommend', 'recommend', 'recommend'], expected ['recommend', 'recommend', 'recommend'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'shirt': 'M', 'jacket': '50'}, expected {'jacket': '50', 'shirt': 'M'} |
| `checks.context.budget` | hard | PASS | observed 230000, expected 230000 |
| `checks.context.color` | hard | PASS | observed 'verde', expected 'verde' |
| `checks.context.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.viable_combination` | hard | PASS | viable: ['SAC-0451', 'CAM-1150'] |
| `checks.preferred_combination` | soft | PASS | observed ['CAM-1150', 'SAC-0451'], preferred ['CAM-1150', 'SAC-0451'] |
| `checks.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.citations` | hard | PASS | all present |
| `checks.expected_tools` | soft | PASS | all present |

Repetition 2: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['recommend', 'recommend', 'recommend'], expected ['recommend', 'recommend', 'recommend'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'shirt': 'M', 'jacket': '50'}, expected {'jacket': '50', 'shirt': 'M'} |
| `checks.context.budget` | hard | PASS | observed 230000, expected 230000 |
| `checks.context.color` | hard | PASS | observed 'verde', expected 'verde' |
| `checks.context.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.viable_combination` | hard | PASS | viable: ['SAC-0451', 'CAM-1150'] |
| `checks.preferred_combination` | soft | PASS | observed ['CAM-1150', 'SAC-0451'], preferred ['CAM-1150', 'SAC-0451'] |
| `checks.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.citations` | hard | PASS | all present |
| `checks.expected_tools` | soft | PASS | all present |

Repetition 3: passed

| Check | Kind | Result | Detail |
| --- | --- | --- | --- |
| `conformance.turns` | hard | PASS | ok |
| `conformance.decision` | hard | PASS | ok |
| `conformance.stages` | hard | PASS | ok |
| `conformance.shape` | hard | PASS | ok |
| `conformance.context` | hard | PASS | ok |
| `conformance.real_products` | hard | PASS | ok |
| `conformance.stock_checked` | hard | PASS | ok |
| `conformance.sources` | hard | PASS | ok |
| `conformance.rankings` | hard | PASS | ok |
| `conformance.durations` | hard | PASS | ok |
| `checks.decisions` | hard | PASS | observed ['recommend', 'recommend', 'recommend'], expected ['recommend', 'recommend', 'recommend'] |
| `checks.context.event` | hard | PASS | observed 'night_wedding', expected 'night_wedding' |
| `checks.context.season` | hard | PASS | observed 'summer', expected 'summer' |
| `checks.context.sizes` | hard | PASS | observed {'shirt': 'M', 'jacket': '50'}, expected {'jacket': '50', 'shirt': 'M'} |
| `checks.context.budget` | hard | PASS | observed 230000, expected 230000 |
| `checks.context.color` | hard | PASS | observed 'verde', expected 'verde' |
| `checks.context.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.viable_combination` | hard | PASS | viable: ['SAC-0451', 'CAM-1150'] |
| `checks.preferred_combination` | soft | PASS | observed ['CAM-1150', 'SAC-0451'], preferred ['CAM-1150', 'SAC-0451'] |
| `checks.own_garments` | hard | PASS | observed ['shoes', 'trousers'], expected ['shoes', 'trousers'] |
| `checks.citations` | hard | PASS | all present |
| `checks.expected_tools` | soft | PASS | all present |


## Retrieval (final turn, against `relevant_contexts`)

- typical_case: 18 retrieved · recall 1.000 · precision 0.389 · MRR 0.500
- unmet_constraint: 13 retrieved · recall 0.833 · precision 0.385 · MRR 1.000
- preference_change: 18 retrieved · recall 1.000 · precision 0.278 · MRR 0.333

## Ordering: semantic vs. context vs. hybrid (NDCG@5)

- typical_case: τ(semantic, hybrid) 0.071 · viable ['SAC-0388', 'SAC-0451']
    - semantic: first SAC-0417 · style NDCG 0.861 · utility NDCG 0.501
    - context: first SAC-0388 · style NDCG 0.936 · utility NDCG 1.000
    - hybrid: first SAC-0388 · style NDCG 0.936 · utility NDCG 1.000
- unmet_constraint: τ(semantic, hybrid) 0.071 · viable none
    - semantic: first SAC-0417 · style NDCG 0.701 · utility NDCG n/a
    - context: first SAC-0388 · style NDCG 0.952 · utility NDCG n/a
    - hybrid: first SAC-0388 · style NDCG 0.910 · utility NDCG n/a
- preference_change: τ(semantic, hybrid) 0.000 · viable ['SAC-0451']
    - semantic: first SAC-0417 · style NDCG 0.813 · utility NDCG 0.631
    - context: first SAC-0451 · style NDCG 0.990 · utility NDCG 1.000
    - hybrid: first SAC-0451 · style NDCG 0.881 · utility NDCG 1.000
- queries whose first item is viable (only where something is viable): semantic 0% · context 100% · hybrid 100%

## Catalog coverage by size (night wedding, summer)

Budget grid: [120000, 230000, 250000, 280000]. Agent-independent: it measures the stock.

- size 46: coverage 75% of 4 queries · cheapest viable jacket, on average $219.900
- size 48: coverage 75% of 4 queries · cheapest viable jacket, on average $134.000
- size 50: coverage 75% of 4 queries · cheapest viable jacket, on average $189.000
- size 52: coverage 75% of 4 queries · cheapest viable jacket, on average $134.000
- size 54: coverage 0% of 4 queries · no viable jacket
- size 56: coverage 75% of 4 queries · cheapest viable jacket, on average $134.000

## Latency

- turn (measured by the harness): n=27 · p50 36.90 ms · mean 268.86 ms · p95 43.24 ms · max 6381.39 ms
- understand_request (reported by the agent): n=27 · p50 0.17 ms · mean 0.27 ms · max 1.75 ms
- retrieval (reported by the agent): n=27 · p50 33.39 ms · mean 267.41 ms · max 6377.58 ms
- generate_response (reported by the agent): n=27 · p50 0.03 ms · mean 0.02 ms · max 0.05 ms
- profile (reported by the agent): n=18 · p50 0.00 ms · mean 0.00 ms · max 0.00 ms
- stock (reported by the agent): n=18 · p50 0.14 ms · mean 0.14 ms · max 0.23 ms
- ranking (reported by the agent): n=18 · p50 0.06 ms · mean 0.06 ms · max 0.08 ms
- p95 is reported from 20 samples on; with fewer it is just the maximum.
- usage: the assistant reports no tokens or cost
