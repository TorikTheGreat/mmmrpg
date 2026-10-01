# Handoff — Fase 1 del alpha

Documento de entrada para quien (persona o modelo) tome la implementación de la Fase 1.
**Antes de escribir una línea de código: leé lo que está en "Qué leer", preguntá lo que no cuadre, y solo entonces empezá.**

---

## 1. Qué leer, en este orden

1. **`design_docs/DESIGN.md` §15** — el plan de ejecución de la Fase 1 (Hitos 9–18). Es la especificación: cada hito trae objetivo, entregables y un **"listo cuando"** verificable.
2. **`design_docs/DESIGN.md` §14** — el porqué de cada cosa del plan, ordenado por estado (implementado / comprometido a Fase 1 / después / horizonte largo). §15 dice *qué y cuándo*; §14 dice *por qué*.
3. **`design_docs/DESIGN.md` §5, §6, §8, §12, §13** — arquitectura de interacción, estructura de canales, stack y frontera motor/contenido, modelo de datos, creación de personaje. Son los invariantes sobre los que se construye todo lo demás.
4. **`design_docs/DESIGN.md` §16** — el catálogo de mecánicas implementadas: comandos, el grafo de interacción con todos sus efectos, el DSL de condiciones, los flags-evento, y cada sistema (combate, sigilo, quests, facciones, settlements, raids…). Es el inventario de herramientas del diseñador y SE MANTIENE AL DÍA EN CADA HITO: mecánica nueva = entrada nueva en §16, en el mismo commit.
4. **El código** — `mmmrpg/engine/` (lógica pura), `mmmrpg/transport/` (radio), `content/` (TOML), `tests/`.

El resto de DESIGN.md es historia del PoC: útil como contexto, no como instrucción.

---

## 2. Estado real del repositorio (verificado, no de memoria)

- **Demo ampliada para multijugador (2026-09-25/26), solo contenido:** aventura nueva *El molino quemado*, misiones *El pan del invierno* y *La tregua del camino*, la cripta rehecha para grupos (Pascual, el espía), El Faro fundable entre varios, parlamento con criaturas, y el explorador de contenido (hoy `tools/content_explorer.py`), que recorre cada opción de cada diálogo. Probada por radio con tres jugadores (`scripts/rf_molino.py`, `rf_tregua.py`, `rf_cripta.py`). Las radios del juego usan el **slot de frecuencia 40** (US, LongFast) para no ensuciar el slot público 20. El id del T-Beam ya no cambia al reiniciar: el anuncio de identidad del DM borraba la MAC de su propia ficha (arreglado en el transporte). Límites del motor encontrados al escribirla: guía de diseño §14.
- **Primer playtest sobre radio real (2026-09-24, T-Deck + T-Beam)**: campaña demo jugada entera por Marco. Sus 25 notas están en `design_docs/playtest_notas.md`; 24 implementadas el mismo día (empaquetado de mensajes con `[n/N]` y opciones indivisibles, nombres flexibles, `repetir`, `!!`, `usar`, `abandonar`, `not.` en el DSL, frecuencias de aventura genéricas `aventura1/2` con la clave de la campaña, `equipar` (equipo ≠ usables), anuncio de capítulo, escenas públicas con decisiones por jugador, reconexión de la radio, higiene Latin-1…). Las aventuras pueden igual declarar frecuencias propias (`channels` + `key_phrase`, mecánica del setting post-apocalíptico). **Pendiente antes del próximo playtest:** las cinco radios del banco (T-Beam, Heltec, dos T-Echo y T-Deck) están aprovisionadas con `aventura1/2` y a 5 dBm. Para jugar a distancia real, subirles la potencia.
- **Banco técnico nocturno (2026-09-24):** `scripts/rf_party.py` (DM real + 3 jugadores guionados) recorrió la demo entera por radio, con 100% de DMs entregados. Encontró que las radios nuevas no conocían la clave del DM: ahora el host anuncia su NodeInfo por el canal de juego. Mutation testing con `mutmut` (DESIGN 16.11): invariantes en `Reply` y en los errores, y unos 130 tests nuevos sobre ramas que nadie ejecutaba.
- **Interfaces Textual: HECHAS (2026-07-30)** — `mmmrpg/engine/gm.py`, `HostSession`, `mmmrpg/ui/gm_cockpit.py`, `mmmrpg/ui/player_client.py`, con revisión adversarial aplicada (ver DESIGN 14.2 «Interfaces de terminal»). Dependencias opcionales declaradas en pyproject: extras `ui` (textual) y `radio` (meshtastic). **Sin probar sobre radio real todavía** — el modo `--sim` de ambas apps sí está ejercitado por tests headless; la primera corrida con radios queda para cuando Marco las conecte.
- **Revisión adversarial de la progresión trenzada: HECHA (2026-07-27, nocturna).** 15 defectos
  distintos, 10 reportados y corregidos con regresión (los gordos: `defeated.*` cruzaba colisiones
  de id de sala y negaba crédito a los caídos contra la regla registrada; la higiene tragaba
  typos tras los namespaces del motor y falso-positivaba categorías anidadas y clears legítimos;
  `milestones.<cat>.0` era vacuamente cierto sin aviso; isdigit/int podía crashear el dispatch). 336
  tests en verde. Siguen pendientes de la pasada simplify: unificar el vocabulario de
  otorgamiento quest↔opción y retirar `dm_channel` (lista en DESIGN §15, Hito 17, «Diferido»).
  *Resuelto 2026-09-27: `dm_channel` no estaba muerto — hoy se llama `announce_slot` (parámetro
  de `MeshtasticTransport`, por defecto `ANNOUNCE_SLOT`) y es el slot por el que la radio anuncia la identidad del DM
  (NodeInfo), usado por `mmmrpg/host/radio.py`, `mmmrpg/ui/links.py` y los scripts de radio. No se retira. El
  vocabulario de otorgamiento ya está unificado en `mmmrpg/engine/grants.py`.*

- **701 tests en verde** (2026-09-26). `python -m pytest` *(138 al abrir la fase, 168 al cerrar el Hito 9, 336 tras la revisión de la progresión trenzada)*
- **`python -m mmmrpg.engine content/demo/campaign.toml`** carga y valida el contenido.
- El refactor **mundo persistente + aventuras instanciadas** está hecho y revisado (dos pasadas de code review).
- **Hito 9 hecho:** persistencia (`engine/store.py`, hoy `mmmrpg/engine/saves.py`: snapshot JSON atómico, restore estricto validado contra contenido, turnos re-armados al cargar), blocklist (`blocklist.json` del host, chequeo en el motor), etiquetas de canal en referencias a sala, y «Llegas a…». Decisiones registradas en DESIGN §12 y §15.
- **El campo `[campaign] id` es ahora obligatorio** en el TOML de campaña (los saves lo nombran).
- **`README.md` es real desde la pasada de documentación del 2026-07-23**: orientación completa para contribuidores (qué es, cómo funciona, mapa del repo, quickstart, política de idiomas).
- **Densidad de documentación medida: 27.9%** (docstrings + comentarios sobre líneas totales de `.py`, sin tests; era 17.9% al abrir la fase). No se persigue el número con relleno: la pasada del 2026-07-23 documentó porqués (orden de compuertas del dispatcher, secuencias de arranque, contratos de transporte y localización). Lo que falta para la vara de Evennia es sobre todo **las tres guías del Hito 17**, no más comentarios.
- El contenido de `content/` es un **esqueleto de schema**, escrito para ejercitar el loader. **No es la campaña.** Marco escribe la campaña.

---

## 3. Restricciones permanentes (no negociables, no las deduzcas de nuevo)

- **Marco corre todo lo que toque git.** Nunca ejecutar `commit`, `push`, `checkout`, `merge` ni nada que mute el repo. Preparás el trabajo y le pasás los comandos.
- **Código, comentarios, docstrings, mensajes de error de dev y logs en inglés.** El proyecto es open source. El contenido del juego (valores de los TOML) y el texto que ve el jugador son localizables; hoy en español.
- **Nunca poner tráfico de juego en LongFast / canal 0.** Es el canal público de Meshtastic; sería spam a terceros.
- **`mesh_channels.json` nunca se commitea** — contiene PSKs. Ya está en `.gitignore`; verificar con `git check-ignore` si se toca.
- **No referenciar números de sección de DESIGN.md dentro del código.** El doc se reorganiza y las referencias se pudren. En el doc sí, en el código no.
- **El tope de ~7 canales es diseño, no un bug.** Antes de "resolver" cualquier límite del medio, verificá si hay una mecánica apoyada encima. La escasez de canales sostiene la economía social entera (§14.2).

---

## 4. El mandato de legibilidad y documentación

**La barra la puso Marco: Evennia** (motor MUD open source grande) **ronda el 40% de documentación en su code base, y ese es el nivel de transparencia y facilidad de entrada que queremos aquí.**

- **Base al abrir la fase: 17.9%** (27.9% tras la pasada del 2026-07-23, ver §2). No es una meta a alcanzar con relleno: el punto es que alguien que nunca vio el proyecto pueda entrar, entender por qué las cosas están donde están, y contribuir.
- **Documentar el porqué, no el qué.** `# incrementa i` no cuenta. Lo que hace falta es lo que no se deduce del código: por qué el reenvío de DM se guía por el veredicto del firmware y no por timeout, por qué la presencia es la autorización, por qué el slot de settlement es por jugador.
- **Refactor de legibilidad como entregable**, no como efecto secundario: el objetivo explícito es que el código se lea sin contexto previo. Si una función necesita un párrafo para explicarse, probablemente quiere partirse.
- **Cuidado con dos formas de romper esto:** documentación que repite el código (ruido que envejece mal) y comentarios que describen una versión anterior del código (peor que no tener). Si el código cambia, el comentario cambia en el mismo commit.

**Tres guías, entregables del Hito 17:**

| Guía | Para quién | Idioma |
|---|---|---|
| **Diseño de campañas** | quien escribe contenido | inglés (ejemplos en español) |
| **Del jugador** | quien juega | español (es texto player-facing, localizable) |
| **De contribución** | quien toca el motor | inglés |

*(La asignación de idiomas sale de la regla de §3; si Marco la quiere distinta, manda él.)*

La guía de diseño de campañas es la más importante de las tres: la tesis del proyecto es que la frontera motor/contenido convierte un juego en una plataforma (§8), y sin esa guía la plataforma es teórica.

---

## 5. Cómo trabajar

- **Las decisiones de diseño son de Marco; las de implementación, tuyas.** Ante ambigüedad sobre cuál es cuál, preguntar ANTES. Ya pasó (Hito 13) que un recorte de implementación se disfrazó de decisión de diseño y contaminó razonamientos posteriores.
- **Un hito a la vez, en el orden de §15.** Las dependencias son reales: la persistencia va primero porque todo lo que viene después añade estado que debe sobrevivir a un reinicio, y retrofitear serialización sobre un modelo ya crecido cuesta mucho más.
- **⛳ Parar en el checkpoint del Hito 10.** Ese hito congela el schema de interacción, y Marco escribe la campaña contra ese schema. Si cambia después, su trabajo se rompe. Presentar el schema y esperar su revisión antes de seguir.
- **Pasada de code review al cerrar cada hito** — y **revisar también los arreglos**, no solo el código original. En este proyecto ya pasó dos veces seguidas que un fix introdujo un defecto nuevo que solo cazó la ronda siguiente. Arreglar y volver a revisar es el ciclo normal.
- **Los tests se mantienen verdes.** Un test tautológico (que pasa pase lo que pase) es peor que ninguno; ya se coló uno y hubo que borrarlo.
- **Todo lo que se decida se escribe en `DESIGN.md`**, en el momento de decidirlo. Ese doc es la fuente única de verdad y también alimenta las guías. Escribir la decisión y su porqué, no lo obvio.

---

## 6. Trampas conocidas (errores que ya se cometieron acá)

- **No inventar un comando `unirse` ni ningún atajo para entrar a una aventura.** Hoy `admit()` no tiene quién lo llame y eso es **deliberado**: la entrada es un prólogo diegético definido por contenido (§14.2). Ese atajo ya fue propuesto y rechazado explícitamente.
- **No rellenar los huecos de diseño inventando diseño.** Lo que falta, falta a propósito. Preguntar.
- **No concluir antes de tener evidencia.** Varias veces en este proyecto una causa "obvia" resultó falsa y hubo que retractarla en el doc — la última, un bug de RF que en realidad era una variable sin definir. Si no se aisló, se dice que no se aisló.
- **El contenido de `content/` no se pule.** Es andamiaje; Marco lo reemplaza.

---

## 7. Riesgo abierto de la fase

**El techo de airtime con N jugadores.** Todo lo probado hasta hoy fue con 1–2 jugadores. El nodo-DM es un **único transmisor half-duplex** con un `send_gap` que serializa toda la salida: broadcasts de sala, DMs personales y unicasts de sigilo compiten por la misma banda. El límite de jugadores concurrentes es de **aire, no de CPU**, y **no sabemos dónde está**. Hay que medirlo en el Hito 16, antes del playtest abierto — no descubrirlo en vivo. Puede forzar decisiones de diseño (por ejemplo, un presupuesto explícito para el sigilo, que gasta N unicasts en lugar de 1 broadcast).

**Primera medición (banco, noche del 2026-09-27/28, `scripts/calibrate.py`):** T-Beam como DM + T-Echo y Heltec como jugadores, a pocos metros (RSSI −56 dBm, SNR 10.5 dB). `send_gap` mínimo fiable: **3 s** (el valor actual; a 2 s solo 4/6 DMs llegan al primer intento). **Techo sintético: 16 jugadores** a un comando cada 90 s cada uno, con p90 comando→respuesta ≤ 60 s (a 18, una respuesta se pierde). Es sintético (comandos `estado` desde 2 radios, sin sigilo ni escenas públicas), así que es una cota optimista; en julio la misma medición dio 12, y la diferencia no está aislada (DESIGN, Hito 16). Repetirla, y confirmarlo en el playtest abierto.

---

## 8. Lo primero que se espera de vos

Leer lo de §1, y **volver con preguntas** — sobre el plan, sobre las decisiones que no se entiendan, sobre lo que parezca contradictorio o incompleto. Este documento y §15 están escritos para que se puedan cuestionar antes de ejecutarse, no después.
