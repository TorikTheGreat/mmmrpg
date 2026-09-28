# Revisión de legibilidad y genericidad — 2026-09-27

Paso 1 de la pasada acordada con Marco: revisión de TODO el código, sin tocar
nada, con las guidelines acordadas (estructura antes que comentarios; un
docstring por módulo; comentarios de porqué; nombres antes que comentarios;
funciones cortas; coherencia; ~40% de documentación como referencia, no meta;
inglés en el código; motor genérico). Cuatro revisores: mecánicas del motor,
núcleo de datos, host/radio/scripts/UI, y transversal (genericidad,
duplicación, mapa para recién llegados).

Tres grupos: **A** decisiones de Marco, **B** errores encontrados, **C**
limpieza (preserva comportamiento). Se borra al terminar el paso 2, como
`playtest_notas.md`.

---

## A. Decisiones de Marco

**Todas decididas el 2026-09-27 (registradas en DESIGN.md §8 y en la regla
de solvencia):** A1 paquete `host/` + prueba de frontera; A2 infraestructura en
inglés (incluidos los flags del motor y `hitos.`), objetos generales a diseñar
con cuidado después, reglas de la casa se quedan, bloque 3 sí; A3 retirar
todo; A4 tú; A5 `calibrate` solo aconseja; A6 cortar en 0 + flag `debtor`.

### A1. Estructura: el motor no es independiente de la radio
README, contributing y DESIGN dicen que el motor es independiente del
transporte, pero `engine/` importa `transport/` en 4 módulos, y
`engine/mesh_host.py` (el host, que abre la radio) vive dentro del motor.
Propuesta: paquete **`host/`** entre motor y transporte, con
`host/session.py` (HostSession, reconexión, blocklist), `host/channel_plan.py`
(qué canal tiene cada radio: hoy calculado en **9 lugares**, 3 que ya no
coinciden), `host/live_provisioning.py` y el CLI. `Message` pasa al motor;
el loader recibe el número de frecuencias como dato. Costo: cambia
`python -m engine.mesh_host` en la documentación.

### A2. Motor genérico (lo que hoy fija el motor)
Ya conocidos: registro de objetos = la tienda única; no hay `take_items`;
tipos de equipo fijos (`arma`). Nuevos:
- Los objetos usables solo pueden curar (`heal`); el botín de criaturas es
  solo oro; los robos de patrulla solo toman oro. Propuesta común: que
  usar un objeto, el botín y los robos usen el mismo vocabulario de efectos
  que las opciones de diálogo.
- La moneda se llama «Oro» en el motor (capa de idioma), no en la campaña.
- Las 7 estadísticas del personaje y las de criaturas son un conjunto cerrado.
- Matemática de combate fija (daño plano, sin dados); base 50 de las tiradas
  enfrentadas (sigilo, parlamento). Documentadas como regla de la casa.
- Los namespaces de flags del motor (`vencio.`, `visto_por.`, `abandono.`,
  `atrapado.`, `hito.`) están en español, sueltos en 6 módulos. Juntarlos en
  constantes es limpieza; si una campaña/idioma puede renombrarlos, diseño.
- `abandono.<id>` es común a misiones y aventuras: una misión y una aventura
  con el mismo id se pisan.
- Reglas impuestas a toda campaña: `found_when` obligatorio (y no evaluado);
  los orígenes no pueden unir a una facción; el id de facción `none` está
  reservado sin que el loader lo impida; el orden de los orígenes es
  alfabético.
- Deliberados (no tocar): presupuesto de 7 canales, una aventura a la vez,
  «9) Terminar» y tope de 8 opciones, `turn_limit`, recordatorios de turno.

### A3. Qué retirar
- `transport/client.py` (subconjunto de `ui/jugador --radio`, con código
  copiado) y el REPL de `python -m transport` (lo reemplazan `cabina --sim` /
  `jugador --sim`).
- `scripts/rf_playtest.py` (anterior a HostSession; su bucle propio no corre
  los temporizadores de escena ni guarda): portarlo al arnés común o retirarlo.
- `content/poc_adventure.toml` (no se carga) y `sandbox.ipynb`.
- `LEGACY_NAMES` y la heurística `cuervo1` en `setup_channels.py`
  (historia de las radios del banco).

### A4. Idioma
- Mensajes para el operador: el host mezcla español («radio perdida») e
  inglés. ¿Uno solo?
- Módulos e identificadores en español en `ui/` (`cabina`, `jugador`,
  `Cabina`, `estado_lines`…); los textos que ve el jugador pueden quedar en
  español, pero ¿las interfaces usan la capa `vocab`?
- Voseo/tuteo en `ui/jugador.py` y `ui/links.py` (la misma pregunta que la
  guía del jugador).

### A6. Oro en negativo fuera de los diálogos
La regla de solvencia exime a propósito la creación y las recompensas de
misión (no son reintentos del jugador); `[abandon]` no está mencionado. Pero
no está dicho qué pasa si una de esas QUITA oro de más: hoy el saldo queda
negativo. ¿Se corta en cero, o se permite deber?

### A5. Potencia
`scripts/calibrate.py --apply` escribe `tx_power` directo a la radio: una
segunda fuente de verdad frente a `radio.toml`. Propuesta: que sugiera o
edite `radio.toml` y deje escribir a `setup_channels`.

---

## B. Errores encontrados (arreglar con prueba, aparte de la limpieza)

**Estado (2026-09-27): hechos 1, 2, 3, 5, 6, 7, 8 y 10, cada uno con su
prueba (724 en verde).** El 10 resultó mayor: `pip install -e .` no
funcionaba en absoluto (setuptools no adivina paquetes en una raíz con
tantas carpetas); ahora `pyproject.toml` los nombra y tiene el extra `dev`.
El 4 pasó a decisiones (A6): tu regla de solvencia exime a propósito la
creación y las recompensas de misión. El 9 no se toca: requiere más de una
aventura a la vez, que el diseño descarta.

1. Una condición de arista escrita como texto (`conditions = "flag.x"`)
   se parte en letras: la arista nunca se dispara y nadie avisa
   (`loader.py:629`; también `locations` en 388 y 643).
2. El simulador (`engine/play.py`) y `rf_playtest.py` nunca corren
   `tick_scenes`: la voz de una escena pública nunca expira ahí. Un solo
   `dispatch.tick()` lo evita.
3. Restaurar una creación a medias con `flags`/`items`/`backstory` como
   texto los parte en letras (`store.py:379-382`).
4. La regla de solvencia solo corre en diálogos: completar una misión,
   `[abandon]` y la creación pueden dejar el oro en negativo (ningún
   contenido actual lo provoca).
5. La cabina con radio real no muestra los avisos de contenido, las notas
   de restauración ni el chequeo de `radio.toml`; los `print()` del host
   se los traga la interfaz.
6. `MeshtasticTransport.close()` no se desuscribe de pubsub: cada
   reconexión deja un suscriptor muerto.
7. Las palabras clave se comparan con `.lower()` y no con la normalización
   de nombres: «misión» con tilde falla.
8. `DM_CHANNEL` dice ser legado, pero el anuncio de identidad transmite por él.
9. (Teórico) Con más de una aventura corriendo, el parlamento podría usar el
   de otra aventura; hoy `max_running = 1`.
10. `docs/contributing.md` indica `pip install -e ".[dev]"`, pero no existe
    el extra `dev`.

---

## Fases del paso 2

- **Fase 1 (hecha, 2026-09-27):** paquete `host/` (settings, channel_plan,
  radio, live_provisioning, session, play, `__main__`); `Message` y el
  presupuesto de canales pasan al motor; `tests/test_architecture.py` vigila
  las capas; retirados `transport/client.py`, el REPL de `python -m
  transport`, `rf_playtest.py`, `poc_adventure.toml` y `sandbox.ipynb`.
  Pendiente: `LEGACY_NAMES`, cuando las radios se reaprovisionen.
- **Fase 2 (hecha, 2026-09-27):** `engine/vocab.py` elige el idioma
  (`[campaign] language`, "es" por defecto) en vez de importar `vocab_es` en
  15 módulos; `ui/cabina.py` -> `ui/gm_cockpit.py` y `ui/jugador.py` ->
  `ui/player_client.py`, con identificadores en inglés y TODO su texto visible
  (también la cabina del GM, decisión de Marco) en la capa de idioma; los
  ejemplos de los formularios salen de la campaña; mensajes del host en
  inglés; flags del motor en inglés (`engine/reserved_flags.py`: defeated.,
  seen_by., abandoned., trapped., milestone., y el verbo milestones.), con
  migración de saves 4 -> 5 y el contenido demo actualizado.
- **Fase 3 (hecha, 2026-09-27):** `found_when` se evalúa al fundar (si la
  cadena no está completa, el fundador oye «Todavía no es tiempo…»); los
  orígenes pueden unir a una facción (y reciben las llaves de sus
  asentamientos), no dejarla; `[origin] order` ordena la lista; el loader
  rechaza misión y aventura con el mismo id (la facción `none` ya se
  rechazaba); `settle_debt`: oro cortado en 0 + flag `debtor` + «quedas
  debiendo N» en misiones, `[abandon]` y creación; `calibrate.py` solo
  aconseja (`--apply` retirado).
- **Fase 4 (hecha, 2026-09-27):** plan de canales único
  (`host/channel_plan.player_layout`/`player_rooms`); el loader rechaza más de
  3 salas de mundo; `retry_through_reboot` + `Backoff` + `ProvisionState`;
  `engine/conditions.py`; `engine/grants.py` (y `Quest.complete` es un bloque
  del vocabulario de opciones); `engine/movement.py` + `combat.fight_of`;
  `engine/loader/` como paquete (fields, interactions, stances, campaign,
  adventures, people, quests, validate, hygiene); `scripts/rf_bench.py` con
  modo `--sim` (los cuatro escenarios pasan sin radios, y hay prueba);
  `tools/dialogue_graph.py` usa los loaders públicos y muestra los parlamentos.
- **Fase 5 (hecha, 2026-09-27), en cuatro tandas:** mecánicas del motor
  (funciones largas partidas, constantes con nombre, tirada enfrentada y
  posturas únicas, compra en `items.py`, textos a `vocab_es`); núcleo de datos
  (`store.py` -> `saves.py`, `restore(data, content)`, modelo reordenado,
  loader con funciones cortas y un solo chequeo de nombres de radio, valores
  por defecto en un lugar); host/transporte/ui/scripts (bucle del host por
  responsabilidades, contrato `Transport` declarado, nombres `*_SLOTS`,
  `ui/widgets.py`); pruebas por tema (801 antes y después), helpers comunes,
  `tools/content_explorer.py`, índice de módulos en `contributing.md`, guía
  del jugador en tú. Documentación: 30.9% -> 33.8% (referencia 40%, no meta).

## C. Limpieza (preserva comportamiento)

### C1. Estructura (lo que más ayuda a un recién llegado)
- **`loader.py` (1.497 líneas) → paquete**: lectura de TOML / parseo por tipo
  / validación / avisos de higiene (hoy mezclados y desordenados).
- **`engine/movement.py`**: moverse (compuertas de jaula y combate, anuncios
  de salida/llegada, sigilo, entrar a la pelea, `mirar`) está escrito 6 veces.
- **Arnés común para los `rf_*`**: ~1.000 líneas copiadas; cada escenario
  quedaría en su guion (40-90 líneas).
- **Otorgamientos unificados** (`apply_grants`, ya diferido en DESIGN):
  diálogo, misiones y creación aplican el mismo vocabulario en 3 copias;
  arregla de paso B4.
- **Gramática de condiciones en un solo lugar**: hoy en ejecución, en la
  higiene del loader y en las aristas.
- **Reintentos**: un `retry_through_reboot` y un `Backoff` para las 6
  implementaciones.
- `store.py` → `saves.py`; `delivery.py` → `packets.py`; la compra pasa de
  `dispatch.py` a `items.py`; `is_trapped` sale de `stealth.py`.
- El divisor de mensajes está copiado entre `delivery.py` y el transporte
  (el número 180 también).

### C2. Duplicaciones chicas
`fight_of` (10 copias), catálogo de objetos (8), criaturas en la sala (6),
tirada enfrentada (2), resolución de posturas (2), predicados de vida (3),
valores por defecto entre modelo y loader, enumeraciones como literales
(`on_noticing`, `targeting`, tipos de diálogo, modos, etapas),
`look_text`/`room_text`, `GmError` fuera de `errors.py`.

### C3. Funciones largas a partir
`interaction._advance` (120 líneas, 7 trabajos), `dispatch.handle_message`,
`story._enter_chapter`, `combat.player_attack`, `loader.load_campaign`,
`validate_content`, `content_warnings` (200), `store._restore`,
`_restore_character`, `mesh_host.pump_once`, `provision_live_channels`,
`meshtastic_transport._on_receive`, `creation.advance_creation`.

### C4. Comentarios
- Desactualizados: sobre `not.`, asentamientos, parlamento, iniciativa,
  semilla del mundo, `Campaign.adventures` (campo muerto), «v1», «as before»,
  conteos que ya no coinciden.
- Referencias a secciones de DESIGN («§3», «14.2») e hitos («Hito 15») en
  el código: reemplazar por la razón.
- Comentarios debajo de lo que describen (en `VERBS` parecen describir la
  entrada siguiente).
- Ejemplos del demo en docstrings del motor («the Cuervo's cellar»).

### C5. Textos y localización
Español fuera de `vocab_es.py` (`canal`, `{price}o`, el prefijo de 6 letras
de «hecho»); un `engine/vocab.py` que elija el idioma en lugar de 15
importaciones directas de `vocab_es`.

### C6. Mapa para recién llegados
- `contributing.md`: falta `ui/`, un índice de los módulos del motor y la
  lista de puntos de entrada; aclarar `tools/` vs `scripts/`.
- Pruebas: `_dm`/`_ch`/`_texts` copiados en 11-18 archivos (a
  `tests/helpers.py`); archivos nombrados por *cuándo* se encontró algo
  (`test_playtest_fixes.py`, `test_hardening.py`, `*_edges.py`,
  `test_demo_expansion_2.py`) en vez de *qué* prueban; `test_milestones.py`
  prueba los *hitos* de progresión.
- `tests/content_explorer.py` es una herramienta: a `tools/`.
- Referencias a `playtest_notas.md` (que se borra antes del PR) en una
  prueba, DESIGN y HANDOFF.
- `pyproject.toml` con comentarios en español.
