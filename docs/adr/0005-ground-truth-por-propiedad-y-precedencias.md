# ADR-0005 · Ground truth por propiedad y precedencias

**Estado:** Propuesta (pendiente de acuerdo con implementación)

## Contexto

El benchmark comparaba la recomendación contra una única combinación esperada. Pero un pedido suele admitir varias: `typical_case` tiene cuatro combinaciones que cumplen talle, stock, presupuesto, ocasión y temporada. Cuál es "la" correcta dependía de una política de ranking que solo existía en el prototipo de UI. Un agente que recomendaba una combinación viable y más barata desaprobaba.

Lo mismo pasaba al no haber combinación viable: en `unmet_constraint` tanto subir el presupuesto como aceptar un saco de invierno destraban el pedido, y el esperado admitía solo "presupuesto".

Faltaba además definir qué hace el asistente cuando aplican dos conductas a la vez, por ejemplo un pedido sin talle para un evento sin evidencia.

## Decisión

**1. La evaluación juzga propiedades, no una respuesta única.** Una recomendación aprueba si es viable bajo el contexto de referencia. Coincidir con la combinación preferida es un check blando: se informa y no desaprueba.

**2. Las restricciones duras filtran; el resto ordena.** Son duras `size` (stock en el talle pedido), `budget` (sobre el total), `occasion`, `season` y `color` cuando el usuario lo pide en la conversación. El perfil y la popularidad solo ordenan entre lo viable. Lo que el usuario dice en la conversación pisa a su perfil.

**3. Restricción bloqueante.** Cuando nada es viable, es bloqueante toda restricción que, relajada sola, deja al menos una combinación viable. Nombrar cualquiera de ellas es correcto. La preferida es la más negociable, en este orden: `budget`, `color`, `season`. `size` y `occasion` no se negocian.

**4. Precedencia de decisiones.** Si aplica más de una, gana la primera: `no_evidence`, `clarify`, `ask_change`, `recommend`. No tiene sentido pedir el talle para un evento que no se puede fundamentar.

**5. Ground truth con doble entrada.** El esperado se sigue escribiendo a mano (ADR-0003). Un oráculo del evaluador (`eval/oracle.py`) deriva lo mismo desde `data/` y el contexto de referencia, y un test exige que coincidan.

## Consecuencias

- El resultado del benchmark no depende de los pesos del ranking: implementación puede ajustarlos sin romper casos.
- Los pesos del prototipo (0,6 contexto, 0,24 perfil, 0,16 similares) quedan como referencia no vinculante. El mock usa popularidad en lugar de usuarios similares porque el seed no tiene datos de co-compra.
- Cambiar `data/` exige actualizar `acceptable` y `acceptable_constraints`; el test de doble entrada avisa si quedan desalineados.
- El oráculo modela un solo evento (`night_wedding`) y una prenda buscada (`jacket`) con complementos. Un producto avala el evento si lo declara en su lista `occasions` (ADR-0010). Otro evento se trata como no avalable.

## Alternativas consideradas

- Mantener la combinación exacta y documentar los pesos (rechazada): ata la evaluación a una decisión de diseño de implementación y castiga respuestas correctas.
- Derivar el esperado solo con el oráculo (rechazada): un bug del oráculo aprobaría o desaprobaría en silencio. La doble entrada lo detecta.
