# data/ — seed determinista

Datos de demostración del TP. **Son sintéticos**: se escribieron a mano para la prueba de concepto y no provienen de ninguna tienda ni de usuarios reales. El seed está versionado para que la evaluación sea reproducible (ADR-0003).

| Archivo | Qué contiene | Quién lo usa |
| --- | --- | --- |
| `catalog.json` | 17 productos (12 sacos, 5 camisas): id, nombre, color, precio, stock por talle, ocasiones (`occasions`: las aptas para casamiento de noche declaran `night_wedding`), temporada y descripción | corpus RAG (la `description` es la ficha) y base estructurada de stock y precio |
| `guides.json` | 8 guías de estilo | corpus RAG |
| `profiles.json` | 2 perfiles de usuario (colores habituales, rango de precio) y las prendas propias que muestra el prototipo de UI | etapa `profile` |
| `popularity.json` | unidades vendidas por producto en 90 días | etapa `profile` cuando el usuario es nuevo |

## Procedencia

- Los 8 sacos, 2 camisas, 3 guías y el perfil `U-2041` originales salen del prototipo de UI (`PROTOTYPE-vestuario-fiesta-ui.standalone.html`).
- La popularidad de esos productos sale del puntaje `pop` del mismo prototipo, pasado a unidades.
- Se agregaron 4 sacos, 3 camisas y 5 guías como **distractores**: ninguno es viable ni pertinente para un casamiento de noche en verano. Hacen que las métricas de recuperación puedan distinguir un buen retriever de uno malo sin cambiar el resultado esperado de ningún caso.
- El perfil `U-3187` se agregó para poder verificar que la personalización cambia la elección.

## Qué no hay

- Datos de co-compra entre usuarios: `similar_users` es solo un número. El filtrado colaborativo no se puede implementar sin ampliarlo.
- Otras ocasiones: el seed solo declara `night_wedding`. El catálogo de instalación (`data/full/`) declara las siete (ADR-0010).
- Talle 54 en sacos aptos de verano, y camisas aptas en talles distintos de M.

## Al modificar

Un cambio acá va junto con los esperados de `eval/fixtures/cases.json`. `eval/tests/test_fixtures.py` cruza ambos contra el oráculo y falla si quedan desalineados.
