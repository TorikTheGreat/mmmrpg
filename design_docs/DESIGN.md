# MMMRPG — Design Doc (borrador v0.4)

**MMMRPG = Massively Multiplayer Meshed Role Playing Game.** El nombre cambia una sola letra de "MMORPG" (Online → Meshed), comunicando de un vistazo qué es y qué lo hace distinto.

> Estado: borrador de diseño, documento vivo. Pensado como contexto para desarrollo asistido (Claude Code). Recoge las decisiones tomadas hasta ahora y marca explícitamente lo pendiente de definir o verificar.

## 1. Resumen

Un MMORPG de texto por turnos, estilo MUD clásico, jugado sobre una red LoRa off-grid (Meshtastic). Un nodo central conectado a una computadora (el "motor" / DM) mantiene el estado del mundo y de los jugadores. El juego es un CRPG determinista convencional (no usa LLM en tiempo de ejecución). El motor es genérico; el contenido de cada campaña (setting, historia, reglas, mapa) vive en archivos de configuración editables, para que cualquiera diseñe sus propias campañas. Proyecto open source.

Las **ubicaciones** del mundo (taberna, tienda, dungeon) se mapean a **canales compartidos** de la malla, donde ocurre toda la interacción: charla entre jugadores, comandos al DM, y narración del DM. El personaje de un jugador existe donde el jugador está físicamente; llevar un nodo a un sitio es "entrar" al mundo.

Visión que ancla el diseño: un nodo-DM autónomo (SBC de bajo consumo + baterías + panel solar) transportable a donde estén los jugadores. Casos de uso: sesión en un parque, campaña efímera en una convención, o —el caso que cristaliza la estética— **un grupo de amigos con nodos en la oficina jugando una campaña de fondo mientras trabajan, interactuando ocasionalmente, con turnos de límite largo**. El medio (asíncrono, lento, de bajo tráfico) deja de ser limitación y se vuelve la estética: un MMO que respira al ritmo de tu día.

## 2. Objetivos y no-objetivos

### Objetivos
- Jugable enteramente por texto sobre la malla LoRa, sin internet ni infraestructura externa.
- Estado del mundo persistente y coherente (inventario, experiencia, posición, economía).
- **Interacción real entre jugadores**: los presentes en una ubicación se oyen y coordinan en un canal compartido. Sin esto no es multijugador.
- Motor genérico + contenido en config, con una frontera limpia entre ambos.
- Bajo consumo suficiente para operar con energía solar en sesiones de varias horas.
- Open source, con formato de campaña documentado para terceros.

### No-objetivos (por ahora)
- Tiempo real / baja latencia. El diseño abraza la latencia; los turnos pueden tener límites de minutos u horas.
- Gráficos o mapas visuales. Todo es texto telegráfico estilo MUD.
- LLM en el bucle de juego (ver §4).
- Escala masiva. Objetivo: sesión local/regional, un puñado de ubicaciones activas a la vez.
- Seguridad fuerte contra atacantes decididos. Modelo de amenaza = amigos; ver §5 y §9.

## 3. Restricciones del medio (LoRa)

Moldean todo el diseño:

- **Tamaño de mensaje pequeño.** Payload útil ~200+ bytes por paquete (verificar valor exacto de la versión de firmware; máximo de paquete LoRa ~256 bytes). Obliga a comandos compactos y respuestas cortas. Existe fragmentación automática (p. ej. meshing-around parte mensajes >~160 chars), pero diseñar para brevedad, no depender de ella. Ejemplo aplicado: la ayuda se **pagina** — `ayuda` devuelve solo la lista de nombres y `ayuda <comando>` el detalle de uno, para que cada respuesta quepa en un payload.
- **Canales = broadcast sin garantía de entrega.** + los canales son solo-difusión y flood-routed; un mensaje de canal existe en el momento en que se transmite. Si estás fuera de rango o apagado, lo pierdes en silencio. **Consecuencia:** la fiabilidad no se resuelve con ACKs de canal, sino con reenvío escalonado + acción como acuse (§5).
- **Pertenencia a canal no controlable por servidor.** Un canal se define por nombre + PSK; cualquiera con la clave recibe y descifra. El DM no puede conceder/revocar pertenencia ni silenciar por radio. **Esto no importa para el diseño** porque la presencia se hace cumplir como autorización de comandos, no como confidencialidad (§5).
- **Tope bajo de canales simultáneos por dispositivo** (~8 incl. el primario en Meshtastic). "Un canal por ubicación" NO escala a un mundo con muchas salas. **Consecuencia de diseño:** reutilizar un conjunto pequeño de canales para las ubicaciones activas en cada momento (ver §5). Encaja bien porque en la práctica solo hay pocos lugares con gente a la vez.
- **Sin duty cycle en 915 MHz.** El límite del 10% es europeo (EU_433/EU_868). En US/ANZ el cuello de botella es físico: congestión y colisiones, no un límite legal.
- **Tiempo de aire compartido.** Canales con el mismo preset/región comparten frecuencia física y compiten por el aire. Broadcast (1 transmisión para N oyentes) es mucho mejor que N unicasts


### Región (Costa Rica) — PENDIENTE DE VERIFICAR
Costa Rica usa 915 MHz pero **no aparece en la tabla oficial de región por país de Meshtastic**. Vecinos mapean a **ANZ** (no US); ambas son 915 MHz y difieren en sub-rango y potencia. **Acción:** confirmar contra el plan de frecuencias de SUTEL qué segmento de 902–928 MHz es de uso libre → US o ANZ. Única pieza legal bloqueante antes de transmitir.

## 4. Por qué CRPG determinista y no un LLM

El DM en runtime es un programa convencional (máquina de estados, tablas, tiradas deterministas), no un LLM:
- **Recursos/energía:** corre en SBC de bajo consumo; un LLM añade latencia (sobre canal ya lento), consumo y dependencia de hardware pesado o internet, en contra del espíritu off-grid.
- **Ajuste al medio:** el estilo telegráfico produce respuestas cortas de forma natural; un LLM tiende a lo verboso e impredecible, peleando contra el límite de tamaño.
- **Determinismo y estado:** economía/inventario persistentes exigen coherencia y reproducibilidad. Cada comando es una transición determinista sobre el estado (única fuente de verdad). Un LLM arriesga incoherencia/alucinación.
- La lógica clave (parseo de comandos, autorización por presencia, enforcement de turnos) es máquina de estados pura.

**Uso admisible del LLM (opcional, fuera del bucle):** generación de contenido *offline* en la máquina de desarrollo — descripciones de sala, diálogo de NPC, loot tables con sabor. Se genera una vez, se revisa, se hornea en tablas estáticas. Runtime 100% determinista.

### Determinismo = reproducibilidad, no ausencia de azar
"Determinista" aquí significa **reproducible**, no "sin dados". El juego usa azar (creación de personaje, combate), pero **toda tirada sale de un RNG sembrado y el seed se persiste** con el estado (p. ej. `creation_seed` por personaje; un seed de mundo para el combate). Así, tras un reinicio en el campo (§7) o al re-ejecutar el test canónico del playthrough, el mismo estado + el mismo seed producen exactamente el mismo resultado. Regla dura: **ninguna tirada usa `random()` a pelo**; todas derivan del RNG sembrado.

Modelo mental: motor de MUD clásico (DikuMUD/LPMud) con la capa de transporte telnet/TCP sustituida por la malla LoRa.

## 5. Arquitectura de interacción (núcleo del diseño)

### Ubicaciones = canales compartidos
Cada ubicación con jugadores presentes se mapea a un canal de la malla. Cuando J1 ataca al dragón, el mensaje va al canal del dungeon **una sola vez** y todos los presentes lo oyen en una transmisión. Esto resuelve a la vez la eficiencia y la interacción entre jugadores (se oyen y coordinan en el mismo canal). Un dungeon *es* un canal compartido.

### Un solo canal, tres flujos
El mismo canal transporta tres tipos de mensaje, distinguidos por convención:
1. **Charla entre jugadores** (humano↔humano). El DM la **ignora**.
2. **Comandos de jugador → DM.** Prefijados con un **keyword de comando** (provisional: `/dm`; ver nota de colisión abajo). El DM parsea solo estos.
3. **Narración del DM → canal** ("el dragón ruge", "es el turno de J3", "J1 golpea por 6"). **Debe ir marcada** (p. ej. prefijo `[DM]` o nombre de nodo reconocible) para que sea legible entre la charla humana. No es problema de parseo (los humanos leen bien) sino de legibilidad en el cliente.

> Nota de colisión del prefijo: elegir un prefijo corto e inequívoco que no choque con comandos de clientes (algunos interpretan `/`) ni se teclee por accidente en charla normal. Decisión pendiente de afinar.

### Presencia = autorización, no confidencialidad
La presencia de un personaje (en qué ubicación está) es una variable en el software del DM. **No importa que un jugador oiga el chatter de un canal donde no está presente; importa que no pueda *actuar* donde no está.** El DM hace cumplir esto **ignorando comandos de personajes cuya ubicación no coincide con el canal**. No se requiere ninguna garantía de la radio. El muteo de canales (descartado como mecanismo) sería a lo sumo una comodidad para no recibir chatter irrelevante, nunca seguridad.

### Fiabilidad del turno = reenvío escalonado condicional
Problema: los canales no garantizan entrega, y el "es tu turno" no puede perderse. Además, **de quién es el turno es información compartida** que todo el grupo debe ver (para coordinar, meter presión, no actuar fuera de orden) — por eso el aviso de turno va al **canal**, NO por DM.

Mecanismo:
- Al iniciar el turno de J3, el DM anuncia "turno de J3" en el canal, junto con un timestamp que describe el momento en que su turno caduca.
- Si a **1/3** del límite de turno J3 no ha actuado, **reenvía** (idealmente con tiempo restante: "turno de J3 — quedan 20s").
- Si a **2/3** sigue sin actuar, reenvía otra vez.
- Al agotarse el límite, el turno pasa al siguiente.
- **Los reenvíos son condicionales:** si J3 ya actuó, el combate avanza y los reenvíos pendientes se cancelan.

La **acción del jugador es el acuse implícito**: no necesitamos ACKs de la radio; la confirmación de que el mensaje llegó es que el jugador respondió. Los reenvíos sirven doble propósito: fiabilidad y conciencia compartida del ritmo del combate. Este patrón ("anunciar en el canal + reenvío escalonado hasta que la acción esperada lo confirme") 
### Nodo privilegiado (game master humano)
Separar el rol de *motor* (resuelve reglas, determinista) del de *game master humano* (ajusta la partida en vivo). Un nodo designado puede emitir comandos privilegiados: cambiar duración de turnos, ritmo, pausar la campaña, intervenciones narrativas. Es la perilla que adapta el juego al contexto social del grupo (p. ej. "hoy estamos ocupados, turnos de 2 horas") sin reconfigurar el sistema — habilita directamente el caso de uso de la oficina.

**Autorización (decisión de seguridad consciente, no trivial — pendiente):** los comandos privilegiados descansan en identidad de nodo. La radio no autentica de forma fuerte (Meshtastic usa TOFU; un nodo podría en principio suplantar a otro). Para el modelo de amenaza real (amigos: evitar comandos de admin por accidente o broma, no resistir a un atacante decidido) probablemente basta con que el DM tenga configurado el node-ID del admin y solo acepte comandos privilegiados de él. Anotar como consciente: cualquier privilegio en el juego (admin, o "de quién es este personaje") es tan fuerte como lo permita la identidad de nodo de la plataforma.

De forma alternativa, se podría conectar directamente al nodo DM por medio de bluetooth y cambiar los parámetros directamente ahí, si solo el admin tiene la contraseña de bluetooth.

### Enrutamiento de comandos: público (canal) vs privado (DM)
Cada interacción se clasifica por si es **compartida** o **personal**, y eso decide por dónde viaja:
- **Compartida → canal (broadcast).** Lo que los demás necesitan ver para coordinar: narración del DM, combate (`atacar`), anuncios de turno, charla entre jugadores, y la llegada/salida al moverse.
- **Personal → DM fiable.** Lo que solo concierne a un jugador: `crear` personaje, `comprar`, `inventario`, `estado`/stats, consultas de contexto y de mapeo de canales.

Beneficios del DM para lo personal: **ahorra aire** (no ensucia el canal con lo que solo te importa a ti; §3), da **privacidad** (nadie ve qué compras) y es **fiable** (los DM llevan ACK, así una transacción de economía no se pierde ni desincroniza tu oro). No contradice "broadcast > N unicasts" (§3): aquello aplica cuando N personas necesitan la *misma* info; para info que necesita *una* persona, el DM (unicast) es lo correcto.

**La presencia se sigue verificando en el DM:** que `comprar` viaje por DM no salta la autorización — el DM comprueba que tu personaje está en la ubicación de la tienda antes de vender. El canal por el que llega el comando no cambia quién puede actuar dónde.

### Onboarding y entrega de canales por DM
Un jugador nuevo entra **por DM**: manda un mensaje directo al nodo-DM pidiendo crear personaje, y todo el flujo de creación (§13) ocurre por DM. Al terminar, el personaje "nace" en la ubicación inicial de la campaña.

El DM también **entrega el mapeo de canales por DM**: qué canal físico corresponde ahora a qué ubicación, y en cuál estás. Puede mandar incluso **nombre + PSK** de un canal como texto para que el jugador lo configure (copiar/pegar en la app estándar; auto-aplicado por el cliente-CLI propio, §11 Hito 8).

**Un solo QR deja la radio lista (verificado 2026-09-27, Heltec V3, fw 2.7.26).** El enlace de canales de Meshtastic (`meshtastic.org/e/#…`, un `ChannelSet`) lleva **todos** los canales (nombres y claves) **y la configuración LoRa** (región, preset, slot). Prueba: a un Heltec aprovisionado se le leyó el enlace (265 caracteres), se le hizo reset de configuración de fábrica (sin región, sin canales) y Marco lo configuró escaneando ese único QR con la app del teléfono (la app avisa que el QR trae también configuración). Resultado idéntico al aprovisionamiento por script: región US, LongFast, slot 40, los 6 canales en los mismos índices con sus claves. **Decisión (Marco):** repartir un QR es la vía principal para sumarse — sencillo y aun así misterioso. **La potencia de transmisión NO va en el QR ni en ninguna herramienta del jugador** (Marco): se ajustó a 5 dBm solo porque las radios del banco estaban muy juntas; al jugador se le menciona el ajuste, no se le impone (el QR se genera con `tx_power = 0`, el valor por defecto de la radio). **`radio.toml`: la configuración del aire es del organizador (Marco, 2026-09-27).** Región, preset, slot y potencia no son de la campaña sino de quien corre el juego: la misma campaña puede jugarse en una ciudad o alrededor de una mesa. Van en `radio.toml` (raíz del repo, sin secretos). **La potencia es opcional y va en blanco por defecto**: sin ella, nada de lo que le damos al jugador toca su potencia; un organizador puede fijarla baja (un one-shot entre amigos en una casa) para que nadie tenga que pensar en eso. Lo leen `setup_channels.py` (escribe los canales y luego el aire de la radio del jugador; `--qr [imagen.png]` genera el enlace/QR único desde el contenido + `radio.toml`, sin leer ninguna radio) y el host, que al arrancar **solo avisa** si la radio del DM no coincide (reescribir la LoRa reinicia la radio: retocar el DM es un acto deliberado). Nota: si la app aplica la LoRa del QR entera, un jugador que tenía una potencia propia vuelve al valor por defecto de su radio (sin verificar). Alternativa para computadora (nodo por USB + una herramienta): pendiente de elegir entre una página con Web Serial y un ejecutable empaquetado. Pendiente de probar: si la app ofrece «agregar» en vez de «reemplazar» (reemplazar pisa el canal primario del jugador), y que un teléfono nuevo entre al juego solo con el QR.

Precondición ineludible: un DM necesita **al menos un canal compartido previo** para viajar (por PSK compartida, o por haber intercambiado claves públicas vía NodeInfo). Ese "bootstrap" lo cubre de fábrica el **canal primario por defecto**; solo si se quiere un primario privado el jugador configura una cosa, una vez. *Detalle dependiente de firmware (PKC/DM); verificar en hardware (§10).*

### Interacción con estado (`PendingInteraction`)
La mayoría de comandos son de un tiro (`atacar`, `comprar`). Pero algunos son **multi-paso**: el DM presenta opciones y espera la elección siguiente (creación de personaje; a futuro, NPCs conversables o tiendas interactivas). El DM mantiene por jugador una **interacción pendiente** (`PendingInteraction`: tipo, etapa, y el borrador de estado a medio construir) y enruta la siguiente respuesta de ese jugador hacia ese flujo. Es un mecanismo único reutilizable por cualquier diálogo guiado.

## 6. Modelo narrativo (grafo de historia)

La campaña se estructura como un **grafo dirigido de nodos-de-historia**. Cada nodo es un "capítulo" o escena del mundo. Las **aristas son condiciones** que, al cumplirse, provocan el salto al siguiente nodo (mató al dragón, reunió las tres llaves, el grupo eligió la ruta norte). Desde un nodo pueden salir **varias aristas**, lo que da **narrativa no lineal** (ramas, rutas alternativas, finales distintos). Es la estructura clásica de las gamebooks / máquinas de estado narrativas, y encaja de forma natural con el motor determinista: "evaluar qué arista se dispara" es el mismo tipo de chequeo de condiciones que el motor ya realiza.

### El grafo resuelve el límite de canales
Cada nodo-de-historia **declara su propio conjunto de ubicaciones activas**. En cada momento de la historia solo existen las salas relevantes a ese capítulo; al saltar de nodo, el conjunto de ubicaciones (y por tanto de canales físicos) se recicla. Esto convierte el límite de ~8 canales simultáneos (§3) de una restricción global del mundo en un **presupuesto por-capítulo**, mucho más fácil de respetar. Beneficio secundario: da ritmo narrativo, porque cada nodo se siente como una escena con su propio escenario. Este es el mecanismo que resuelve el pendiente "mapeo ubicaciones↔canales" de versiones anteriores.

### Condiciones y transición (implementado)
Cada arista lleva una lista de condiciones (AND). El motor (`mmmrpg/engine/story.py`) las evalúa contra el estado tras cada comando; la **primera arista lista** dispara el salto. DSL soportado: `monster_dead.<id>`, `party_at.<ubicación>`, `party_defeated`. Una condición **desconocida se evalúa como falsa** (nunca dispara), así que el contenido puede llevar aristas aspiracionales que el motor aún no sabe evaluar. Al saltar: el grupo vivo se reubica en la primera ubicación del nuevo capítulo, los combates se descartan, y cada jugador recibe por DM el nuevo capítulo + su contexto (el "mapeo" que promete §5). En el PoC, `ir entrada` (boca de la cripta) dispara pueblo→dungeon, y `monster_dead.goblin` dispara dungeon→victoria.

### Estructura de canales del alpha (asignación fija por rol)
Decisión para el **alpha** (revisable si los playtests apuntan a otra cosa). Los 7 slots secundarios (índices 1-7; el **0 = LongFast, nunca lleva tráfico de juego**) se reparten por **rol fijo**:

- **3 — mundo.** El hub persistente. Uno de ellos es el **canal público de entrada garantizado**: el piso para el jugador nuevo que llega con la lista vacía. Comprimir el mundo a 3 es deliberado: **la escasez de lugares concentra a la gente**, y con pocos jugadores un mundo amplio los dispersa en salas vacías.
- **2 — aventura.** Bastan porque las aventuras se juegan en equipo. Y no es solo presupuesto: dos canales habilitan **dividir al grupo** (dos frentes simultáneos) como recurso táctico y dramático — conviene diseñar aventuras que lo exploten. El reciclaje por capítulo queda confinado a estos dos.
- **1 — settlement**, atado a la facción del personaje. **No se asigna: se gana**, completando una serie de sidequests difíciles. El efecto buscado no es el canal en sí: la **adversidad compartida** hace que ese grupo se conozca y se deba cosas, así que el canal llega **ya cargado de significado social** — algo que repartirlos administrativamente nunca lograría.
- **1 — wildcard**, reservado a los canales secretos de la economía (§14). Se configura a mano; la idea es que cambie poco y sea difícil de conseguir. La v1 puede tener **cero o uno**: un slot visiblemente vacío **ya anuncia que los secretos existen**.

**3+2+1+1 = 7, exacto: cero holgura.** Cualquier categoría nueva tendrá que desplazar a otra — coherente con que la escasez sea el diseño.

**Dos consecuencias a tener presentes:**
- **Exclusividad:** un solo slot de settlement obliga a elegir facción; no puedes pertenecer a todo. Es **necesario** para que la diplomacia signifique algo, pero **no suficiente** contra el colapso mono-facción — siguen haciendo falta los trade-offs (rivalidades, obligaciones, recursos disputados).
- **La rotación de claves se vuelve portante ya en el alpha:** como el canal está atado a la membresía, quien se va, es expulsado o traiciona **ya tiene el PSK y no se le puede quitar**. La única salida es **rotar y repartir de nuevo** — así que esa herramienta importa desde que existan settlements, no solo cuando existan canales secretos.

La opción de **swap libre de canales** (el jugador cambia a voluntad, §14) se reconsiderará solo si hacemos un **cliente propio que aplique los canales automáticamente**; con la app estándar el peaje de configuración manual es demasiado alto.

### Convención de claves: legibles para lo público, aleatorias para lo secreto
La identidad de un canal en el aire es un **hash de (nombre + PSK)**: hacen falta ambos exactos. Aprovechamos eso.

**Canales públicos por diseño (mundo y aventura): PSK legible por convención.** Una clave de canal es base64, y el alfabeto base64 es `A-Z a-z 0-9 + /` — así que **una frase escrita en ese alfabeto ya es una clave válida**, tecleable directamente en la app sin ningún paso de codificación. Reglas de formato (16 bytes / AES128):
- Exactamente **22 caracteres + `==`**.
- El último carácter debe ser **`A`, `Q`, `g` o `w`** (si no, la clave no es canónica y cada cliente mostraría una variante distinta — fuente segura de confusión al comparar claves).
- **No existen `_`, `-`, espacios ni acentos/ñ** en base64: se caen. Usar camelCase o dígitos.
- Herramienta: `python scripts/setup_channels.py --psk "<frase>"` → p. ej. `criptaDelGoblinAAAAAAA==`.

**El verdadero premio de UX: una sola PSK por campaña** para todos sus canales públicos. El jugador **entra la clave una vez**, y a partir de ahí moverse entre salas es **solo editar el nombre del canal** (trivial en la app estándar) en vez de pegar una clave de 44 caracteres. Eso es lo que hace vivible la estructura fija con la app stock.

**Publicar una aventura** (bulletin board) = anunciar la PSK + los nombres de sus canales; con el **URL/QR de canal** que ya generamos, la fricción baja a cero. Y la **descubribilidad es la virtud**, no un descuido: quien llega físicamente y aprende la frase, entra.

**Settlement, wildcard y secretos: PSK aleatoria de 32 bytes (AES256), nunca por convención.** Su valor entero es que la clave **no se pueda adivinar, solo recibir** — ganada o negociada.

**Riesgo aceptado (alpha):** alguien que adivine la clave pública puede entrar a hacer spam, y rotarla rompería la convención para todos. Se acepta porque el mesh es **local y físico** (el atacante debe estar en rango y la comunidad es identificable) y porque es un alpha. Mitigaciones: **blocklist en el motor** (el nodo-DM ignora comandos de un nodo, protege el estado del juego), *ignore* por nodo en la app (arregla la **molestia**, no el **airtime**), y como salida de emergencia **rotar la convención** (p. ej. añadiendo temporada) re-anunciándola por el bulletin board.

*Corolario:* con una clave compartida por toda la campaña, cualquier cosa que viajara sobre la clave de canal sería legible por todos — **otra razón para que los DMs sigan por PKC**.

### Fases del alpha (interfaz)
**Fase 1 — app stock (decidido).** El alpha se juega con la **app estándar de Meshtastic**. La asignación fija de canales de arriba se eligió precisamente por eso: es la que funciona sin cliente propio. Los playtests validan si la estructura aguanta antes de construir nada encima.

**Fase 2 — considerar una interfaz propia (no decidido).** A evaluar **después** de los playtests, no antes: el valor entero de un cliente propio es **hacer invisible la gestión de canales**, y construir UI para un modelo que aún puede cambiar sería trabajo tirado. Solo con ese cliente tendría sentido reconsiderar el swap libre.

*Sugerencia de implementación (investigada, no elegida):* una **PWA con `@meshtastic/js` sobre Web Bluetooth**. La API de cliente por BLE está documentada (`toradio`/`fromradio`/`fromnum` con protobufs) y los canales se escriben como `ChannelSettings` en **admin messages** — es decir, un cliente propio **sí puede** cambiarlos programáticamente. Existe además un web client oficial open-source (PWA auto-hospedable) como referencia.
- **Caveat decisivo:** Web Bluetooth **no existe en Safari/iOS**; ese camino cubre Android y escritorio, no iPhone. Cubrir iOS exigiría app nativa (esfuerzo mucho mayor + distribución). **El costo real no es el código, es fragmentar la base de jugadores por plataforma.**
- A favor: una PWA se instala una vez con internet y luego **funciona offline**, así que no contradice el juego off-grid; y ser auto-hospedable encaja con la filosofía del proyecto.

## 7. Hardware y energía

- **Nodo-DM portátil autónomo:** SBC de bajo consumo + baterías (p. ej. 18650) + panel solar, transportable.
- **Elegir SBC por vatios, no por CPU** (sobra cómputo). Candidatos: Raspberry Pi Zero 2 W (cómodo, familiar) o placas más frugales (Luckfox / Milk-V Duo; más autonomía, entorno más espartano). *Consumos a verificar contra specs actuales antes de comprar.*
- **Solar:** el punto delicado es el buffer y la protección (cargador/BMS con MPPT, protección de sobredescarga, batería para noches/nublados si semipermanente). Patrón simple para sesiones móviles: cargar en casa, usar el panel para extender.
- **Persistencia transaccional obligatoria:** un nodo solar se quedará sin batería o reiniciará en el campo. Escribir estado a disco de forma transaccional (flush tras cada transición, o SQLite) para que un corte no corrompa inventarios ni pierda la sesión. Trivial dado que el estado es pequeño y estructurado. Mecanismo: abstracción `Store` (ver §12); en el PoC, snapshot JSON atómico; SQLite para producción.
- **Ajustes de red para sesiones densas** (casa/oficina/convención): bajar hop limit (default 3) a 1 (o 0 directo) porque los nodos se oyen de cerca; preset rápido (MediumFast/ShortFast) que reduce tiempo de aire a costa de alcance innecesario en interiores. *Verificar comportamiento de hop limit 0/1 con la versión de firmware usada.*


## 8. Stack técnico

- **Lenguaje: Python** para la primera versión. Razón: minimizar tiempo de desarrollo (la restricción real es tiempo, no vatios), familiaridad, librería oficial de Meshtastic en Python (E/S de radio regalada), agnosticismo de plataforma (mismo código en laptop y SBC).
- **Rust: reconsiderar luego.** Valdría por robustez (nodo desatendido), footprint bajo, binario único, y como aprendizaje — NO principalmente por energía (el proceso está inactivo ~99% del tiempo esperando mensajes; Rust vs Python dormido consume casi lo mismo; manda el SBC y la radio). Si se porta, se traduce un diseño ya probado.
- **Capa de transporte abstracta.** Interfaz que la lógica de juego usa sin saber qué plataforma hay debajo. Primitivas mínimas:
  - `broadcast(location, text)` — enviar al canal de una ubicación.
  - `receive()` — stream de mensajes entrantes; cada mensaje trae node-ID de origen, canal, y **si llegó por canal o por DM**.
  - `send_dm(node, text)` — mensaje directo **fiable** (con ACK). **Necesario, no opcional:** lo usan el onboarding, la creación de personaje y todos los comandos personales (`comprar`, `inventario`, `estado`, consultas). Ver enrutamiento público/privado (§5).
  El núcleo de juego debe poder correr partidas enteras en la terminal (transporte simulado) antes de tocar hardware.
- **Disciplina de arquitectura (mantiene barata la puerta a Rust y hace el motor testeable sin hardware):** separar limpiamente **lógica de juego** (reglas, estado, transiciones; Python puro, sin dependencias de la plataforma de malla) de **capa de transporte** (hablar con el nodo).
- **Tres capas: `engine/` · `host/` · `transport/` (Marco, 2026-09-27).** La revisión de legibilidad encontró la separación rota: el motor importaba `transport/` en 4 módulos y el host (que abre la radio, reconecta y escribe canales) vivía en `engine/mesh_host.py`. Decisión: `engine/` es el juego y no sabe qué es una radio; `host/` es el adaptador (sesión, bucle, plan de canales —hoy calculado en 9 lugares—, aprovisionamiento en vivo, CLI); `transport/` es Meshtastic y el simulador y no sabe qué es el juego. **Meta que protege: portar a otro mesh (p.ej. MeshCore) = un transporte nuevo + su forma de escribir canales, sin tocar el motor.** Una prueba falla si `engine/` importa `transport/` o `meshtastic`. Lo que el motor sí sabe a propósito: que existen canales y su presupuesto (es mecánica de juego, la escasez de salas); lo específico de la radio (claves, slots, PKC, NodeInfo) queda fuera. Costo aceptado: `python -m engine.mesh_host` pasa a `python -m host`.
- **Espacio de nombres `mmmrpg` (2026-09-28, Marco, para publicar en PyPI):** los cuatro paquetes (`engine`, `host`, `transport`, `ui`) se mueven bajo un único paquete `mmmrpg/` (`mmmrpg.engine`, `mmmrpg.host`, `mmmrpg.transport`, `mmmrpg.ui`). Motivo: instalados desde PyPI, nombres genéricos en la raíz de `site-packages` chocarían con otros paquetes; con un solo nombre propio no hay choque posible. Es el paso (1) del camino a PyPI (backlog §2); el comportamiento no cambia: las capas y su regla son las mismas (`tests/test_architecture.py` la sigue haciendo cumplir, ahora con los nombres completos), y los archivos de ejecución (`saves/`, `notes/`, `radio.toml`, `telemetry.csv`, `blocklist.json`) siguen en la raíz del repo. `scripts/`, `tools/`, `tests/` y `content/` se quedan en la raíz. Comandos nuevos: `python -m mmmrpg.engine <campaña>`, `python -m mmmrpg.host <campaña> <puerto>`, `python -m mmmrpg.host.play <campaña>`, `python -m mmmrpg.ui.gm_cockpit …`, `python -m mmmrpg.ui.player_client …`. Los comandos instalables (`mmmrpg-host`…) quedan para el paso (2).
- **Una carpeta por campaña (2026-09-30, Marco):** `content/demo/` es la campaña demo (el ejemplo de referencia de cada mecánica; la usan las pruebas, el explorador y los escenarios RF) y `content/alpha/` es la campaña del alpha, postapocalíptica, en construcción: un esqueleto vacío (plantilla comentada de `campaign.toml` y las carpetas de contenido) más `manual/`, la historia en LaTeX (LuaLaTeX + KOMA `scrbook`, compilada con `latexmk`), con marcas que unen la historia con los ids del TOML (`\sala`, `\pnj`, `\faccion`, `\aventura`, `\flag`) y recuadros de nota de diseño y pendientes. `setup_channels.py` acepta `--campaign` (la demo por defecto) para aprovisionar o generar el QR de otra campaña.
- **Idioma: la infraestructura en inglés, lo que ve el jugador localizable (Marco, 2026-09-27).** Buena etiqueta de proyecto open source: todo lo que es infraestructura va en inglés — código, identificadores, módulos (`ui/cabina.py`/`jugador.py` se renombran), mensajes para el operador, **y el vocabulario que el motor le impone al contenido**: los namespaces de flags que levanta el motor (`vencio.`, `visto_por.`, `abandono.`, `atrapado.`, `hito.`) y el verbo `hitos.` del DSL pasan a inglés (con migración de saves y del contenido demo). Lo que ve el jugador es variable y arranca en español (la alpha es en Costa Rica): comandos, textos del motor (capa `vocab`, con un selector de idioma en vez de importar `vocab_es` en 15 módulos), y el contenido de la campaña. Meta: que traducir una campaña y adoptar el juego en otro país sea simple. Los ids que elige el diseñador en su contenido son suyos.
- **Motor genérico: lo diferido (Marco, 2026-09-27).** *Objetos como mecánica general* (registro `[items]` de campaña, tiendas que solo venden, `take_items` con solvencia, usar/botín/robos con el vocabulario de efectos de las opciones, tipos de equipo declarados por la campaña): **acordado, a diseñar con mucho cuidado** después de la limpieza. *Reglas de la casa* (las 7 estadísticas, daño plano, base 50 de las tiradas enfrentadas): se quedan hasta que una campaña pida otra cosa — hoy no está claro cómo generalizarlas bien. *Reglas que el motor imponía a toda campaña*: `found_when` se evalúa al fundar (si la cadena no está completa, no se funda); los orígenes pueden unir a una facción; el loader rechaza la facción `none` y que una misión y una aventura compartan id (`abandoned.<id>`); los orígenes respetan un orden declarado.
- **Objetos como mecánica general — DISEÑO (Marco, 2026-09-30).** Principio: el motor define las mecánicas (objetos, compra y venta, trueque, equipo, uso, botín, robos); la campaña decide cómo aparecen (una tienda, un árbol que cambia agua por cocos). Decidido:
  1. **Registro de objetos por campaña**: carpeta `items/` (como `npcs/`), archivos con `[[items]]`: `id`, `name`, `description`, y opcionalmente `slot` + `bonus` (equipo) y un bloque `use` (usable). Todo `give_items`, tienda, botín y robo nombra ids de este registro; un objeto puede existir sin estar a la venta (un trofeo).
  2. **Tiendas**: varias, `[[shops]]` en `campaign.toml`, con `id` y `location` (una sala del mundo o de una aventura); cada una declara lo que **vende** (`[[shops.sells]]`: `item`, `price`, `stock` opcional) y lo que **compra** (`[[shops.buys]]`: `item`, `price`). `comprar <objeto>` y el comando nuevo `vender <objeto>` actúan sobre la tienda de la sala donde estás; sin `buys`, esa tienda no compra nada. *(Vender: recomendación de Claude tomada por defecto, revisable.)*
  3. **Cantidades**: repitiendo el id (`give_items = ["agua", "agua"]`); en pantalla «Agua (agua) x2».
  4. **Usar**: el bloque `use` habla el vocabulario de las opciones (efectos, flags, objetos, anuncio, lore) y admite `conditions` (*por defecto de Claude, revisable*); se gasta salvo `consumed = false`; en combate cuesta el turno, como hoy. Efecto nuevo **`hp`**: los PV actuales, sin pasar del máximo — sirve también a un NPC sanador. *Por defecto de Claude, revisable:* fuera del combate `hp` no baja de 1 (un diálogo no mata).
  5. **`take_items`** en las opciones: con la misma regla que el oro — si no llevas todo lo pedido, la opción falla entera, se dice qué falta y se puede reintentar.
  6. **Equipo**: la campaña declara sus tipos (`[equipment] slots = ["arma", ...]`); un objeto equipable tiene `slot` y `bonus` (suma a `attack`, `hit_chance`, `stealth`, `perception` o `initiative` mientras se lleva puesto). **Toda lectura de esas estadísticas incluye lo equipado**: combate, sigilo, percepción, iniciativa y las tiradas de parlamento (resuelve la pregunta del ATQ del parlamento: con arma). Una estadística de defensa queda para después.
  7. **Botín y robos**: una criatura puede soltar objetos (`loot_items`) además de oro, para quien da el golpe final como el oro (*por defecto de Claude, revisable*); una patrulla puede llevarse objetos (`take_items`) además de oro.
  8. **La demo se migra** al formato nuevo (sin compatibilidad con `[shop]`: la alpha aún no tiene contenido); las partidas guardadas migran de formato.
- **Limpieza de la revisión, decisiones de Marco (2026-09-27).** Se retiran: `transport/client.py` y el REPL de `python -m transport` (los cubren `ui` en modo radio y simulado), `scripts/rf_playtest.py` (anterior a HostSession; `rf_party.py` cubre más), `content/poc_adventure.toml` y `sandbox.ipynb`, y `LEGACY_NAMES` de `setup_channels.py` una vez reaprovisionadas las radios. El español que ve el jugador usa **tú** (guía del jugador e interfaces se corrigen). `radio.toml` es la fuente de verdad del organizador: `calibrate.py` **solo aconseja** una potencia (qué poner en `radio.toml`) y ya no escribe en las radios (se quita `--apply`).
- **Contenido de campaña en config files — TOML (decidido).** Parseo casi gratis (nativo en Python 3.11+ vía `tomllib`; en Rust vía `serde`). Convenciones fijadas: **ids en `snake_case` minúscula** para lo que referencia la máquina, y `name`/`title`/`description` para el texto humano; registro global de `[locations.*]` que cada capítulo activa por subconjunto; tienda y monstruos atados a ubicación. **Un archivo por origen** de personaje (`content/demo/origins/<id>.toml`) para mantener plano el anidamiento — es el caso que activa el "formato híbrido" que se preveía aquí (diálogo ramificado). El loader **valida** al cargar (grafo conectado, ids existentes, efectos bien formados) y falla con mensaje claro. **La decisión de arquitectura más importante sigue siendo dibujar bien la frontera motor/contenido:** toda regla que un diseñador pudiera querer cambiar vive en config, no en el binario. Modelo de datos: §12.
- **Idioma: código en inglés, texto player-facing localizable.** Identificadores, comentarios, docstrings, errores de contenido/dev y logs → **inglés** (proyecto open source). El contenido del juego (valores de los TOML) y la UI del jugador (keywords de comandos, ayuda, errores al jugador, narración) → **localizables**; hoy en español (playtests en Costa Rica). La capa localizable vive aparte (p. ej. `mmmrpg/engine/vocab_es.py`), no mezclada con la lógica.
- **Open source.** Elegir licencia desde el commit uno: MIT/Apache-2.0 (adopción) o copyleft/GPL (que las mejoras al motor vuelvan). Considerar licenciar el motor por separado de las campañas de ejemplo, para que la gente publique campañas bajo sus propios términos.

## 9. Prior art / posicionamiento

Existen las piezas, no el conjunto:
- **Bots de Meshtastic con minijuegos:** meshing-around (mesh_bot.py) es lo más maduro — participación por DM/canal, monitoreo de canales, fragmentación automática. Sus juegos son minijuegos sueltos, no un MMORPG persistente. Buen candidato como referencia de primitivas / base sobre la que construir.
- **RPGs de texto multijugador con el diseño deseado** (party, turnos, inventario, tiendas, dungeons, presencia por sala): abundan sobre Discord (EPIC RPG, VibeBot) o como TTRPG con IA (Friends & Fables), pero asumen internet y salas con membresía real.
- **Hueco que llena este proyecto:** cruzar el modelo RPG-por-salas con una malla LoRa off-grid, resolviendo la presencia como autorización en software del DM. No se encontró proyecto público equivalente (no prueba que no exista en privado).

## 10. Pendientes / próximos pasos

Ordenados por dependencia (atacar de arriba abajo):

- [~] **Modelo de datos** — definido en §12 (frontera contenido/runtime: personaje, `[character_start]`, orígenes, estado de mundo). Falta materializarlo en código (Hito 1).
- [~] **Gramática de comandos** — enrutamiento público/privado decidido (§5); verbos del PoC listados (Hito 3). Falta afinar el prefijo (`/dm`) y el formato exacto de respuestas.
- [~] **Mapeo ubicaciones ↔ canales** — entrega decidida: el DM comunica el mapeo por DM y puede empujar nombre+PSK (§5). Falta la asignación concreta de los ≤8 slots físicos a las ubicaciones activas del capítulo actual.
- [ ] **Máquina de turnos:** implementar el reenvío escalonado condicional (1/3, 2/3, expiración) con cancelación al actuar.
- [ ] **Autorización del nodo privilegiado:** definir el mecanismo (node-ID configurado) y documentarlo como decisión de seguridad consciente (§5).
- [x] Formato de archivo de campaña — TOML (§8/§12) + ejemplo mínimo (`content/poc_adventure.toml`, `content/demo/origins/mercenario.toml`).
- [ ] Verificar región Meshtastic para Costa Rica (SUTEL) → US vs ANZ.
- [ ] Verificar límites de firmware (tamaño de payload, hop limit 0/1, comportamiento de canales/DMs) en la versión usada, y el estado del tooling Python para MeshCore si se evalúa esa plataforma.
- [ ] Elegir SBC concreto y dimensionar presupuesto energético contra specs reales.
- [ ] Elegir licencia.

## 11. Plan de ejecución — PoC "micro aventura"

Roadmap paso a paso para el primer artefacto jugable. Pensado para avanzar en **trozos pequeños e independientemente revisables**: cada hito termina en algo que se puede ejecutar y verificar en pocos minutos antes de seguir.

El motor se desarrolla y se testea contra un **transporte simulado** en terminal (rápido, determinista, sin hardware), y la abstracción de transporte (§8) permite hacer el **playtest sobre malla LoRa real** — varios nodos Meshtastic por USB, cada jugador en su terminal — como un simple cambio de implementación, sin tocar la lógica de juego. Ambos caminos son parte del PoC.

### Alcance del PoC

**Dentro:**
- Una campaña de ejemplo con **3 nodos-de-historia**: tienda, taverna y Dungeon (sala del goblin).
- **Crear personaje** por DM: flujo guiado por un origen (grafo de decisiones con efectos + RNG sembrado) + descripción libre del jugador (§13).
- **Comprar equipamiento** en la tienda (economía: oro, stock).
- **Moverse** del pueblo al dungeon (cambio de ubicación = cambio de canal lógico).
- **Combate por turnos** contra un goblin, determinista, con máquina de turnos (reenvío escalonado 1/3–2/3–expiración, cancelación al actuar).
- **Comandos de consulta al DM**: contexto/historia, mirar sala, inventario, stats, y mapeo actual de canales.
- **Presencia = autorización**: el DM ignora comandos cuyo personaje no está en el canal.
- **Multijugador**: 2 jugadores compartiendo canal (prueba mínima del núcleo). Simulados en desarrollo; **2–3 reales en el playtest**. *Reducible a 1 si hace falta desbloquear.*
- **Playtest en malla real**: rig de banco con nodos Meshtastic por USB (DM + jugadores), cada jugador en su terminal vía un **cliente-de-jugador CLI**, sobre RF real. Valida las restricciones del medio (payload, broadcast, pérdida silenciosa, aire) que el simulador oculta.

**Fuera (explícito, para no arrastrarlo):**

- Cálculo de tiempo de aire (§3) — diferido, no bloquea el PoC.
- Solar, persistencia transaccional robusta (un guardado/cargado simple basta), muchas ubicaciones, escalado.
- Contenido generado por LLM offline — el contenido del PoC se escribe a mano.

### Decisiones a fijar antes del Hito 0 (rápidas, algunas ya inclinadas)
- [ ] **Prefijo de comando al DM.** El doc usa `/dm` provisional; confirmar o cambiar (§5, nota de colisión).
- [ ] **Formato de contenido:** TOML para empezar (§8). Confirmar.
- [ ] **Versión de Python** y gestor de entorno (venv estándar).
- [ ] **Licencia placeholder** para el commit uno (§8): decidir o dejar `LICENSE` pendiente marcado.

### Convención de trabajo por hito
Cada hito tiene: **objetivo**, **pasos**, **listo cuando** (criterio verificable), y **⛳ checkpoint** (punto donde paro y revisas antes de seguir). La lógica pura (parser, combate, transiciones) lleva un test mínimo para no depender de replays manuales; la REPL simulada es el banco de pruebas manual.

---

#### Hito 0 — Andamiaje del repo
**Objetivo:** estructura de proyecto que respeta la frontera motor/contenido (§8) y la separación lógica/transporte.
- [x] Layout: `engine/` (lógica pura), `transport/` (interfaz + simulado — Hito 2), `content/` (config), `tests/`, y runner CLI (`engine/__main__.py`).
- [x] `pyproject.toml` (con config de pytest), `.gitignore`, `LICENSE`, README.
- [x] Runner que arranca y sale limpio.
- **Listo cuando:** ✅ `python -m engine content/poc_adventure.toml` corre sin error (imprime un resumen del mundo). *(Módulo `engine`, no `mmmrpg`, para encajar en el layout plano.)*
- **⛳ checkpoint:** revisar layout y nombres antes de poner lógica.

#### Hito 1 — Modelo de datos y carga de contenido
**Objetivo:** aquí vive la frontera motor/contenido. Definir qué es *estado de mundo* (runtime) vs *contenido de campaña* (config).
- [x] **Contenido (config):** modelo en `engine/model.py` (Campaign, Chapter, Edge, Location, Shop, Monster, CharacterStart, Origin…) + `content/poc_adventure.toml` y `content/demo/origins/{mercenario,clero}.toml`.
- [~] **Estado runtime:** `Character` y `PendingInteraction` (§12) se materializan cuando se usen (dispatcher, Hito 4), para no dejar código muerto.
- [x] **Loader + validación** (`engine/loader.py`): carga campaña y orígenes; falla con `ContentError` legible (grafo conectado, ids existentes, efectos bien formados).
- [x] Ejemplo mínimo jugable escrito y validado.
- **Listo cuando:** ✅ el loader carga campaña + orígenes; 5 tests en verde (carga OK + arista rota / efecto mal formado / archivo faltante).
- **⛳ checkpoint:** revisar dónde cae cada campo (motor vs config) — es la decisión arquitectónica nº1.

#### Hito 2 — Interfaz de transporte + transporte simulado (banco de pruebas)
**Objetivo:** primitivas mínimas del §8, y una REPL para "jugar" en terminal simulando varios nodos/canales.
- [x] Interfaz abstracta `Transport` (`transport/base.py`): `broadcast(location, text)`, `send_dm(node, text)` **fiable**, `receive()` (drena `Message`).
- [x] Sobre de mensaje: `Message(sender, kind, channel, to, text)` — `kind` distingue canal vs DM.
- [x] Transporte simulado `SimTransport` + REPL (`python -m transport`): tecleas como distintos nodos en canal o por DM y ves el enrutamiento; `!say`/`!dm` simulan al motor.
- **Listo cuando:** ✅ la REPL enruta J1/J2 en canal, DM al motor y salidas del motor; 8 tests de transporte verdes (13 en total).
- **⛳ checkpoint:** confirmar que la interfaz es suficiente y agnóstica (nada filtra detalles de Meshtastic al motor). Es el contrato que el transporte real del Hito 8 implementará sin cambiar el motor.

#### Hito 3 — Gramática de comandos y parser
**Objetivo:** sintaxis compacta con prefijo, y parseo puro y testeable (§10).
- [x] Verbos del PoC (ids canónicos en inglés; keywords ES en `engine/vocab_es.py`): create, look, status, inventory, move, buy, attack, help.
- [x] **Prefijo (§5):** en canal el comando lleva `!` (si no, es charla y se ignora); por DM el mensaje entero es comando (el `!` se tolera). Enrutamiento por verbo (DM / canal / any) en `VERBS`.
- [x] Parser puro `parse_command(text, source)` (`engine/commands.py`) → `("command", Command) | ("chat" | "empty" | "error", …)`.
- [~] Formato de respuestas (voz del DM, textos cortos): se define al generarlas, en el dispatcher (Hito 4).
- **Listo cuando:** ✅ 11 tests de comandos (24 en total); demo `python -m engine.commands`.
- **⛳ checkpoint:** revisar la gramática completa de un vistazo (es lo que el jugador teclea de verdad).

#### Hito 4 — Núcleo del motor: despacho y comandos no-combate (primer jugable)
**Objetivo:** conectar parser + estado + transporte; presencia-como-autorización.
- [ ] Despachador: (comando parseado + estado + node emisor) → nuevo estado + mensajes salientes.
- [ ] **Enforcement de presencia:** ignorar comandos cuyo personaje no está en el canal del mensaje.
- [ ] Implementar: **`crear` como flujo guiado por DM** (§13: caminar el grafo del origen, aplicar efectos con RNG sembrado, `PendingInteraction`), `mirar`, `estado`, `inventario`, `ir` (cambia ubicación lógica; el DM responde el mapeo de canal vigente). Comandos personales por DM (§5).
- **Listo cuando:** en la REPL puedo crear un personaje, mirar la plaza, ver mis stats y moverme entre ubicaciones; un comando fuera de mi canal es ignorado.
- **⛳ checkpoint:** primera sesión jugable end-to-end (sin economía ni combate). Revisar sensación de los comandos.

#### Hito 5 — Tienda y economía
**Objetivo:** slice vertical de compra (está explícito en el alcance).
- [x] Estado de tienda: stock inicial en config (`ShopItem.stock`, None = ilimitado), stock vivo en `WorldState.shop_stock`; oro del personaje.
- [x] `comprar` (`_handle_buy`): exige estar en la ubicación de la tienda; valida objeto/stock/oro; añade al inventario y descuenta oro y stock; errores legibles.
- [x] La tienda se ve con `mirar` (wares con id/precio/stock); el inventario muestra nombres.
- **Listo cuando:** ✅ compro en la tienda, aparece en inventario y baja el oro; agotado / sin oro / objeto inexistente dan mensaje corto. 8 tests (77 total).
- **⛳ checkpoint:** revisar economía y textos antes de meter combate.

#### Hito 6 — Combate y máquina de turnos
**Objetivo:** el hito grande. Combate determinista + reenvío escalonado condicional (§5).
- [x] Resolución determinista (`engine/combat.py`): d100 vs `hit_chance`, daño, hp, IA mínima del goblin, victoria/derrota, loot al matar. RNG sembrado (`WorldState.combat_roll`).
- [x] `atacar` como transición de turno; fuera de turno se rechaza («no es tu turno» por DM).
- [x] **Máquina de turnos:** anuncio en canal con deadline; reenvío a 1/3 y 2/3 (tiempo restante); expiración pasa el turno; cancelación de reenvíos al actuar.
- [x] **Reloj inyectable** (`now` como parámetro de `handle_message`/`tick`) → reenvíos/expiración deterministas y testeables sin esperar.
- [x] Turno de monstruo automático; multijugador (orden de turno = players presentes + monstruos).
- **Listo cuando:** ✅ tests deterministas cubren victoria, derrota, reenvíos 1/3–2/3, expiración y cancelación al actuar; 12 tests de combate/turnos (91 total).
- **⛳ checkpoint:** revisar el ritmo de los reenvíos y la legibilidad de la narración de combate.

#### Hito 7 — Grafo de historia + playthrough integrado (PoC "listo")
**Objetivo:** cablear el mecanismo del grafo (§6) aunque sean pocos nodos-de-historia, y validar la aventura completa.
- [x] Evaluación de aristas (`engine/story.py`): DSL de condiciones (`monster_dead.<id>`, `party_at.<loc>`, `party_defeated`; desconocidas = false); tras cada comando se dispara la primera arista lista → salto de capítulo, reubicando al grupo y anunciando el nuevo capítulo/contexto por DM.
- [x] Recorrido completo: crear → comprar espada → `ir entrada` (→ dungeon) → matar al goblin (→ victoria).
- [x] Sesión canónica reproducible como test de regresión end-to-end (`test_canonical_playthrough`).
- **Listo cuando:** ✅ el playthrough completo corre en terminal y como test; el salto de capítulo recicla ubicaciones. 8 tests de story (104 total).
- **⛳ checkpoint:** **motor jugable end-to-end en simulador.** A partir de aquí, el playtest en malla real (Hito 8).

#### Hito 8 — Playtest en malla real (cierra el PoC)
**Objetivo:** implementar la interfaz de transporte del Hito 2 contra Meshtastic real y jugar la micro aventura sobre RF, sin tocar la lógica del motor — prueba de que la abstracción funciona y de que el diseño aguanta las restricciones reales del medio.

**Prerequisitos (bloqueantes, cerrar antes de transmitir):**
- [x] **Región: US** confirmada (915 MHz, legal en CR).
- [~] **Límites de firmware** (payload, hop limit, canales) — se observan sobre la marcha en el rig.
- [x] Nodos en mano y **provisionados** con el pool de canales de juego (`scripts/setup_channels.py`, idempotente; nunca toca el canal 0/LongFast).

**Pasos:**
- [x] **Transporte Meshtastic real** (`transport/meshtastic_transport.py`): `broadcast`/`send_dm`/`receive` sobre `SerialInterface`, detrás de la misma interfaz del Hito 2 — **el motor no cambia** (107 tests del sim intactos). Broadcast (nunca canal 0) y DM (por canal de juego compartido; PKC aún no intercambia claves) validados sobre RF.
- [x] **Nodo-DM** (`engine/mesh_host.py`): corre el motor sobre el transporte real, con reciclaje de canales por-capítulo. El envío en un salto de capítulo usa `transition_aware_send`: emite bajo la **unión** del mapa viejo y el nuevo, para que el feedback de la sala que dejas (p.ej. `Goblin cae`/`¡Victoria!`) **y** el scene-set de la sala nueva lleguen ambos, y luego se asienta en el mapa nuevo para el enrutamiento de entrada.
- [x] **Cliente-de-jugador CLI** (`transport/client.py`): comandos personales por DM, canal para combate/chat, impresión en hilo de fondo.
- [x] **Rig de banco:** la aventura completa (crear → comprar → bajar → **combatir al goblin** → victoria) se jugó de punta a punta sobre RF real con el motor sin cambios (`scripts/rf_playtest.py`).
- [x] **Cortesía de aire:** `MeshtasticTransport(send_gap=...)` espacia nuestras transmisiones un mínimo de segundos (banco: 3 s) para no saturar la banda LoRa compartida — ni la nuestra ni la de otros mesheros.
- **Bug raíz encontrado y corregido:** los DMs llegaban pero **ningún broadcast de canal** subía al motor. Causa: `BROADCAST_NUM` estaba **sin definir** en `_on_receive`, así que cualquier paquete no-DM lanzaba `NameError` y se descartaba (los DMs retornaban antes, por eso funcionaban). El síntoma engañaba a "desensibilización por proximidad": el radio **sí** recibía y almacenaba los broadcasts (se volcaban al reconectar un cliente) — el RF siempre estuvo bien. Lección: el radio guarda y **reproduce** su historial al cliente que se conecta; un DM addressed+ACK es robusto (reintenta, PKC), un broadcast es un disparo único sin ACK.
- **Listo cuando:** ~~el playthrough completo se juega sobre malla real~~ ✅ — restricciones reales anotadas: latencia de ~2–6 s por salto, aire compartido muy cargado por la malla pública local (conviene el `send_gap`), y los DMs salen por PKC (canal 0/PKI) en cuanto hay clave pública, lo que los hace más fiables que los broadcasts.
- **Pasada de code review (corregidos):**
  - **Salto de capítulo tragaba respuestas de la sala anterior** (el remap iba antes del envío) → `transition_aware_send` con envío por unión de mapas (test de regresión en `tests/test_mesh_host.py`).
  - **DM en texto plano por canal 0/LongFast se aceptaba como comando** → solo se acepta un DM cifrado por PKC o llegado por canal de juego; el texto plano por LongFast se ignora.
  - **Aprovisionamiento desalineado** (`setup_channels.py` escribía en el primer slot libre) → escribe en los índices exactos [2,3,4,5] del runtime y **verifica el PSK**, no solo el nombre; se niega a pisar un canal ajeno.
  - **`send_gap` no llegaba a producción** → el nodo-DM y el cliente lo pasan (fuente única en `transport/channels.py`).
  - **Robustez del transporte:** guard de `packet["from"]` ausente (evita que el hilo lector muera), lock del mapa de canales (carrera main/lector), y aviso al truncar si un capítulo tiene más salas activas que canales.
  - **Limpieza:** `overnight_rf_test.py` (copia ~95% de `rf_playtest.py`) eliminado; el runner comparte los helpers del host; constantes de canal unificadas.
  - **Validación:** el fix del salto de capítulo (#1) se **confirmó sobre RF real** — el player recibe `Goblin cae`/botín/`¡Victoria!` en el golpe mortal (antes se descartaban). El resto de fixes se cubren con unit tests (110 en verde, incl. regresión en `tests/test_mesh_host.py`).
  - **Diferido (no reproducible en este banco, documentado a propósito):**
    - *Guard de DM texto-plano por canal 0 (#2):* correcto por inspección; validarlo requiere un nodo hostil externo que emita un DM en claro por LongFast.
    - *Aprovisionamiento en índices exactos (#3):* nuestras radios ya están en 2-5, así que el camino de "radio de fábrica" (primer slot libre = 1) no se ejercita aquí; se probaría con una radio virgen.
    - *Resend de DM a nivel de aplicación (#6):* hoy se apoya en el ARQ del firmware (`wantAck` reintenta hasta el ACK); el runner de test hace resend propio, producción no.
- **⛳ checkpoint:** **PoC terminado.** ✅ Revisada la experiencia real; el resultado fue el refactor a mundo persistente + aventuras instanciadas (14.1) y la **Fase 1 del alpha**, cuyo plan de ejecución continúa la numeración de hitos en **§15**.

---

## 12. Modelo de datos (frontera contenido / runtime)

La frontera motor/contenido (§8) se concreta en **tres categorías**, y saber en cuál cae cada dato es la decisión de diseño nº1:

1. **Esquema (la forma).** Qué campos existen y de qué tipo. Vive en el **código del motor** (structs/dataclasses). El diseñador no lo declara ni lo cambia; el motor no sabría qué hacer con un campo inventado.
2. **Valores de arranque / knobs de balance.** Los números iniciales de *esta* campaña. Viven en **config** y son concretos a propósito (son la decisión de diseño). Ej.: `[character_start]` con `max_hp`, `gold`, `attack`, `hit_chance`, y un `default_description` de relleno.
3. **Datos de instancia.** Lo propio de cada jugador/partida, capturado en runtime y persistido. Ej.: `name`, `description`, hp actual, oro, inventario, ubicación, `creation_seed`.

### Personaje
- **En config (`[character_start]`):** solo categoría 2 — stats base compartidos por todos + `default_description`.
- **En runtime (`Character`):** `name` (input del jugador), `description` (texto libre del jugador: identidad, motivaciones — categoría 3), `backstory[]` (líneas de *sucesos* acumuladas en la creación, §13), `hp`/`max_hp`, `gold`, `attack`, `hit_chance`, `location`, `inventory[]`, y `creation_seed` (semilla RNG persistida, §4).
- **Por qué `name`/`description` no van en config:** un valor fijo ahí haría que *todos* los personajes nazcan iguales; son identidad, y la identidad es lo que distingue a dos jugadores que eligieron el mismo camino.

### Estado de mundo (runtime)
Ocupación por ubicación (quién está dónde — base de la presencia-como-autorización, §5), nodo-de-historia actual, estado de turno (§5), `PendingInteraction` por jugador (§5) y el estado de economía (stock de tienda). Todo pequeño y estructurado → persistencia transaccional trivial (§7).

### Contenido (config)
Campaña (`content/poc_adventure.toml`): capítulos/grafo, `[locations.*]`, `[character_start]`, `[shop]`, `[[monsters]]`. Orígenes de personaje, uno por archivo (`content/demo/origins/<id>.toml`, §13). Convenciones e ids: §8.

### Persistencia (estado de runtime → `Store`)
El estado de runtime se persiste detrás de una abstracción **`Store`** (mismo patrón que el transporte: interfaz + backend intercambiable); la lógica de juego nunca habla con el almacenamiento directamente — trabaja sobre `WorldState` en memoria, y el `Store` carga al arrancar y guarda tras cada transición.

- **Qué se persiste:** solo runtime (personajes, capítulo actual, interacciones pendientes, y más adelante estado de turno / stock de tienda). El **contenido** (campaña, orígenes) vive en los TOML y se recarga al bootear — no se guarda.
- **Backend del PoC:** snapshot **JSON atómico** (escritura a temporal + `os.replace`). Un único escritor (el nodo-DM), estado pequeño y estructurado → suficiente, y legible/editable a ojo. **SQLite** queda documentado como backend de producción, enchufable tras la misma interfaz cuando el nodo salga al campo.
- **Portabilidad (objetivo de diseño):** una partida guardada es un archivo portable. El save es **relativo al contenido** (referencia capítulos/objetos/orígenes por id) y lleva el identificador de la campaña a la que pertenece; al cargar se valida contra el contenido para no mezclar. Portar una partida = llevar el bundle de contenido (TOML) + el save. Esto habilita continuar en otro nodo, descargar campañas ya empezadas, y **one-shots** con un save inicial escrito a mano (todo definido de antemano).

**Decisiones del Hito 9 (fijadas al implementar):**
- **Identidad de campaña = campo `id` explícito** en `[campaign]` (snake_case, como todo lo que referencia la máquina). No se deriva del `name` (texto humano, editable sin romper saves) ni del nombre de archivo (renombrar el archivo no debe invalidar partidas).
- **Carga estricta:** un save de otra campaña o con una referencia rota (objeto/sala/aventura/origen que ya no existe en el contenido) **falla con mensaje claro** nombrando la referencia exacta, en vez de limpiar en silencio. En alpha, arreglar el save a mano o resetear es aceptable; esconder el error no. El save lleva `save_format` versionado para poder migrar después. **Excepción (Marco, 2026-09-25):** una conversación a medias que ya no calza con el contenido se **cierra con un aviso** en el log del host en vez de rechazar el save. Lo que la tumbó en vivo fue editar las opciones de Roque mientras Marco hablaba con él. Una conversación no vale nada y rehacerla cuesta un `hablar`; todo lo que tiene valor sigue estricto.
- **Turnos a través de un reinicio:** el deadline de turno es reloj de pared y habrá vencido al relanzar. Al cargar, el turno vigente se **re-arma con deadline fresco y se re-anuncia** en el canal — la caída del nodo no fue culpa del jugador, nadie pierde su turno por un reinicio. Por eso `deadline`/`reminders` no se persisten.
- **Qué NO se persiste además del contenido:** la configuración operativa del host (blocklist, etiquetas de canal). Es config del despliegue, no estado del mundo; viaja con el nodo, no con la partida.

## 13. Creación de personaje

La creación es una mecánica de rol de primera clase, no un delta fijo: el jugador construye su personaje **eligiendo a través de una pequeña historia** (inspiración: Fear & Hunger). Ocurre por DM (§5), antes de "nacer" en la ubicación inicial.

### Un origen es un grafo de decisiones
Mismo patrón que el grafo de historia (§6): nodos = *prompts* del DM, aristas = *opciones* del jugador. Cada opción carga **efectos** (deltas de stats) y una línea de **lore**, y apunta al siguiente paso (`next`); una opción sin `next` termina la creación. Se entra por `start`. Un archivo por origen (`content/demo/origins/<id>.toml`).

### Efectos y azar
Un efecto se escribe `"<signo><valor>"` con valor entero (`"+2"`, `"-1"`) o dado (`"+1d4"`). Las tiradas usan el `creation_seed` del personaje → reproducibles (§4). El loader valida que cada stat exista y cada efecto esté bien formado.

### Narrar sucesos, no personalidad
El `lore` de las opciones describe **hechos y consecuencias** ("Escapaste con la bolsa y una cicatriz nueva"), **no** rasgos internos ("eres un cobarde"). El árbol aporta el *qué pasó* (→ `backstory[]`); el jugador aporta el *quién es* mediante su `description` libre. Así dos jugadores con el mismo camino no quedan clonados. Si el jugador no escribe descripción, se usa `default_description`.

### Flujo (por DM, con `PendingInteraction`)
1. `crear <nombre>` → el DM crea el borrador (nombre + `creation_seed`) y **lista los orígenes**.
2. El jugador elige origen → se entra por `start` y se muestran prompt + opciones.
3. Por cada paso, el jugador elige una opción → se registran sus `effects` y su `lore`; se salta a `next`. Sin `next` → termina el árbol.
4. **Al final** se pide la `description` libre (opcional). Se pide *última* a propósito, para que la inspire el backstory recién construido.
5. **Finaliza:** se aplican todos los `effects` registrados con el RNG sembrado (reproducible), se compone el `backstory`, y el personaje **nace** en la ubicación inicial — anuncio público en el canal + stats por DM.

### Muerte y reaparición
Un personaje muerto (hp ≤ 0) deja de aceptar acciones: el DM **ignora todas sus acciones de personaje** (atacar, moverse, comprar…) en una **sola puerta** del dispatcher — por eso las acciones individuales no chequean la vida. El jugador simplemente vuelve a `crear` un personaje, que reemplaza al muerto; `ayuda` sigue disponible. (La vida es una variable de personaje, no de jugador: el mismo nodo puede volver a jugar creando de nuevo.)

### Alcance en el PoC
Construir el **mecanismo** (caminar el grafo + efectos + RNG sembrado + `PendingInteraction`) con **contenido mínimo**: 2 orígenes, 2–3 pasos, 2 opciones por paso. Clases/point-buy elaborados = iteración posterior (añadir archivos, no rediseñar).

---

## 14. Ideas y backlog

Repositorio de ideas con su razonamiento. Cada una lleva **estado**: implementada, comprometida a la Fase 1 del alpha (§15), o sin comprometer. Aquí vive el **qué y el porqué**; el **en qué orden y cuándo está listo** vive en §15.

---

### 14.1 — Implementado

#### Mundo persistente + aventuras instanciadas (estructura open/close híbrida) — ✅ IMPLEMENTADO
Inspirado en los PBM (play-by-mail), que se dividen en *open-ended* (mundo que no termina) y *close-ended* (aventuras con condiciones de victoria). No hay que elegir una: **un mundo persistente abierto, con aventuras cerradas instanciadas encima.**

- **Mundo (open-ended) = mapa.** Topología plana y estable de ubicaciones (plaza, tienda, taberna…) que siempre existen. **Sin grafo de capítulos, sin condición de victoria.** Es el hub donde los jugadores entran, socializan, hacen quests pequeños, hablan con NPCs y se enteran de la historia.
- **Aventura (close-ended) = grafo narrativo.** Exactamente el motor de grafo: capítulos, condiciones, victoria/derrota, canales reciclados. Se **instancia**, corre y termina; se **lanza desde el mundo y devuelve a él**.
- **Historia overarching: emergente**, no un grafo — la secuencia de aventuras que corren + los flags persistentes que dejan + NPCs/bulletin board que las reflejan (una campaña viva).

**Modularidad (estilo módulo de D&D):** una aventura es un bundle de contenido enchufable — te descargas una que diseñó alguien (o el admin) y la conectas a un mundo ya existente.

**Estacionalidad:** el GM anuncia (broadcast o bulletin board en el pueblo) qué aventura correrá y cuándo, y la corre hasta el desenlace (se logre la victoria o no).

**Estado del código:** `World` / `Adventure` / `Encounter` en `mmmrpg/engine/model.py`; instancias con roster propio en `mmmrpg/engine/state.py`; contenido separado en `campaign.toml` + `bestiary/*.toml` (definiciones) + `adventures/*.toml` (grafo + placement).

**Lo único que falta para que sea jugable de punta a punta: la puerta de entrada.** Hoy `admit()` no tiene quién lo llame, a propósito — la entrada debe ser un prólogo diegético (14.2), no un comando. Es el primer bloqueante de la Fase 1.

---

### 14.2 — Comprometido a la Fase 1 del alpha

#### Un solo motor de interacción: creación · tutorial · prólogo · NPCs — *Fase 1, Hito 10* ⭐
Cuatro cosas que parecían sistemas distintos son **la misma primitiva**: un grafo de opciones definido por contenido, guiado por DM, con tiradas sembradas, que produce estado y termina colocando al jugador en algún lado.

- **Creación de personaje** (§13) — ya implementada como grafo de orígenes. Es el prototipo del que salen las otras tres.
- **Tutorial-backstory** — una micro-aventura sin canales que termina soltándote en el mundo.
- **Prólogo de entrada a una aventura** — el gancho diegético; termina colocándote en uno de los 2 canales de aventura.
- **Diálogo con NPC** — ramificado, con efectos y condiciones.

Construirlas por separado sería escribir cuatro veces el mismo caminador de grafos, con cuatro schemas de contenido distintos que después habría que reconciliar. **Decisión: generalizar el grafo de orígenes de §13 a un motor de interacción único**, y que los cuatro usos sean *contenido* sobre él.

**Lo que el motor gana sobre §13:**
- **Condiciones en las opciones** — el mismo DSL de flags del grafo de historia, así que una opción puede exigir un flag, un objeto o una membresía. Condición desconocida = falsa (§6), como en el grafo.
- **Efectos que no son solo stats** — girar flags, dar objetos, otorgar membresía de facción y **entregar un canal** (nombre + PSK por DM).
- **Terminaciones que colocan al jugador** — nacer en el mundo, entrar a un canal de aventura, volver al mundo.

**Consecuencias:**
- **Un NPC es contenido colocado**, igual que un monstruo: definición en su propio TOML + placement en una sala (`Encounter` ya es exactamente ese patrón). `hablar <npc>` entra a su grafo.
- **El NPC es el vehículo natural del gancho:** hablás con él → gira un flag → se abre la aventura. Diálogo de NPC y entrada a aventura **convergen en la misma máquina**; sigue sin haber ningún comando `unirse`.
- **Es también el vehículo de casi toda la capa social:** dar sidequests, reclutar para una facción, servir de bulletin board, vender.
- **El schema hay que congelarlo antes de escribir contenido**, porque el tutorial, los NPCs y los prólogos se escriben todos contra él. Por eso este es el hito que abre el track de campaña (§15).

#### Tutorial jugable por DM, que además *es* tu backstory — *Fase 1, Hito 10 + contenido*
Al crear personaje, ofrecerle (opcional) una **microaventura de tutorial que transcurre entera en los mensajes directos** con el nodo-DM. Al terminarla, el personaje aparece en el canal inicial del mundo, como hasta ahora.

**Por qué encaja tan bien:**
- **Cuesta cero canales.** Con un presupuesto de 7 slots sin holgura (§6), un tutorial que vive solo en DMs no sacrifica nada. Es la regla «canales para lo ambiental, DMs para lo personal» llevada a su conclusión.
- **Contiene el ruido del novato:** quien tantea comandos no spamea los canales del mundo — mejor para él (no hace el ridículo en público) y para el airtime de todos.
- **Corre sobre el transporte fiable.** Los DMs llevan ARQ/reintentos del firmware; los broadcasts son disparo único sin ACK (§11). La **primera experiencia — la que decide si alguien sigue jugando — viaja por el camino más confiable que tenemos.**
- **Reusa maquinaria existente:** la creación ya es un flujo guiado por DM con estados (`PendingCreation`, elegir origen, describir).
- **Es una Aventura mínima:** cerrada, con final, previa al mundo abierto — el mismo modelo World/Adventure, con cero canales. **Valida el modelo** en vez de ser un caso especial.

**El tutorial *es* el backstory (y define los stats).** En vez de elegir un origen de un menú, lo **juegas**: cómo actúes en la microaventura determina tus stats iniciales y las líneas de backstory. Es la evolución natural del sistema de orígenes (§13) — la misma maquinaria de `effects` + `backstory[]`, pero **vivida en vez de seleccionada**. Tu historia deja de ser algo que escogiste de una lista y pasa a ser algo que te pasó.
- **Mantener el principio de trade-off, no de mejora.** Los orígenes actuales ya intercambian (ATQ +2 / PV máx +1d4; Oro +10 / PREC −5). Si jugar «bien» diera stats estrictamente mejores, aparecerían min-maxers repitiendo el tutorial. Los desenlaces deben hacerte **distinto**, no **mejor**.
- **Opcional de verdad:** quien lo salte cae al flujo de menú actual (misma maquinaria, menos inmersión), de modo que saltarlo no sea una penalización.
- Sigue siendo **determinista y reproducible**: tiradas con semilla y `creation_seed` (§4).

**El traspaso al mundo es el momento de entregar los canales.** El acto final del tutorial es darle al jugador la PSK de convención + los nombres de los canales del mundo (§6) y soltarlo: *«ahora saluda en la plaza»*. Así el tutorial **es** el onboarding de canales que promete §5 — y ese último paso es también donde se **practica** el split DM/canal, que por DM solo se puede contar.

**A cuidar:** que sea **corto** (cada paso es un round-trip de 3-30 s por RF, y el payload son ~200 bytes: enseñar **haciendo**, no con parrafadas), y escrito como **contenido** (una aventura con id especial), no hardcodeado en el motor — así cada campaña tematiza el suyo y se respeta la frontera motor/contenido (§8).

#### Entrar a una aventura: el gancho es la puerta — *Fase 1, Hitos 10–11*
A nadie se le mete en una aventura sin que se la gane. La entrada es un **gancho diegético**, diseñado de forma **idiosincrática para cada aventura** — hablar con un NPC, encontrar un mapa del tesoro en el bosque, presenciar un robo y decidir perseguir al ladrón. No un comando estándar.

**Definido por contenido, no por el motor.** La aventura declara su **condición de entrada** y el motor solo la evalúa — el mismo DSL de condiciones del grafo. Como una condición desconocida **evalúa a falso** (§6), el contenido puede llevar ganchos que el motor todavía no sabe evaluar sin romper nada.

**Dos niveles: la llave compra *oír*, la entrada compra *actuar*.**
- Tener la PSK te deja **escuchar** el canal de la aventura. Así la llave conserva valor en la economía, y filtrarla es una **traición real**: metiste espías.
- Solo pasar el gancho hace que el motor te **coloque**: turno, participación, victoria. **Tener el canal es necesario pero no suficiente.**
- El porqué es decisivo: si la llave bastara, **una sola publicación de la PSK en el canal del pueblo anularía el gancho diseñado** y toda la entrada idiosincrática se volvería bypasseable con un mensaje.

**La moneda es la información, no la llave.** Quien descubre el gancho tiene que **explicar cómo se llega** — algo que solo se transmite hablando, que exige interacción social, y que **puede ser erróneo o mentira**. Pasar un string no es diplomacia; explicar un camino sí.

**La entrada es en sí una microaventura (prólogo).** Las decisiones y los dados del gancho definen:
- **En cuál de los dos canales de aventura entrás** — lo que le da **sentido narrativo al presupuesto de 2 slots**: dejan de ser «dos salas» y pasan a ser **dos aproximaciones** (infiltración sigilosa vs. asalto frontal). La restricción física se vuelve estructura dramática.
- Si llegás con **equipo o conocimiento extra**, que podés **compartir o callarte** — asimetría de información *dentro* del propio party, combustible directo para la diplomacia.

**Es la misma maquinaria que el tutorial-como-backstory** y que el diálogo de NPCs: guiado por DM, sin canales, opciones + dados con semilla, produce estado y termina **colocándote en un canal**. Se construye una vez y sirve para las cuatro cosas.

**Consecuencias prácticas:**
- **Prólogos cortos:** cada jugador corre el suyo y cada paso es un round-trip por RF.
- El motor necesita **membresía de aventura por jugador** (quién fue admitido, en qué punto de entrada, con qué estado) en vez del `current_chapter` global.
- **Cada aventura lleva su propia frase-clave**, no la de la campaña: los 2 slots se reciclan entre aventuras, y si compartieran clave, los que jugaron la anterior podrían escuchar la siguiente.

#### Los canales como economía (convertir la restricción en mecánica) — *Fase 1, Hito 13*
Nuestra limitante más dura es el tope de canales por radio (~7 secundarios). Antes de intentar eliminarla, dos precisiones y una inversión estratégica.

**El cap limita cuántos canales puedes *escuchar a la vez*, no cuántos lugares pueden existir.** Y hay una vía de escape que no consume slots: **los DMs**. El nodo-DM puede servir un lugar mandando N unicasts a los presentes en vez de 1 broadcast — cuesta airtime (ver el coste de aire del sigilo), pero significa que **«importante» no implica «tiene canal»**. De ahí la regla:

> **Canales para lo ambiental/social/difundido; DMs para lo personal y para todo lo urgente.**

**Inversión estratégica — el cap puede ser un activo, no un bug.** Si adoptamos la economía de canales, la escasez *es* la mecánica: subir el tope de 7 a N la destruiría. Cuidado con correr a eliminar la restricción sobre la que se apoya el mejor mecanismo social del juego. (Y si algún día se evalúa cambiar de firmware: la frontera de transporte hace el cambio posible, pero el verdadero lock-in no es el firmware — **es la app del jugador**.)

**Tres formas de repartir los slots:**
- **A — Asignación fija** (p.ej. 3 mundo + 2 aventura + 1 settlement + 1 wildcard). Predecible, sin carga cognitiva, todo lo importante siempre audible. Colapsar el mundo a 3 **es una ventaja**: la escasez de lugares **concentra a la gente**, y con pocos jugadores un mundo amplio los dispersa en salas vacías. *Contra:* rígida; no escala a varios settlements ni a aventuras concurrentes. **Adoptada como línea base del alpha (§6).**
- **B — Swap libre**, el jugador cambia canales a voluntad y se pierde el chatter de los que no tiene. Temáticamente fuerte: hace que la **información sea escasa y social** («¿qué me perdí?» se vuelve una razón para hablar). *Contra:* la fricción operativa de reconfigurar la radio a mano es alta y cae sobre el jugador casual. **Viable solo si el cliente aplica los canales automáticamente.** Adoptar su *filosofía* (perderse cosas está bien) sin su *impuesto* (config manual).
- **C — Canales como mecánica y economía.** Cada canal es un recurso del juego. Canales secretos que se negocian como mercancía, se revelan a cambio de dinero/recursos, y quien filtra una clave queda marcado como *snitch*: nadie negocia con él o le cobran más.

**Por qué C es la más fuerte:**
- **Convierte la limitación más dura del medio en el contenido central**, en vez de tolerarla.
- **Fabrica asimetría de información estructural** — la materia prima de la diplomacia PBM — sin simularla: sale sola de la escasez de slots.
- **El secreto es criptográficamente real.** En casi todo juego la «información secreta» es una ficción que el servidor hace cumplir; aquí un canal secreto es un **PSK de verdad** que determina físicamente qué puede oír tu radio. Filtrar una clave es un acto real e irreversible.
- **El castigo al snitch es social y auto-aplicado**: casi no requiere código.

**Cabos de C:**
- **Rotación de claves:** filtrada una clave, el remedio es rotar el PSK y repartirlo solo a los leales. Gran momento dramático, pero **necesita herramienta** (rotar + redistribuir). Con settlements atados a la membresía, esa herramienta es **portante ya en el alpha** (§6), no un extra.
- **Piso de entrada:** debe existir siempre un canal público garantizado, o la economía cierra la puerta a los jugadores nuevos.
- **Fugas fuera de banda:** se pasarán PSKs por otros medios y no se puede impedir. **Está bien** — la sanción es social, no técnica: **no construir DRM**.
- **Punto estructural:** **C no resuelve el cap, lo monetiza.** Los canales secretos siguen ocupando slots. **C es una capa encima de A o B, no una alternativa**: A/B responden *cómo repartimos* los canales, C responde *qué significan*.

**Dirección adoptada:** **A como base + C encima + la filosofía de B**, todo apoyado en la regla canales/DMs.

#### Setting post-apocalíptico: supervivencia, facciones y settlements — *Fase 1, Hitos 12 y 14*
Da contenido concreto a la estructura híbrida. Parte de una observación de los PBM (*Paper Mayhem*): **lo más importante de un PBM es la diplomacia — si no hablas con los otros jugadores, estás muerto**. Y nuestro medio *es* un medio de comunicación (canales compartidos, DMs, asincronía de días): la diplomacia lenta no es una limitación que toleramos, es el terreno donde este juego es **mejor** que un MMO en tiempo real.

**La pulsión del mundo open-ended: sobrevivir y reconstruir.** Un mundo sin meta es un chat con inventario. «Sobrevivir en un ambiente hostil / reconstruir una sociedad destruida» le da propósito **sin darle final**.

**El bucle entre las dos mitades:** las **aventuras** (close-ended) son la **fuente** de recursos escasos; el **mundo** (open-ended) es donde se **gastan** — settlements, defensas, poder de facción. La estructura híbrida gana así un motor económico, no solo una forma.

**Facciones organizadas por jugadores (no NPCs).** La afiliación tiene efecto mecánico: p.ej. pasan bandas de raiders y tu facción cambia la probabilidad de que te roben o te ataquen. Hace que los lazos sociales **valgan mecánicamente**, no solo de sabor.
- **Peligro de diseño — colapso mono-facción:** si afiliarse solo *reduce* riesgo, la estrategia dominante es «todos a la más grande» y el juego social muere. La afiliación debe ser un **trade-off**, nunca una mejora estrictamente positiva: rivalidades (estar en A empeora tu trato con B), obligaciones (tributos, deberes), capacidad limitada, recursos disputados.
- **Lo barato es el código** (registro de facciones, membresía, y leer la afiliación en la tirada de encuentro); **lo difícil es el diseño de incentivos** — y eso es contenido, no motor.

**Settlements construidos por jugadores — versión completa (decidido).** La topología del mundo pasa a ser **persistente y aditiva** (crece por acción de los jugadores), no fija.
- **Choca con la restricción física:** cada ubicación quiere un canal y hay ~7 por radio; settlements ilimitados revientan el presupuesto.
- ~~**Salida adoptada — el canal es una etapa del ciclo de vida, no un atributo:** un settlement **nace como lugar dentro del canal de una región** y **se gana su propio canal al crecer**~~ **REVISADO por Marco (2026-07-24): el settlement entero es EL PREMIO.** La cadena de sidequests difíciles es el camino; al completarla nace el settlement completo de una vez — sala jugable, canal propio, claves entregadas a la facción. La etapa intermedia («lugar dentro del canal de la región») se elimina: existía para resolver el presupuesto de canales, y ese problema se resolvió por otro lado (slots 6–7 libres en la radio del DM + camino multi-radio). El payoff dramático es mayor («completaron la cadena: esta es su frecuencia») y desaparece un estado intermedio completo del motor.
- **Por qué no revienta el presupuesto de canales:** el slot de settlement es **por jugador**, no por settlement. El mundo puede tener N settlements; cada jugador solo tiene el de su facción en el slot 6 (§6). La exclusividad ya estaba decidida y aquí es la que hace viable el crecimiento ilimitado.
- **Lo que exige de infraestructura:** topología de mundo **mutable y persistida** (hoy las ubicaciones son contenido estático), **aprovisionamiento de canal en runtime** (generar PSK aleatoria + escribirla + entregarla por DM a los miembros) y **rotación** para cuando alguien se va o traiciona.
- **DECISIÓN de Marco (2026-07-27): los settlements son LUGARES DE INTERÉS de un mapa diseñado, no sitios arbitrarios.** El diseñador dibuja el mapa de la campaña con los sitios fundables específicos (las ruinas del faro, el molino quemado…); cada uno existe *narrativamente* antes de fundarse (NPCs que hablan de él, quests que mandan a explorarlo — es `region` + contenido, sin gastar slot hasta nacer, que es exactamente el comportamiento actual). Consecuencias que salen gratis del mecanismo de plantillas ya implementado: los sitios son un **recurso finito y precioso** — la ficción coincide con la física (slots escasos) —, distintas facciones pueden interesarse por distintos sitios, y de ahí planes de conquista o intercambio, redes de comercio entre settlements con recursos distintos (quests de escolta), alianzas y guerras — o, en el mejor caso, colaboración para repoblar el mundo post-apocalíptico (inspiración: los settlements de Fallout 4; el marco además **justifica diegéticamente el medio**: un mundo caído se comunica por radios de malla). **Escalera de Fase 2**, en orden de palanca/costo: (1) facción asignada AL FUNDAR (la del fundador — hoy la plantilla la fija de antemano; este cambio chico convierte cada sitio en una carrera), (2) `resources` declarativos por settlement + rutas de comercio como flags de mundo, (3) guerra/conquista (los "eventos de settlement" — hambruna, ataque — ya propuestos son su mitad defensiva). **Tuning del alpha:** con 4 radios, abrir con MÁS sitios que facciones (cooperación con fricción); la escasez dura, para cuando haya masa de jugadores.

#### Movimiento sigiloso (stealth) — *Fase 1, Hito 15*
Una variante de `ir` en la que la llegada **no se difunde** al canal del lugar. En su lugar, por cada entidad presente (jugadores, NPCs, monstruos) se hace una **tirada de percepción** (opuesta al sigilo del que entra). Quienes la pasan reciben un **DM del nodo-DM** avisando de la llegada; los monstruos solo **reaccionan** (combate/turno) si la pasan.

**Por qué encaja:**
- Es la dualidad canal/DM que ya usamos, aplicada a la *conciencia*: llegada pública = broadcast; llegada sigilosa = DMs selectivos a quienes notaron. La infraestructura (`send_dm` por nodo) ya existe.
- **No toca la autorización.** El que entra *está* en el lugar y puede actuar (presencia = autorización, en el software del DM); el sigilo solo decide *a quién se le avisó* (capa de conciencia, blanda). Separación limpia.
- Se rompe solo cuando toca: en cuanto el sigiloso actúa (atacar es público), se revela — justo lo deseable (te cuelas, y golpear te delata).
- Determinista: las tiradas salen del RNG sembrado.
- **Rima con la capa social de la fase:** infiltrarse, espiar un canal cuya llave conseguiste, y las dos aproximaciones (sigilo vs. asalto) del prólogo de entrada. Es la mecánica que hace que la traición tenga una expresión *dentro* del juego, no solo en el chat.

**A resolver cuando se implemente:**
- Stats nuevos: `stealth` (del que entra) y `perception` (de cada entidad; valor en contenido para monstruos/NPCs). Tirada opuesta.
- **Coste de aire:** llegada sigilosa = hasta N unicasts (DMs) en vez de 1 broadcast. Cambia secrecía por tiempo de aire; aceptable porque es ocasional y hay pocos presentes.
- **Interacción con la máquina de turnos:** un monstruo que falla la percepción queda inconsciente del intruso → ronda de sorpresa / ventaja, y no actúa hasta que note (al ser atacado, o re-tirada posterior).
- ¿Re-percepción por turno mientras el sigiloso permanece?
- **RESUELTO por Marco (2026-07-24): la reacción al notar es vocabulario de contenido — `on_noticing`.** Cada monstruo/NPC declara cómo reacciona al pasar percepción contra un sigiloso: `shout` (grita: descubrimiento público en el canal; default de monstruos — una bestia chilla), `quiet` (te vio y calla: solo queda la marca; default de NPCs — la gente recuerda), `attack` (solo monstruos: se te echa encima — descubrimiento público + **golpe de sorpresa gratis**, la emboscada del jugador invertida; sin modificadores de stance: es reflejo, no política). En TODOS los casos el que nota deja `seen_by.<id>` en el personaje: una sola función-evento uniforme, legible por contenido. La invariante sobrevive a todas las reacciones: la conciencia que queda privada es NARRATIVA (flag, nunca turno) — oculto ⇔ fuera del orden — y quien actúa sobre lo que vio te revela primero, públicamente. La emboscada sigue igual: el oculto que ataca recluta solo a su víctima. `SAVE_FORMAT` 3→4 (on_noticing en instancias de monstruo, migrado a "shout").

#### Escenas públicas y decisiones de grupo en aventuras — *decisión de Marco (2026-09-24, playtest en T-Deck)*
`!hablar` en un canal de aventura abre una escena pública (una transmisión para todos; solo aventura — el mundo queda como espacio de lo privado). Tiene la palabra el primero que habla, con timer como en combate. Los **puntos de decisión con consecuencias los decide cada jugador**, no el más rápido, y cada opción puede llevar a quien la elige a su propia sala: el desacuerdo se vuelve bifurcación, nunca pelea entre jugadores. Quien no decide no es forzado por un timer. Tras bifurcar, **los subgrupos pueden perseguir objetivos distintos u opuestos; el primero que cumple decide el capítulo siguiente para todos** — soportado por las salidas con condición del grafo de capítulos. Detalle en `design_docs/playtest_notas.md`.

#### Canales de aventura con nombre neutro — *decisión de Marco (2026-09-24, playtest en T-Deck)*
Los slots de aventura se reciclan por capítulo, así que un canal con nombre de sala miente en cuanto el capítulo cambia (en el primer playtest real, el canal `patio` pasó a llevar la guarida, y el jugador no tenía forma de saberlo). **Regla:** los canales del mundo conservan nombre de sala (nunca se reciclan); los dos slots de aventura se nombran como *frecuencias de la aventura* (p.ej. `cuervo1`/`cuervo2`, ≤11 bytes; el sabor diegético es contenido) y el DM siempre dice en qué frecuencia está cada sala. Descartado: un canal por sala sin reciclar (tope de 2 salas por aventura) y reaprovisionar radios de jugadores por capítulo. **REVISADO por Marco (2026-09-24):** los nombres son **genéricos de la campaña** (`aventura1`/`aventura2`, configurable con `adventure_channel`) y llevan **la clave de la campaña**: con más de un quest, `cuervo1` pierde el sentido, y una radio aprovisionada una vez sirve para todas las aventuras. Costo aceptado: la party anterior puede escuchar. **Opción abierta (Marco, mismo día):** renombrar canales es una mecánica importante del setting post-apocalíptico (frecuencias secretas cuyo nombre hay que descubrir), así que una aventura PUEDE declarar sus propias frecuencias (`channels = ["eco7", "bunker"]`) y su propia clave (`key_phrase`, solo junto con `channels`); lo genérico es el default. Detalle y pendientes en `design_docs/playtest_notas.md`.

#### Progresión trenzada: hitos por categoría — *diseño de Marco (2026-07-26)*
La resolución del debate niveles-vs-social: **ni niveles ni sistemas separados — dos ramas trenzadas que el diseñador agarra a la vez.** Cada acción deja huella; el mundo reacciona al peso acumulado.
- **Un hito es un flag con convención de nombres**: `milestone.<categoría>.<id>` (`milestone.combate.espada_de_la_piedra`). Otorgar = `set_flags` de siempre (opciones, quests, orígenes) — el diseñador declara hitos arbitrarios de SU diseño, sin registro ni schema nuevo (decisión de Marco: solo convención). Los sets son anti-grind por construcción: un hito no se gana dos veces.
- **El mundo lee PESO, no currículum**: verbo nuevo del DSL `milestones.<categoría>.<n>` = «al menos n hitos en la categoría». Desacopla escritores de lectores: contenido nuevo deposita hitos y todo lector existente los honra sin editarse.
- **Los umbrales son ETAPAS, no rankings** (argumento de Marco que corrigió mi objeción de que "envejecen"): 3-de-20 significa novato y abre contenido de novato; 15 abre contenido de veterano. Crecer la categoría no devalúa nada — estratifica. Ventaja: experiencias separadas para nuevos y viejos en las mismas salas. (Sí es tuning: añadir hitos *fáciles* acelera los umbrales tempranos.)
- **Primeras-veces del motor**: al morir una criatura, TODOS los combatientes del orden ganan `defeated.<criatura>` (decisión de Marco: crédito por participación, sin robo de remates). Silencioso, como `seen_by.*`: el motor reporta el hecho; convertirlo en hito (y a qué categoría va) es del contenido — p.ej. una quest de reconocimiento con `start_when`/`done_when` sobre `defeated.*` cuyo `[complete]` da stats + el hito. **El sistema de quests ES la máquina de umbrales**: entrenar-por-uso sin sistema nuevo.
- **La trenza inversa — el peso se vuelve trato**: stances CONDICIONALES en encounters y raids (`[[...stances]]` con `when` = el DSL + targeting/hit_mod o chance_mod). «El bandido no toca a quien pesa en política» = una regla TOML. La regla condicional le gana a la tabla de facción (lo específico sobre lo general; primera que matchea, gana).
- **Sin comando `logros` por ahora** (decisión de Marco: el sistema funciona invisible; el comando llega si el playtest lo pide). Los niveles explícitos quedan descartados: el "nivel" es la suma de reconocimientos, con nombre de fama en vez de número.
- Higiene del loader: `milestones.<cat>.<n>` malformado o de categoría que nada otorga → warning; los namespaces del motor (`seen_by.*`, `defeated.*`) no disparan el warning de "nada lo setea".

#### Interfaces de terminal (Textual): cabina del DM + cliente multi-radio — *decidido (2026-07-29)*
Dos aplicaciones separadas sobre la costura Message/Reply existente, en **Textual** (TUI Python pura: portable, corre en el rpi zero del futuro kit de hardware sin servidor gráfico, servible al navegador con textual-web; para un juego de texto la terminal ES la estética — el arte puede ser ANSI/ASCII).
- **Cabina del DM** (corre junto al host, ve WorldState): dashboard de personajes/combates/quests/settlements + log vivo + acciones de GM (raid, announce, flag±, teleport, rumor al mentidero, expirar turno, evento de settlement). **Motivación registrada de Marco:** el GM con rol activo; y de-riesga el Hito 18 (hoy destrabar un playtest = editar JSON).
- **Cliente de jugador multi-radio**: UNA ventana con pestaña por radio (o por jugador simulado — transporte intercambiable serial/sim), lista de canales con no-leídos, log por canal, panel de stats (parseado del propio `estado`: sin trampa de información) + apuntes libres, input con toggle DM/canal. **Motivación de Marco:** el playtest humano lento es donde se descubre si el juego es divertido; jugará mucho él mismo y esto reemplaza tres teléfonos pegados a radios. Mockups aprobados en sesión 2026-07-29.
- **DMs jugador↔jugador en el cliente** (Marco, 2026-07-29): libreta de nodos conocidos + componer DM. Nota de diseño: esos DMs viajan PKC de nodo a nodo SIN pasar por el motor — ni el GM los ve. La diplomacia privada es estructuralmente privada, no por promesa. Solo el modo simulador necesita rutearlos.
- **Orden de implementación:** (1) `engine/gm.py` — operaciones de GM como funciones del motor, auditables y testeables, útiles desde el REPL aunque la GUI no exista; (2) cabina; (3) cliente. El camino crítico del alpha sigue siendo la campaña de Marco.
- **✅ IMPLEMENTADO (2026-07-30):** `engine/gm.py` (10 operaciones que respetan las invariantes — teleport reubica de verdad, la solvencia ata al GM también, los flags asientan el aftermath), `HostSession` (el loop del host extraído como objeto embebible; `main()` lo usa; modo sim sin radio ni sleeps), `ui/cabina.py` y `ui/jugador.py` en Textual. **Contrato de hilos** de ambas apps: el mundo lo toca SOLO el worker de bombeo; la UI encola closures y recibe líneas por `call_from_thread` — un dueño, cero locks. El cliente: pestaña por radio o por jugador simulado (SimHub: un mundo embebido compartido), no-leídos, ficha capturada del propio tráfico (el cliente jamás espía el estado del motor), apuntes persistidos, y DMs jugador↔jugador que el motor nunca ve. 27 tests nuevos (gm, sesión, links, y ambas apps corriendo headless). **Revisión adversarial pasada el mismo día:** 20 defectos distintos, 10 corregidos con regresión — el peor, teleportar al combatiente en turno congelaba la pelea para siempre (ni `expirar turno` la destrababa); además el modal de DM crasheaba el cliente, el dashboard leía el mundo desde el hilo de UI (rompiendo el contrato que su propio docstring declara), un error de serie mataba el bombeo sin guardar, y el cliente adoptaba en silencio como «DM» al primero que le escribiera (ahora lo anuncia; `--dm` lo fija).

#### Huir del combate y quedar atrapado — *decisión de Marco (2026-07-24, tras el Hito 16)*
Motivación: colarse→salir→reentrar no debía ser una palanca gratis, y en general el movimiento necesitaba poder tener precio o impedimento.
- **Huir es `ir` en pleno combate** (sin verbo nuevo — menos verbos, más fácil jugar): solo en tu turno, y el intento **consume el turno, salga o no**. Tirada: la oposición de sigilo reutilizada — te atrapan si `roll ≤ 50 + percepción más alta de las criaturas vivas − tu SIG`. Éxito: salís de la sala y del orden; si era el último jugador, la pelea **se disuelve** (no es derrota: nadie cayó). `colarse` sigue vedado en combate: de una melé no se sale sin ser visto.
- **Límite conocido:** en un capítulo de una sola sala no hay adónde huir (el destino debe ser una sala activa). Es coherente — la cripta sin salidas ES una trampa — y el diseñador lo controla con la topología del capítulo.
- **`trapped.*` — el namespace-grillete:** cualquier flag con ese prefijo en el personaje bloquea TODO movimiento (`ir`, `colarse`, huir) hasta que el contenido lo limpie con `clear_flags`. El motor no sabe si es celda, red o parálisis: el flag es la jaula y `clear_flags` la llave — cero código por cada jaula nueva.
- **Farmeo de reintentos de colarse: diferido a playtest**, con un cierre parcial ya implementado: **un shout (o pounce) te revela a TODOS los presentes** — cada monstruo y NPC de la sala estampa su `seen_by.<id>`, no solo el que te descubrió. El contenido hereda la memoria completa; `attack` ya cobra el zarpazo por reintento.

#### Iniciativa de verdad en combate — *Fase 1, Hito 15 (la decisión; la implementación puede diferirse)*
Hoy **no hay iniciativa**: el orden de turnos es la *presencia* (los presentes + los monstruos, con quien inició la pelea primero). Alternativa: una **tirada de iniciativa con semilla** por combatiente que ordene la ronda, aplicada también a quien entra a media batalla.
- **A decidir:** de qué depende — ¿un atributo del personaje, un d20 puro, una mezcla? Hoy no existe un stat de destreza/iniciativa, así que introducirla es también una decisión de balance.
- **Por qué se decide junto con el sigilo:** el sigilo ya obliga a abrir el modelo de personaje (`stealth`/`perception`) y a que la máquina de turnos entienda la *inconsciencia* (ronda de sorpresa). Decidir la iniciativa aparte significaría **tocar el modelo de personaje dos veces** y reconciliar después dos nociones de orden de turno. Se decide el stat ahora aunque la mecánica completa llegue después. **Actualización (Hito 15): la mecánica completa llegó con el hito** — al abrir combate cada combatiente (jugadores y criaturas) tira d20 + `initiative` sembrado y la ronda se ordena por el resultado (empates: orden de tirada, estable); quien entra a media batalla sigue insertándose al final.
- **Mientras tanto:** quien entra a una locación con combate activo **se inserta al final de la ronda en curso** — ya es objetivo y ya tiene turno, sin colarse delante de quien llevaba rato esperando. Entrar a la sala te mete en la pelea; ya no hace falta atacar para existir en ella. *(Implementado.)*

#### Calibración de timing por ambiente — *Fase 1, Hito 16*
Camino de depuración (con lo aprendido, incluidas las conclusiones prematuras que hubo que retractar):
- **Los ACKs no se pierden, llegan lentos.** Instrumentando la latencia del ACK en juego real: el `routing=NONE` (entregado) del firmware llega entre **~3 s y ~27 s**, muy variable (congestión del mesh público). El `wantAck`/ARQ del firmware **entrega de forma fiable por su cuenta**; solo tarda.
- **Los duplicados los causaba nuestro propio reenvío.** Un `ack_timeout` corto (14 s) declaraba "falló" mientras el ACK lento seguía en vuelo, así que reenviábamos un mensaje **que ya se había entregado** → el jugador lo veía 2–3 veces. La solución: **quitar el reenvío a nivel de app y confiar en el ARQ del firmware**.
- **No se aisló PKC vs clave-de-canal.** Se cambió a responder por PKC *y* la fiabilidad mejoró, pero la calibración solo probó delays ≥0.5 s (una eternidad para estos sistemas), sin control a delay ~0 ni comparación de cifrado a igualdad de condiciones. Así que **no hay evidencia de que PKC sea la causa** — queda como hipótesis, no como conclusión.
- **Ráfagas (airtime):** mandar varios mensajes seguidos desde el DM sí se pierde apretado (sonda de bursts: 4 s → 3/3, 0.3 s → 1/3), porque un radio half-duplex no oye mientras transmite. Lo cubre el **throttle** (`send_gap`) entre transmisiones consecutivas.

Mitigación actual: **fire-and-forget con `wantAck`** + **`send_gap`** para espaciar ráfagas + un **`REPLY_DELAY`** pequeño de margen. Sin reenvío de app → sin duplicados. Pendiente de aislar con rigor (control a delay ~0, PKC vs canal a igualdad de condiciones) qué factores importan de verdad — justo lo que motiva el comando `calibrar`.

**Idea:** estos parámetros dependen fuerte del **ambiente y del tamaño del mesh** (número de saltos, congestión, hardware), así que no hay un valor único correcto. Enviar el release con **herramientas de calibración**: un script/comando que mide el delay mínimo que entrega al primer intento en *ese* despliegue y ajusta los knobs. En juego podría ser un **comando `calibrar` votable** — si los jugadores notan duplicados o pérdidas, votan para dispararlo y el nodo-DM re-mide y re-sintoniza.
- Encaja con la filosofía de la plataforma: el motor es determinista, pero el **medio** es físico y variable; exponer sus knobs (no esconderlos) es coherente con "el contenido y la operación en manos de la comunidad".
- Barato de arrancar: el andamiaje de medición ya existe (sondas de ACK/burst y `transport/telemetry.py`).
- **Sube de prioridad por el playtest abierto:** un mesh con más nodos y más saltos es exactamente el ambiente que `calibrar` ataca. Deja de ser pulido tardío y pasa a ser **infraestructura que habilita el evento**.

#### Proximidad y potencia de TX (regla de campo) — *Fase 1, Hito 16*
**Síntoma engañoso:** jugadores muy cerca (mismo cuarto) con ~50% de `MAX_RETRANSMIT`, pero **canal libre** (ChUtil ~4%) y **SNR bueno** en los mensajes que sí llegan. No es congestión (canal libre) ni señal débil (SNR alto).

**Causa:** la señal llega **demasiado fuerte** (RSSI ~−28 dBm) y **satura/desensibiliza el receptor**; con *RX boosted gain* encendido es peor (amplifica lo que ya sobra). La pista fina: al bajar la potencia, el **SNR SUBE** (6→12 dB) — firma de que el front-end estaba saturado, no limpio.

**Fix (medido en banco):** bajar `tx_power` (30→10 dBm) y apagar `sx126x_rx_boosted_gain` en **ambas** radios → RSSI −28→−75 dBm (rango sano), `MAX_RETRANSMIT` ~50%→**0%**, entrega al primer intento en ~3 s.

**Regla operativa:** *si los jugadores están muy cerca y no reciben bien los mensajes, baja la potencia de TX (y apaga RX boosted gain).* Contraintuitivo — menos potencia entrega mejor de cerca. Candidato directo para el comando `calibrar`: detectar RSSI muy alto (p.ej. > −40 dBm) y sugerir/ajustar potencia a la baja. **En un playtest abierto —mucha gente junta en un mismo espacio— este es el modo de fallo más probable.**

#### Etiquetar salas con su canal (UX de playtest) — *Fase 1, Hito 9*
Feedback de campo: la app de Meshtastic no dice qué canal físico es cada sala, así que el jugador no sabe en cuál mandar `!atacar`. Cuando el DM nombre una ubicación debería anexar su canal actual, p.ej. *"Llegas a la plaza del pueblo (mmm-a)"* o *"Desciendes a la cripta (mmm-a)"*.
- **Dónde vive:** en la capa **host/transporte**, no en el motor — el motor es agnóstico al transporte (no conoce `mmm-a`); el nodo-DM tiene el mapeo `ubicación→canal` y puede reescribir/anexar la etiqueta al enviar. Encaja con "el DM entrega el mapeo de canales por DM" (§5).
- Como los canales se reciclan por capítulo, la etiqueta debe ser la del mapeo **vigente** al momento de enviar.
- Complemento ya hecho: `ayuda ir` manda un segundo mensaje con las ubicaciones a las que puedes ir ahora.
- Del mismo lote barato: **«Naces en …»** suena raro para un personaje que *llega* — cambiar a «Llegas a …» (o variar por origen).

---

### 14.3 — Después de la Fase 1

#### Mecánicas de juego
Feedback de playtest, para cuando la capa social esté probada:
- **Trueques entre jugadores** — intercambio directo de objetos/oro. (Con facciones y economía de recursos ya en juego, este es el candidato más fuerte del grupo.)
- **Recap de la historia** — un comando que resume lo ocurrido hasta ahora para el jugador (útil en un MMO asíncrono donde te reincorporas días después).
- **Parties (equipos)** — agrupar jugadores para moverse juntos y/o darles **canales propios** para la aventura del grupo. Ojo: choca de frente con el presupuesto de 7 slots; solo tiene sentido si desplaza a otra categoría.
- **Más mecánicas de canal compartido** — hoy casi todo pasa por interacción privada con el DM; el canal del lugar podría llevar más juego social/cooperativo, no solo combate.

---

### 14.4 — Horizonte largo (sin comprometer)

#### Migración de personajes entre campañas
Varios nodos-DM con **campañas separadas** (cada una su PC), al alcance del mesh.
- **Invariante:** un personaje **existe en una sola campaña a la vez**. Eso lo vuelve una **transferencia de propiedad**, no estado compartido — desaparece el problema de consistencia: es mover un save, no sincronizar servidores.
- **El traspaso es un checkout limpio:** el GM origen marca el personaje como ausente. **Nunca una copia**, o hay duplicación como exploit.
- **La geografía del juego mapea a la geografía real:** para visitar la ciudad de la otra campaña, el jugador **viaja físicamente** hasta el otro mesh. Nativo del medio.
- **Ya tenemos la primitiva:** el save portable, relativo al contenido y validado contra la campaña (§12).
- **DECIDIDO (2026-07-27): el traspaso es un PRÉSTAMO con garantía, no una mudanza.** Diseñado contra el caso «el nodo anfitrión se apaga / la batería muere y el visitante queda varado» (y descartando la alternativa de save-states reconciliados por timestamp: sin relojes confiables entre nodos, «gana el último» es una política explotable — bifurcar a propósito y elegir la versión conveniente):
  - El hogar marca al personaje *ausente* y **retiene el snapshot pre-viaje** (la garantía). Lo que viaja es una **copia en préstamo, nacida desechable, con vencimiento**.
  - **El viaje es una transacción**: commitea con el regreso limpio (estado final firmado por el DM anfitrión, aceptado por el hogar como nueva verdad) o aborta al vencer el préstamo — por CUALQUIER fallo, todos se tratan igual — y el hogar restaura el snapshot: el viaje, mecánicamente, nunca ocurrió.
  - **Nunca hay dos versiones autoritativas** (el hogar siempre manda sobre sus personajes; el anfitrión tiene una visa que expira sola) ⇒ nada que reconciliar. Y el exploit muere por construcción: en casa estás congelado durante el viaje, y abortar te devuelve al estado PRE-viaje — **abortar solo pierde ganancias, jamás las duplica**; el incentivo del jugador es volver por la puerta.
  - **El aborto es narrativamente barato**: «lo que pasó allá, allá quedó» — y los rumores de la federación pueden traer tus hazañas aunque el botín no sobreviva: la fama viaja aunque el oro no.
  - **El pasaporte mínimo es diseño, no limitación**: los saves son relativos al contenido, así que el visitante llega estructuralmente desnudo (oro + categorías de hitos, quizá) — el aturdimiento del viajero que Marco quiere ES la consecuencia mecánica, y acota lo que un aborto puede perder.
  - **Queda abierto, ahora con superficie mínima:** la firma del recibo de regreso (criptográfica vs. confianza social) — ya no hace falta firmar personajes enteros, solo el comprobante del commit. Y el balance al importar un veterano, que el pasaporte mínimo ya amortigua.
- **Primer paso más barato:** compartir entre GMs solo **info de settlements** (chisme de solo-lectura) — da casi todo el sabor sin el riesgo de la migración.

#### Setting federado: un mundo real, muchas campañas — *idea de Marco (2026-07-27, en evaluación)*
Extensión del chisme-entre-GMs a escala de setting: se diseña un **setting grande modelado sobre el mundo real** (p.ej. Costa Rica); **cada localidad tiene su propia campaña con su propio nodo-DM** (la campaña de Granadilla con su mapa local de lugares reales; la de San José con el suyo). Entre campañas viajan **rumores**: a la taberna de Granadilla llegan susurros de lo que pasó en San José — y, vía el bridging MQTT de Meshtastic (meshes conectados por internet), ocasionalmente de campañas de otros países, en un rincón de "rumores remotos" de la taberna.
- **Por qué SÍ escala (evaluación 2026-07-27):** el acople es narrativo, no mecánico — sin estado compartido no hay problema de consistencia. Es federación de shards independientes intercambiando chisme (escala como el correo, no como un servidor de MMO), y la ficción es infinitamente tolerante a la latencia y la pérdida: un rumor que llega tarde o distorsionado sigue siendo un rumor. Las debilidades del medio vuelven a ser diegéticas.
- **Forma técnica sana:** eventos ESTRUCTURADOS (tipo + parámetros: «se fundó X», «cayó El Cuervo»), no texto libre — cada campaña los renderiza en su propio vocabulario; el motor transporta, el contenido interpreta (la arquitectura de siempre). Canal dedicado inter-DM, jamás LongFast. Internet solo como **correo exótico de larga distancia** («un viajero trajo noticias»), nunca infraestructura del juego local, que sigue off-grid.
- **Riesgos a resolver antes de comprometerse:** curación/confianza (aceptar contenido de otro GM en la taberna de tus jugadores exige allowlist de pares y cola de aprobación del GM local); campañas muertas que dejan de emitir (benigno: los rumores simplemente cesan); y la tentación a evitar — el viaje de personajes entre campañas queda al FINAL de la escalera (o nunca): rumores primero (solo-lectura), luego quizá "caravanas" (ofertas de intercambio estructuradas), migración al último, con el mecanismo de préstamo decidido arriba.
- **DECISIÓN (Marco, 2026-07-27): los rumores no esperan a la federación — son contenido autorable YA.** El diseñador pone rumores como gancho de aventura, contexto o sabor puro; las `conditions` del paso hacen que el tablón evolucione con el mundo (`world.*`), con quién pregunta (`milestones.*`), o nunca. Patrón de referencia: el paso `mentidero` del tabernero de la demo; documentado en la guía («Designer rumors»).
- **Por qué los rumores importan más de lo que parecen (Marco, 2026-07-27):** un juego sin gráficas vive de la imaginación de los jugadores, y **la intriga es su mejor alimento** — un rumor de un mundo que nadie de la mesa ha visto (otra campaña, otro país, hazañas inverificables de un viajero) es combustible puro: sugiere sin mostrar, que es exactamente lo que el texto hace mejor que cualquier gráfico.

---

## 15. Plan de ejecución — Fase 1 del alpha

**Objetivo de la fase:** poner a prueba las mejores ideas del diseño en un solo despliegue jugable — mundo persistente + aventuras instanciadas + **la capa social completa** (NPCs, facciones, settlements, canales negociables, sigilo) — y culminar en un **playtest abierto**.

**Criterio de alcance:** entra en la Fase 1 todo lo que sea **infraestructura** de una mecánica que queremos probar, aunque su contenido de arranque sea mínimo. Queda fuera lo que solo añade **contenido** sobre infraestructura que ya existe. La razón: lo que no se construye ahora no se puede *probar* en el playtest, y el playtest es el punto de la fase.

> **Para quien tome la implementación:** `design_docs/HANDOFF.md` es el documento de entrada — qué leer, el estado real del repo, las restricciones permanentes y las trampas ya conocidas.

### Decisiones al abrir la fase
- **Settlements en versión completa**, no reducida: topología de mundo mutable y persistida, y el canal **se gana de verdad** (aprovisionamiento en runtime + entrega de PSK). La versión «lite» no se descarta — **es la primera etapa del ciclo de vida**, no una alternativa.
- **Sigilo dentro de la fase.** Obliga a abrir el modelo de personaje (`stealth`/`perception`); se acepta a propósito, y por eso la decisión de **iniciativa** se toma en el mismo hito: el modelo de personaje se toca **una sola vez**.
- **Persistencia primero.** No es un hito glamoroso, pero todo lo que viene después **añade estado que debe sobrevivir a un reinicio** (flags, facciones, settlements construidos). Retrofitear serialización sobre un modelo ya crecido es mucho más caro que nacer serializable. Y un mundo que los jugadores construyen y que se borra al reiniciar el nodo no es un mundo persistente: es una demo.
- **La campaña se escribe en paralelo, no al final.** El track de contenido arranca en cuanto el Hito 10 congela el schema de interacción.
- **Entregables de documentación dentro de la fase**, no después: guía de diseño de campañas, guía del jugador y guía de contribución. Un proyecto open source cuya frontera motor/contenido es su tesis central (§8) necesita que esa frontera sea **legible desde fuera**; sin las guías, la plataforma es teórica.

### Riesgo que la fase debe medir (abierto)
**El airtime con N jugadores.** Todo lo probado hasta hoy fue con 1–2 jugadores. En un playtest abierto, el nodo-DM es un **único transmisor half-duplex** con un `send_gap` que serializa toda la salida: cada broadcast de sala, cada DM personal y cada unicast de sigilo compiten por la misma banda. El presupuesto de aire, no la CPU ni el diseño, es el techo de jugadores concurrentes. **No sabemos dónde está ese techo** y hay que medirlo antes de convocar gente (Hito 16), no descubrirlo en vivo. Consecuencia de diseño posible: que el sigilo (N unicasts) o los DMs masivos necesiten un presupuesto explícito.

### Tracks
Tres carriles que avanzan en paralelo después del Hito 10:

| Track | Qué | Arranca |
|---|---|---|
| **Motor** | Hitos 9–16 | ya |
| **Contenido** | la campaña del alpha (la escribe Marco) | al congelar el schema (Hito 10) |
| **Docs** | guías de campaña / jugador / contribución | incremental, cierra en el Hito 17 |

**Herramientas de diseño (decidido con Marco, 2026-07-23):** existe `tools/` para las herramientas de **quien escribe contenido**, separado de `scripts/` (operación: aprovisionar radios, rigs de RF). Primer habitante: `tools/dialogue_graph.py` — renderiza cualquier grafo de interacción (diálogos de NPC, orígenes, prólogos) como diagrama Mermaid, con condiciones/efectos/finales anotados en las aristas (`python tools/dialogue_graph.py content` genera el documento completo). La **higiene de flags** deliberadamente NO es una herramienta: vive en el loader (`content_warnings`) y se imprime sola al cargar contenido (`python -m engine`, y el host al arrancar) — un warning que hay que acordarse de pedir se olvida. Detecta: `flag.*`/`world.*` que se leen pero nada gira (el typo silencioso que «condición desconocida = falsa» haría invisible), `has.*` de objetos inexistentes, aristas que leen flags de instancia que ningún evento de esa aventura levanta, y clears de flags que nada setea. Los verbos desconocidos (`faction.*`) siguen en silencio: eso es el mecanismo aspiracional funcionando.

**Campaña demo + arnés vivo (decidido con Marco al cerrar el Hito 11):** `content/` dejó de ser esqueleto suelto y es una **campaña demo de referencia** que ejercita todas las mecánicas existentes — dos aventuras (una de dos capítulos con reciclaje de canales y NPC interno), tres NPCs, tres quests (por NPC, auto-inicio, grupal vía `world.*`), el arco completo de reputación (marca → redención con `clear_flags`), prólogos con dos puertas. **No es la campaña del alpha** — esa la escribe Marco usando esta como mapa de estructura. Sobre ella corren dos playtests automatizados: `tests/test_demo_campaign.py` (dos jugadores simulados de punta a punta + save/restore a media aventura + **guardián del presupuesto de canales**, que valida también el contenido futuro) y `scripts/rf_playtest.py` (el mismo bucle completo sobre radios reales; lo ejecuta Marco con los nodos por USB). La campaña demo **crece con cada hito**: cada mecánica nueva añade su beat al arnés. **Ampliación multijugador (noche del 2026-09-25, pedido de Marco, sin tocar el motor):**
- aventura «El molino quemado»: coordinación entre dos salas, decisión pública que separa al grupo, parlamento con el vigía y jefe para grupo;
- NPCs Aurelia (gancho del molino y misión del pan), Fermín y Ulla;
- misiones «El pan del invierno» (una parte por jugador) y «La tregua del camino» (Milicia contra Cuervos: sellar o traicionar, con eco en la patrulla);
- rumores y reacciones de reputación.

Probado por radio con 3 jugadores (`scripts/rf_molino.py`, `scripts/rf_tregua.py`) y con tests (`tests/test_demo_multiplayer_molino.py`). Los patrones reutilizables están en la guía de diseño §11b.

---

#### Hito 9 — Base operativa: persistencia y legibilidad ✅
**Objetivo:** que el estado sobreviva a un reinicio y que un playtest sea legible sin adivinar. Todo lo que viene después se apoya en esto.
- [x] **`Store`** (§12): interfaz + backend de snapshot JSON atómico (temporal + `os.replace` + fsync) en `engine/store.py`; carga al arrancar, guarda tras cada transición — **antes de transmitir**, para que el disco nunca vaya detrás de lo que los jugadores ya vieron en el aire. El contenido **no** se persiste; se recarga de los TOML. Save en `saves/<campaign_id>.json` (gitignored).
- [x] **Save validado contra el contenido** (id de campaña + referencias por id), estricto: falla nombrando la referencia exacta (`SaveError`). Un objeto añadido al contenido después del save arranca con su stock por defecto (ausencia = «no existía», no «agotado»). Los turnos de combate se re-arman y re-anuncian al cargar (`combat.rearm`).
- [x] **Etiqueta de canal en cada referencia a sala** (capa host: `refresh_labels` mapea sala→nombre de canal aprovisionado; el motor solo muestra la etiqueta opaca vía `WorldState.location_labels`).
- [x] **«Llegas a …»** en lugar de «Naces en …».
- [x] **Telemetría con metadatos de radio de primera clase** *(añadido al cerrar el hito)*: `snr`, `rssi` y `hops` (hopStart − hopLimit) como columnas propias del CSV, no texto libre — son justo lo que filtra el análisis post-playtest (la regla de tx_power dispara por RSSI; `calibrar` razona por saltos, §14.2). **Siempre encendida** (perder datos de campo por olvido cuesta más que unos MB); opt-out `MESH_TELEMETRY=0`. Si el esquema del CSV cambia, el archivo viejo se rota a `.old`, nunca se pisa.
- [x] **Blocklist en el motor**: el nodo-DM ignora comandos de un nodo, en silencio (responder regalaría un amplificador de airtime). **Decidido:** la lista vive en un archivo de config del host (`blocklist.json`, junto a `mesh_channels.json`, gitignored), releído en caliente por mtime; el **chequeo** vive en el motor. No entra al save (config del despliegue, no estado del mundo) y no requiere decidir aún la autorización del nodo admin por radio (§5).
- **Listo cuando:** matar el proceso a media partida y relanzarlo deja el mundo, los personajes y las aventuras en curso exactamente como estaban, con un test que lo demuestre. ✅ — roundtrip exacto + «la partida restaurada sigue idéntica» en `tests/test_store.py`; pasada de code review hecha (5 hallazgos, corregidos y re-revisados). 168 tests en verde.

#### Hito 10 — Motor de interacción genérico + NPCs ⭐
**Objetivo:** la keystone de la fase (14.2). Una sola primitiva para creación, tutorial, prólogo de entrada y diálogo de NPC. **Congela el schema de contenido narrativo** y con eso desbloquea el track de campaña.
- [x] Generalizar el grafo de orígenes (§13) a un **motor de interacción** (`engine/interaction.py` + parser compartido en el loader): nodos-prompt, opciones con **condiciones** y **efectos**, tiradas sembradas, terminaciones que **colocan** al jugador. Los orígenes son ahora el mismo grafo (`Origin.graph`).
- [x] **NPCs como contenido**: definición + diálogo en `content/demo/npcs/<id>.toml`; placement por sala (`[[npcs]]` en campaña para el mundo, `[[chapters.X.npcs]]` en aventuras — mismo patrón que `Encounter`); comando `hablar <id>`. Se ven con `mirar`.
- [x] **Prólogo de entrada**: `[prologue]` en el TOML de la aventura; sus finales admiten vía `admit()` (el gancho **siempre** se re-chequea: el contenido no puede saltarse la puerta) y eligen **en cuál de los 2 canales** entra el jugador. Se acaba el bloqueo de 14.1 — sin comando `unirse` (hay un test que garantiza que no existe).
- [x] **Membresía de aventura por jugador**: el roster guarda `home` (a dónde vuelve) y `door` (por qué puerta entró — legible por contenido futuro).
- **Listo cuando:** ✅ un mismo motor corre los cuatro usos, y la partida de prueba entra a la aventura **solo** por el gancho diegético (`tests/test_interaction.py`).
- **⛳ checkpoint:** revisar el schema con calma **antes** de escribir contenido contra él — es el contrato que va a cargar toda la campaña.

**Decisiones tomadas al implementar (el porqué corto de cada una):**
- **Schema de opción:** `text` + `lore` + `conditions[]` + `effects{stat: "+2"/"+1d4"}` + `set_flags[]` + `give_items[]` + (`next` | fin). Finales: `enter`/`at` (admisión por el gancho) o `prologue` (encadena al prólogo de una aventura). `next` y final son excluyentes; `at` exige `enter`.
- **Condiciones**: `flag.<nombre>` (flags del personaje) y `has.<objeto>` (inventario); desconocida = falsa, así el contenido puede llevar `faction.*` antes de que existan facciones. Una condición no cumplida **oculta** la opción; la numeración que ve el jugador se guarda en el estado pendiente para que su respuesta mapee a lo que vio, aunque su estado cambie entre prompt y respuesta.
- **`hablar` va por DM**: lo que un NPC te cuenta es TUYO — compartirlo, callarlo o mentir es la asimetría de información sobre la que corre la diplomacia (14.2). Un `hablar` público difundiría cada gancho a la sala.
- **El diálogo está atado a la sala donde empezó** (presencia aplicada a la conversación): moverse lo cancela. Y un comando reconocido por DM a mitad de diálogo **sale de la conversación y se ejecuta** — en diálogo las únicas respuestas válidas son números, así que no hay ambigüedad; sin esto el jugador quedaría atrapado en «elige un número». La creación no tiene esta salida (su etapa de descripción es texto libre).
- **Efectos de diálogo aplican al instante** con su propio stream sembrado (`dialogue_counter`, persistido) — a diferencia de la creación, que difiere las tiradas al finalize y las reproduce del seed del personaje. Dos momentos distintos, el mismo determinismo.
- **El prólogo chequea gancho y slot ANTES de caminar**: a nadie se le hace jugar un prólogo cuya puerta no puede abrirse.
- **`give_items` se valida contra la tienda** — hoy el único registro de objetos que existe. Cuando haya un registro de items propio, esta validación apunta ahí.
- **Entrega de canal como efecto**: reservada para el Hito 13, como estaba previsto (el slot del schema queda definido por los finales; no se inventó por adelantado).
- **Membresía exclusiva**: un personaje está en una sola aventura a la vez; `admit` rechaza a quien ya está dentro de otra, y una re-admisión por otra puerta conserva el `home` original (si no, el «a dónde vuelvo» sería una sala de aventura y el save se envenenaría).
- **En un final que coloca, la puerta se chequea antes que el botín**: si la entrada falla (slot ocupado entre prompt y respuesta), no se entregan objetos/efectos — reintentarlo no duplica nada. Los `set_flags` sí aplican primero: la propia opción puede girar el flag que es su llave. Los objetos y efectos (también los `take_items`) se aplican **una vez admitido** (revisión 2026-09-30): entregar antes la llave que la puerta lee la cerraba.
- **Hueco conocido (a decidir con la campaña, no inventado ahora):** un diálogo repetible con `give_items`/`effects` en una opción intermedia es **farmeable** — el DSL de condiciones no tiene negación ni marcador de «una sola vez», así que el contenido no puede expresar «esta recompensa ya fue tomada». Mitigación hoy: poner recompensas solo en finales **`enter`** (el motor las entrega únicamente si la puerta abre, y una entrada no se repite) o aceptar el farmeo; el loader rechaza recompensas en opciones que encadenan a un prólogo, porque ahí la entrada aún no está asegurada. Si duele al escribir la campaña, la extensión natural es `not.flag.<x>` o un `once = true` por opción.

#### Hito 11 — Flags persistentes, sidequests y reputación ✅
**Objetivo:** el sustrato de estado que la capa social da por sentado.
- [x] **Flags de mundo y de personaje**, persistidos. Namespace `world.<flag>` (`WorldState.flags`), girado por contenido: `set_world_flags` en opciones de interacción **y en capítulos** (alcanzar un capítulo marca el mundo — así la victoria de una aventura deja huella persistente que quests y NPCs leen: la historia overarching emergente de 14.1).
- [x] **Sidequests** (`content/demo/quests/<id>.toml`, motor en `engine/quests.py`): serie **ordenada** de objetivos; cada objetivo es un conjunto de condiciones del DSL (AND; paralelo = un objetivo con varias condiciones). Dos vías de inicio, **ambas** (decisión de Marco): `give_quest` desde una opción de interacción, y `start_when` automático por condición. Bloque `[complete]` con el mismo vocabulario de efectos de las opciones (+`announce` público opcional). Comando `misiones` para ver el progreso. Progreso **por personaje**; una quest grupal se expresa leyendo `world.*` (estado compartido) — sin sistema de tracking grupal aparte.
- [x] **Reputación** = convención `rep.*` sobre los flags de personaje, sin sistema nuevo (diseño de Marco): el cambio se anuncia al jugador por DM y, **solo cuando el contenido lo pide** (`announce`), a la sala; después el flag es interno y se delata por chisme o por cómo reaccionan los NPCs (opciones condicionadas). «Limpiar tu nombre» = `clear_flags` desde una interacción. **Diferido:** decay por timer — exige maquinaria de tiempo sobre flags que no existe; se decide si el playtest lo pide.
- **Listo cuando:** ✅ una sidequest definida solo en contenido se puede empezar, avanzar y completar, y su resultado sobrevive a un reinicio (`tests/test_quests.py`, incluido el recorrido completo espada→cripta→victoria→recompensa+marca pública).
- **Hueco conocido (mismo linaje que el del Hito 10):** los flags de mundo son pegajosos — una quest cuyos objetivos leen `world.*` ya girado se completa al instante para cualquier personaje nuevo (incluido un re-roll tras morir), re-disparando recompensa y anuncio. Sin `once`/negación en el DSL, la puerta se cierra **en contenido**: que algún objetivo dependa de un flag ganable una sola vez. El progreso del save nombra el objetivo por **id**, no por índice, así editar una quest entre sesiones falla ruidoso en vez de correr a todos los personajes de objetivo.

**La arquitectura de los objetivos (decisión de Marco, 2026-07-23):** todo habla en **flags true/false** puestos por *funciones-evento* modulares. Catálogo actual: opción de interacción elegida (`set_flags`/`set_world_flags`), muerte de criatura (`on_death`), grupo caído (`on_all_down`), capítulo alcanzado (`set_world_flags`), objeto en inventario (`has.`), quest completada (`quest.`). Un tipo nuevo de sidequest no toca el sistema de quests: se escribe una función-evento nueva que gire un flag. El evaluador es **único** (`WorldState.condition_met`: `flag.` / `has.` / `world.` / `quest.`; desconocida = falsa) — una condición significa lo mismo en opciones, ganchos de entrada, objetivos y (para `world.*`/`flag.` de instancia) aristas del grafo.

#### Hito 12 — Facciones ✅
**Objetivo:** que la afiliación tenga efecto mecánico, con el diseño de incentivos en contenido.
- [x] Registro de facciones (contenido: `content/demo/factions/<id>.toml`) + `character.faction` (runtime, persistido; validado contra el registro al restaurar). Condición `faction.<id>` en el DSL (+ `faction.none` = sin facción — sin negación en el DSL, el contenido necesita poder mostrar «únete» solo a los sueltos). `estado` muestra la facción; la higiene avisa de condiciones `faction.*` sin facción registrada.
- [x] **La afiliación se lee en TRES mecánicas** (decisión de Marco, 2026-07-23: «las tres»):
  1. **Modificadores en combate:** un encuentro declara, por facción del objetivo, un delta a la precisión del monstruo contra sus miembros.
  2. **Targeting:** el mismo bloque puede declarar prioridad — el monstruo *evita* a miembros de una facción (solo los ataca si no queda otro) o los *prefiere* (los ataca primero).
  3. **Bandas que pasan (encuentros del mundo):** eventos periódicos sembrados en salas del mundo — una banda cruza y tira por robar a cada presente; la facción modifica la probabilidad. Sin combate en v1: es el «te roben» del PBM (14.2); el «te ataquen» como spawn de monstruo en el mundo queda para cuando el playtest lo pida.
- [x] **Reclutamiento y cambio por interacción, gateado por contenido** (decisión de Marco): efectos `join_faction`/`leave_faction` en opciones; qué condiciones habilitan unirse, abandonar, o cambiar (traición por quest, persuasión por oro) lo declara el diseñador con el sistema de condiciones existente. El motor no impone costo ni lealtad — solo recuerda. En la demo: Borin recluta a la Milicia (`faction.none`), el encapuchado marca Cuervos, compra deserciones a milicianos (con `rep.desertor` + anuncio público) y deja salir (`leave_faction`).
- **Listo cuando:** ✅ dos personajes de facciones distintas obtienen resultados distintos en el mismo encuentro, con la diferencia definida **solo en contenido** (`tests/test_factions.py`: el bandido nunca toca al cuervo y siempre castiga al miliciano — stances del TOML; la patrulla roba al miliciano y respeta al cuervo). Detalles de implementación: las stances viven en el *placement* (`Encounter.factions`), no en la definición del monstruo — el mismo goblin puede temer a la Milicia en una aventura y servirla en otra; los raids se re-arman al bootear como los deadlines de turno (reloj de pared no se persiste; el stream sembrado `raid_counter` sí); un raid por sala vacía no emite nada (airtime, §3).
- **Nota de diseño:** el motor no puede evitar el colapso mono-facción; eso se gana o se pierde en los trade-offs que escriba la campaña (14.2).

#### Hito 13 — Canales como recurso: secretos, entrega y rotación ✅
**Objetivo:** la infraestructura de la economía de canales (C sobre A).
- [x] **Canal secreto como primitiva**: se **declara** en contenido (`[secret_channels.<id>]`: nombre + condición `keep`), pero su **clave se acuña en runtime** con entropía real y vive en el save — nunca en los TOML. **Decisión registrada:** `secrets.token_bytes(32)` es la única excepción deliberada a la regla del RNG sembrado — una clave derivable del `world_seed` no sería secreta, y como la PSK es opaca al juego (no decide ninguna transición), el determinismo del gameplay queda intacto.
- [x] **Entrega por DM** como efecto de contenido (`give_channel` en opciones; los orígenes la registran y la conceden al nacer — el gancho del final del tutorial). El mensaje es nombre + clave base64, pegables en la app tal cual. Re-conceder re-envía la clave vigente a propósito (recuperación de mensajes perdidos); el comando **`canales`** lista lo que tenés, solo por DM. La clave jamás toca un canal compartido. *(URL/QR: cuando el aprovisionamiento en runtime del Hito 14 lo pida.)*
- [x] **Rotación de PSK** como efecto de contenido (`rotate_channel`): clave nueva + redistribución **solo a los holders que aún pasan el `keep` del canal** (el DSL de siempre — p. ej. `faction.cuervos`); la lealtad la define el diseñador, no el motor. Los caídos no reciben **nada**: el canal enmudecido es el mensaje. Quien se va conserva su clave (no hay DRM) — la rotación es el remedio, y en la demo la dispara un cuervo diciendo «hay un soplón».
- [x] **Piso de entrada** intacto: los canales secretos no consumen slots del mundo ni tocan el mapeo de salas; el canal público de entrada (slot 1) sigue garantizado por el layout. **Guardarraíl nuevo**: todo nombre de canal (secretos Y ids de sala) se valida ≤11 bytes — el tope de Meshtastic; un nombre truncado jamás matchearía el hash y el canal nacería muerto.
- **Listo cuando:** ✅ crear, entregar a un subconjunto y rotar dejando fuera a quien se quiera, todo sin editar código (`tests/test_secret_channels.py`: el arco completo del `nido` — marca→llave, salirse conservándola, rotar dejándolo fuera en silencio, y el pródigo que vuelve recibe la clave vigente).
- **No construir DRM**: las fugas fuera de banda se aceptan; la sanción es social. **Nota de alcance:** este hito no escribe slots de radio — entregar es mandar nombre+clave por DM y que el jugador configure su app (§5); escribir el slot del nodo-DM en runtime llega con el Hito 14, como estaba repartido.
- **CORRECCIÓN (2026-07-24, la señaló Marco):** la idea de que los canales secretos son «sociales, que ni el DM oye» fue un **artefacto de implementación de esta sesión, no una decisión de diseño** — el recorte de alcance («este hito no escribe slots») se disfrazó de virtud temática. Un canal donde el juego no participa lo pueden fabricar los jugadores solos en la app; el valor está en que el juego SÍ participe (salas ocultas, susurros de NPC, eventos). Lo que sobrevive intacto del hito: entrega diegética y rotación por lealtad. Desde el Hito 14, un canal secreto puede tener presencia de juego vía el slot wildcard del DM (slot 7) con el mismo aprovisionamiento en runtime de los settlements.

#### Hito 14 — Settlements completos ✅
**Objetivo:** que la topología del mundo crezca por acción de los jugadores, con el settlement entero como premio de la cadena difícil.

**Implementado:** `[settlements.<id>]` en campaña (plantillas; id = id de sala = nombre de canal, ≤11 bytes, sin colisiones con salas existentes); efecto `found_settlement` en opciones y `[complete]` de quest; fundación atómica en `engine/settlements.py` (topología `world.founded` persistida en orden — el orden ES la asignación de slots —, clave vía la maquinaria del Hito 13, llaves a todos los miembros vivos de la facción, anuncio en la región); miembros nuevos reciben la llave al unirse (consecuencia de «el canal es de la facción»); rotación unificada (`rotate_channel` acepta settlements — la lealtad es su `keep`); `settlement.<id>` en el DSL e higiene; aprovisionamiento runtime del DM: plan puro y testeable (`settlement_channel_plan`) + escritor serie compartido (`transport/provision.py`, extraído de `setup_channels`) con ciclo cerrar-escribir-verificar-reabrir (los writes pueden rebootear el radio; la pausa de segundos ocurre exactamente en la fundación). Todo verificado en `tests/test_settlements.py` + beat en el arnés vivo.

**Diseño cerrado con Marco (2026-07-24), decisión por decisión:**
- **Plantillas activables:** el diseñador declara settlements POSIBLES (`[settlements.<id>]`: nombre, descripción, región, facción, `found_when`, `keep`); fundarlos es 100% acción de jugadores. Mantiene la composabilidad (condición `settlement.<id>` en el DSL, nombres ≤11 bytes, frontera motor/contenido). Freeform descartado por ahora.
- **El settlement es EL PREMIO** (revisión de 14.2): al cumplirse `found_when` (la cadena difícil), la fundación ocurre completa y atómica — nace la sala (topología mutable persistida), se acuña la PSK (Hito 13), se escribe el slot en la radio del DM **en runtime**, se entrega nombre+clave a los miembros de la facción por DM, y se anuncia públicamente en la región. La fundación la dispara contenido (`found_settlement` en opciones o `[complete]` de quest).
- **El canal del settlement es UNO con triple rol** — sala jugable ruteada por el DM + hub social de la facción + medio de eventos del GM (la hambruna, el monstruo a las puertas: un broadcast alcanza a todos los miembros). El GM SIEMPRE tiene acceso: los canales sin juego no son juego (Marco).
- **Presupuesto de slots del DM:** pool configurable `SETTLEMENT_SLOTS = [6]`; el slot 7 queda **reservado como wildcard del DM** para canales secretos con presencia de juego (corrección del Hito 13). Segundo settlement ⇒ segunda radio del DM (`MultiRadioTransport` sobre la frontera de transporte; Marco tiene 4 radios para experimentar). Endgame documentado: firmware con tabla de canales ampliada — interopera con apps estándar porque el paquete viaja con hash de canal; es fork de firmware, no hardware nuevo. Advertencias multi-radio: throttle de envío GLOBAL (transmisores pegados colisionan entre sí) y potencia TX baja en banco (lección Hito 8).
- **Sumidero de recursos = la propia cadena:** las quests/opciones de la fundación cuestan oro (patrón penitencia). Sin tesorería ni contadores en v1. **Regla de solvencia (Marco, 2026-07-24):** ninguna transacción o donación puede tomar más oro del que se tiene — la opción **falla entera** (ni flags, ni final, ni puerta) con mensaje, y se reintenta cuando alcance. El chequeo corre antes de cualquier consecuencia; con dados en el costo, la tirada se consume aunque falle (posición del stream = estado). No aplica a la creación (los orígenes son trade-offs, no pagos) ni a recompensas de quest (no son reintentos del jugador); los robos de raids ya recortaban al oro disponible. **Deudas (Marco, 2026-09-27):** donde una pérdida de oro no puede negarse (recompensas de misión con costo, `[abandon]`, creación), el oro se corta en 0 y el personaje queda marcado con el flag del motor `debtor` (con un mensaje: «quedas debiendo N»). Cómo se salda la deuda y cómo pesa en la reputación es de la campaña (un prestamista, un templo, un NPC que no le vende a morosos); el flag no guarda el monto, porque las condiciones no leen números — eso llega con un stat de reputación, si se diseña.
- **Rotación:** la del Hito 13, y el host re-escribe el slot cuando la clave cambia.
- **Listo cuando:** un grupo funda un settlement completando la cadena definida solo en contenido, la sala existe y rutea en su canal propio, los miembros reciben la clave, todo sin intervención manual del admin — y todo sigue ahí tras reiniciar el nodo.
- **Recordatorio de presupuesto:** el slot de settlement es **por jugador**, no por settlement; por eso N settlements caben del lado jugador (§6). El límite del lado DM lo administra el pool + multi-radio.

#### Hito 15 — ✅ Modelo de personaje: sigilo (y la decisión de iniciativa)
**Objetivo:** abrir el modelo de personaje **una sola vez**. **Completado (2026-07-24).**

**Decisiones de Marco (2026-07-24):**
- **Iniciativa = stat propio `initiative` + d20 sembrado.** El stat se abre AHORA (character_start, orígenes, bestiario). *(La mecánica de orden por iniciativa terminó entrando en el mismo hito — ver 14.2.)*
- **Verbo propio: `colarse <lugar>`** — intención explícita, gramática limpia.
- **Sin re-tirada por turno en v1**: una tirada al entrar; te revelás al actuar o al ser golpeado. La re-tirada periódica queda como extensión si el playtest la pide.
- **Los NPCs SÍ tiran percepción**, y notar deja huella: el motor gira el flag `seen_by.<npc_id>` en el personaje sorprendido — otra función-evento del catálogo, legible por diálogos («el tabernero te vio colarte») desde el día uno.

**Detalles de implementación fijados:**
- Tirada opuesta percentil, estilo de la casa: prob. de ser notado = 50 + percepción − sigilo, sin clamp (extremos deterministas: sigilo 100 vs percepción 0 = invisible); un roll sembrado por observador (stream `stealth_counter` persistido).
- Estado: `sneaking` + `noticed_by` (ids de entidades que notaron), persistidos. El oculto no aparece en `mirar` de quien no lo notó, no se anuncia su llegada, y no entra automáticamente a combates; los monstruos que no lo notaron no pueden elegirlo como blanco y —si el combate lo inicia él— entran a la pelea recién al ser atacados (la sorpresa). Moverse con `ir` normal revela; la salida de la sala de origen sí se difunde (el diseño suprime la *llegada*).
- Los raids roban también a los ocultos (no se inventa un perk de evasión sin decidirlo).
- Stats `stealth`/`perception`/`initiative` opcionales en contenido (default 0); entran a `STATS`, así los orígenes/opciones/quests pueden tradearlos sin código nuevo.
- **A vigilar:** el coste de aire (N unicasts en vez de 1 broadcast) alimenta directo el riesgo del Hito 16.
- **Ajustes al implementar (2026-07-24):** (1) la reacción del que nota es contenido: `on_noticing` shout/quiet/attack — ver la resolución en 14.2 (reemplazó a mi hardcodeo de "siempre público", que Marco convirtió en vocabulario del diseñador). (2) `colarse` es comando por DM (anunciarlo por canal sería contradictorio). (3) Colarse encadenado (ya oculto → colarse a otra sala) no difunde ni la salida: la sala que dejás nunca te vio llegar. (4) `seen_by.<npc>` es silencioso al girarse: que te enteres de que te vieron es asunto del contenido. (5) `estado` muestra los tres stats nuevos (SIG/PCP/INI). (6) `SAVE_FORMAT` 2→3 (sneaking/noticed_by/stats/stealth_counter persistidos, percepción/iniciativa copiadas al MonsterInstance al spawnear), **con migración automática 2→3**: un save previo carga con todo en 0 (personajes «sin entrenar»), no se rechaza. (7) Pase de revisión del hito: 10 hallazgos confirmados y corregidos + 1 en la re-revisión (los gordos: reubicaciones de historia no limpiaban el sigilo; el save viejo quedaba ilegible; colarse consultaba la aventura equivocada por colisión de ids de sala).
- **Listo cuando:** un personaje entra a una sala ocupada sin que el canal lo anuncie, y solo quienes pasaron la percepción lo saben. ✅ *(test_stealth.py, 15 tests + beat en el harness de la demo.)*

#### Hito 16 — ✅ Campo: calibración, airtime y aventuras sobre RF *(etapa 2 radios; re-medir techo con 4)*
**Objetivo:** que el despliegue aguante gente de verdad. Esto **habilita** el playtest abierto; no es pulido.

**Decisiones de Marco (2026-07-24):**
- **Techo de airtime en dos etapas:** se mide YA con las 2 radios conectadas (concurrencia sintética: la radio-jugador emite al ritmo agregado de N jugadores simulados — mide el throughput del nodo-DM, no la contención real del mesh) y el script queda listo para re-correrse con las 4 radios; el número honesto se toma entonces.
- **Ajuste de TX por proximidad: solo sugerir.** ~~`--apply` explícito lo escribe~~ — REVISADO (Marco, 2026-09-27): la calibración aconseja qué poner en `radio.toml` (la fuente de verdad del organizador) y `setup_channels.py` lo aplica; `--apply` se quitó.
- **Umbral de «injugable»: p90 > 60 s** comando→respuesta. El juego es asíncrono por diseño; «aguanta N jugadores» significa que con N concurrentes el 90% de las respuestas llega en ≤60 s.
- [x] **Comando/script `calibrar`**: `scripts/calibrate.py` con tres fases (`probe`, `gap`, `ceiling`), lógica de veredicto pura y testeada en `transport/calibration.py`, decisiones sobre el CSV de `transport/telemetry.py`. Todo por DMs PKC — no escribe canales, jamás toca el canal 0. **Medido en banco (2026-07-24, 2 radios a centímetros):** `gap` da el codo limpio en **3 s** (6/6 al primer intento en 4 s y 3 s; 4/6 en 2 s; 2/6 en 1 s) — el default `SEND_GAP=3.0` queda validado con datos, no por corazonada.
- [x] **Auto-detección de proximidad/TX**: fase `probe` de `calibrate.py`. Juzga sobre la **mediana** de RSSI (un paquete reflejado no reconfigura radios); umbral > −40 dBm → sugiere `tx_power` 2 dBm + `sx126x_rx_boosted_gain` off e imprime los comandos exactos; `--apply` los escribe (decisión de Marco: escribir config es explícito). **En banco:** 8/8 recibidos, mediana −22 dBm → dispara correctamente. No se aplicó: dejaría las radios débiles para el campo.
- [x] **Medir el techo de airtime** — **medido (2026-07-24, etapa sintética con 2 radios): 12 jugadores concurrentes** (cada jugador simulado comanda cada 90 s; p90 comando→respuesta ≤ 60 s, y ningún comando sin responder). La rampa (medición honesta, segunda corrida): 4 jug. → p90 4,7 s · 8 → 5,1 s · 12 → 7,8 s · 16 → ROTO (8 de 16 comandos sin respuesta). Coincide con la teoría: el DM satura cuando el intervalo agregado (90/N s) se acerca a su tiempo de servicio (~5–7 s por comando: `send_gap` 3 s + turnaround del half-duplex); pasado el codo no es que se enlentezca — directamente **pierde comandos**. Palancas si hace falta más: bajar `send_gap` (el barrido dice que 3 s es el piso fiable con UNA radio DM), multi-radio DM (§14.2), o respuestas más cortas. **Nota de método:** una primera corrida dio 16, pero la revisión del hito encontró que el pacer se auto-limitaba (bloqueaba dentro del throttle del DM) y que el p90 usaba round en vez de ceil — con ambos arreglados y el DM en su propio hilo, el número honesto es 12. Queda registrado porque ES la lección: el arnés de medición también se revisa. **Pendiente:** re-correr con las 4 radios para el número con contención real de mesh (`--player-port` repetible ya lo soporta). **Re-medición (noche del 2026-09-27/28, código tras la revisión de legibilidad; DM T-Beam + T-Echo y Heltec como jugadores, slot 40, RSSI −56 dBm):** `gap` vuelve a dar **3 s** (6/6 a 4 s y 3 s; 4/6 a 2 s; 3/6 a 1 s). El techo dio **16** (p90: 2→23 s, 4→13, 6→14, 8→23, 10→6, 12→21, 14→11, 16→35 s; a 18, una respuesta perdida → ROTO), contra 12 en julio. **No aislado por qué subió**: cambian el slot (40, menos tráfico ajeno que el 20 público), la distancia entre radios (julio: centímetros, −22 dBm; hoy: metros) y el código del host (reescrito desde entonces). El p90 salta sin monotonía (6 s a 10 jugadores, 35 s a 16), así que una sola corrida no basta: repetirla antes de tomar el 16 como número.
- [x] **Extender `scripts/rf_playtest.py` a una aventura completa** — hecho al cerrar el Hito 11 (bucle completo: creación → encargo → prólogo → dos capítulos de combate → NPC interno → victoria y regreso, con re-mapeo de canales a mitad de aventura). **Paso sigiloso añadido y corrido (2026-07-24):** tras la victoria, `colarse taberna` (el estado del DM confirma `sneaking` sin broadcast de llegada — y Roque, percepción 80, dejó su `seen_by.tabernero`) y `ir plaza` revela. Corrida completa: ~5 min 15 s, cero timeouts.
- **Listo cuando:** existe un número medido de jugadores concurrentes soportados, y la aventura completa se juega sobre RF con el runner. ✅ **Cumplido (2026-07-24): 12 concurrentes (sintético, 2 radios, medición post-revisión) + campaña completa con sigilo sobre RF.** El hito queda cerrado en su etapa de 2 radios; la re-medición con 4 radios es el único remanente y no bloquea el Hito 17.

#### Hito 17 — Documentación y legibilidad
**Objetivo:** que alguien que no escribió el código pueda diseñar una campaña, jugar, y contribuir.

**La barra: Evennia** (motor MUD open source grande) ronda el **40% de documentación** en su code base, y ese es el nivel de transparencia y facilidad de entrada que queremos. **Base actual medida: 17.9%** (docstrings + comentarios sobre líneas de `.py`). No es una meta que se alcance con relleno — **documentar el porqué, no el qué**: lo que hace falta es justamente lo que no se deduce leyendo el código.

- [x] **Guía de diseño de campañas** — `docs/campaign-design-guide.md` (2026-07-24): el modelo mental (ubicación=canal, flags=eventos, un grafo/cuatro usos), el DSL completo, cada schema TOML con ejemplo, presupuestos e higiene, y el checklist de campaña nueva. **Validada con su propio "listo cuando": una micro-campaña escrita usando SOLO la guía (campaña+origen+bestiario+aventura con hook y prólogo) carga sin warnings y se juega entera** (nacer→hook→combate→flag de mundo→regreso).
- [x] **Guía del jugador** — `docs/guia-del-jugador.md` (español): la idea en un minuto, puesta en marcha, comandos, combate/huida, sigilo, facciones/canales/settlements, y consejos de radio (canal 0 jamás).
- [x] **Guía de contribución** — `docs/contributing.md`: el mapa en una pantalla, las dos fronteras, las reglas load-bearing que no se "arreglan" sin leer DESIGN, y cómo se añade mecánica/contenido/transporte.
- [x] **README de verdad** — ya existía uno bueno (el "2 líneas" de esta nota había quedado viejo); actualizado: enlaces a las tres guías, estado real (sigilo/huida/on_noticing, calibración, 12 concurrentes) y `calibrate.py` en el quickstart.
- [x] **Pase de legibilidad del código** — corrido (2026-07-26, skill simplify: 4 agentes — reutilización/simplificación/eficiencia/altura — ~28 hallazgos consolidados en ~20). **Aplicado (14):** `loader.load_content()` — el boot de contenido existía copiado en SIETE sitios (host, sim, __main__, client, rf_playtest, calibrate, tests/helpers), ahora es una llamada; la gramática de efectos validada por el parser real (`roll_effect`), muerto el regex paralelo del loader; el mecanismo de streams sembrados en UN lugar (`WorldState._stream`, con `raid_rng` mudado junto a sus hermanos; strings de semilla intactos); `apply_effects` = composición de `roll_effects`+`apply_rolled`; la tabla de handlers absorbe attack/move/sneak (todos reciben `now`); `stealth.is_trapped` dueño único del namespace `trapped.*`; la ceremonia de descubrimiento (`_discovered`) escrita una vez; `radio_name` como propiedad de los tipos; `warn_unallocated` compartido junto a `allocate`; `PRIMARY_CHANNEL` importado de channels; validación de `shown` deduplicada en store; raids escanea cada sala una vez; y dos ahorros del bucle del host en el SBC: `aftermath` solo tras mutación de los ticks y el mapa de canales memoizado (adiós al re-cálculo + re-warning por segundo en idle). **Diferido con nota (los estructurales):** unificar el vocabulario de otorgamiento quest↔opción (`apply_grants` compartido — el más valioso, merece sesión propia por tocar ensamblado de mensajes en dos módulos), retirar el parámetro muerto `dm_channel` del transporte, partir `content_warnings` en cinco, `ProvisionTracker` en vez del dict con claves mágicas, fusionar `refresh_labels`/`channel_map` en un `remap()` + `provisioned_layout` compartido con client/setup_channels, y memoizar `Shop.by_id`. Presupuesto 180 bytes duplicado entre loader y transporte: se queda — unificarlo cruzaría la frontera motor→transporte.* *Resuelto 2026-09-27: `dm_channel` no estaba muerto — hoy es `announce_slot`, parámetro de `MeshtasticTransport` (`transport/meshtastic_transport.py`, por defecto `ANNOUNCE_SLOT`): el slot por el que la radio anuncia la identidad del DM (NodeInfo), el mismo para todas las radios del juego. No se retira. El vocabulario de otorgamiento quedó unificado en `engine/grants.py`.*
- [x] **Diferidos de ese pase, resueltos en la revisión de legibilidad (2026-09-27, fase 4):** el vocabulario de otorgamiento quest↔opción es uno (`engine/grants.py`; el `[complete]` de una misión se lee como el `[abandon]`: un bloque del vocabulario de opciones); `ProvisionTracker` → `host/live_provisioning.ProvisionState` + un `Backoff` compartido con la reconexión; `refresh_labels`/`channel_map` y el plan de las radios de los jugadores salen de UNA función (`host/channel_plan.player_layout`, que usan setup_channels, el QR, los front-ends y los scripts RF); `content_warnings` vive en `engine/loader/hygiene.py` dentro del paquete `engine/loader/` (lectura de campos, parseo por tipo de archivo, validación cruzada, higiene). Además: la gramática de condiciones en `engine/conditions.py`; todo movimiento entre salas en `engine/movement.py`; los reintentos de radio en `transport.provision.retry_through_reboot`; los scripts RF comparten `scripts/rf_bench.py` (con modo `--sim`, sin radios).
- **Listo cuando:** una persona ajena al proyecto escribe una micro-campaña que carga y corre, guiándose solo por la guía.
- **A vigilar:** documentación que repite el código (ruido que envejece mal) y comentarios que describen una versión anterior (peor que no tener). El comentario cambia en el mismo commit que el código.

#### Hito 18 — ⛳ Playtest abierto
**Objetivo:** el punto de la fase. Convocar gente y correr el mundo con la capa social encendida.
- [ ] Convocatoria y logística (dónde, cuándo, cuántos nodos).
- [ ] Nodo-DM en su configuración de campo (§7), con persistencia y calibración.
- [ ] Plan de observación: qué queremos aprender (¿la diplomacia ocurre? ¿los canales se negocian? ¿el sigilo se usa? ¿dónde se rompe el airtime?).
- **Listo cuando:** se jugó, y hay notas suficientes para decidir la Fase 2.

---

## 16. Catálogo de mecánicas implementadas

> **Por qué existe esta sección (pedido de Marco, 2026-07-24):** el inventario canónico de las herramientas que YA existen — para tenerlas presentes al diseñar y para que un diseñador de campañas conozca su caja de herramientas. Se mantiene al día en cada hito (una mecánica nueva = una entrada nueva) y es la fuente de la que saldrán las guías del Hito 17. La verdad última es el código (`engine/`); si esto discrepa, esto es lo que hay que corregir.

### 16.1 Comandos de jugador

Todo llega por texto: `!comando` por el canal de la sala, o el comando pelado por DM al nodo-DM. `ayuda` da la lista; `ayuda <comando>`, el detalle. Los argumentos que nombran cosas (NPCs, criaturas, salas, objetos, misiones) se reconocen por id o por nombre, sin distinguir mayúsculas ni tildes (`hablar Tolo`, `comprar Pocion`); una palabra del nombre alcanza si no es ambigua (playtest 2026-09-24).

| Comando | Qué hace |
|---|---|
| `crear <nombre>` | inicia la creación guiada (origen + decisiones con tiradas + descripción libre) |
| `mirar` | dónde estás (con su canal), quiénes están (filtrado por sigilo), qué criaturas, con quién hablar, **a dónde puedes ir**, y la tienda si la hay (qué vende y qué compra) — una cosa por línea |
| `estado` | tu línea de personaje: PV, ATQ, PREC, SIG, PCP, INI (los totales, con lo que llevas puesto), oro, lo que llevas puesto (`tipo: objeto`), facción y **dónde estás** |
| `inventario` | lo que llevás |
| `ir <lugar>` | moverte a una ubicación activa; salida y llegada se anuncian por canal. **En combate = intento de fuga**: solo en tu turno, consume el turno, tirada SIG vs percepción más alta |
| `colarse <lugar>` | moverte SIN anunciar la llegada (solo por DM); cada presente tira percepción |
| `comprar <objeto>` | comprar en la tienda de la sala donde estás, a su precio (falla con mensaje si no te alcanza el oro — regla de solvencia — o si está agotado) |
| `vender <objeto>` | venderle a la tienda de la sala un objeto que ella compre (`[[shops.buys]]`), a su precio; se lleva un ejemplar; si era el último de lo que llevas puesto, te lo quita |
| `atacar <objetivo>` | atacar; abre combate o consume tu turno |
| `hablar <npc>` | entrar al diálogo del NPC presente (por DM, opciones numeradas) |
| `!hablar <npc>` | **en un canal de aventura**: abre una escena pública (16.2b); en un canal del mundo se rechaza |
| `!<número>` | en un canal de aventura: responder en la escena de esa sala, o tu propia decisión |
| `misiones` | tus quests **activas** y el objetivo en curso; `misiones cumplidas`, las terminadas |
| `usar <objeto>` | aplicar el bloque `use` del objeto (el vocabulario de las opciones; la poción de la demo: `hp +6`) y gastarlo salvo `consumed = false`; se rechaza sin gastar si sus `conditions` no se cumplen, si falta oro u objetos que pide, o si solo cura y estás al máximo (su `lore` y su `announce` no cuentan como hacer algo); **en combate gasta tu turno**: la sala ve que lo usas y lo que dice y da te llega por DM, como fuera de pelea |
| `equipar <objeto>` | ponerse equipo en su slot (los declara la campaña; la demo: `arma`); su `bonus` suma a esas stats mientras lo llevas; uno por slot, el anterior queda en el inventario; **en combate gasta tu turno** |
| `abandonar [misión]` | dejar la aventura en la que estás (volvés a donde entraste) o una misión; lo que cuesta es contenido (16.7) |
| `repetir` | el DM te reenvía, tal cual, su última ráfaga de mensajes (por si algo no llegó) |
| `!!` | repite tu último comando por el mismo medio (canal o DM); sin personaje o en plena creación no repite nada (y en un canal, calla) |
| `canales` | tus canales secretos con nombre y clave (para escribirlos en la radio) |
| `ayuda` | esta lista |

No hay verbo `unirse`: la entrada a aventuras es diegética (hook + prólogo o NPC), test-enforced.

**Durante una conversación**, `estado`, `inventario`, `misiones`, `ayuda` y `canales` NO la cierran (se responde y se repite la pregunta abierta); cualquier otra acción sí. Al nacer, el personaje recibe el `welcome` de la campaña (por dónde empezar).

**Entrega de mensajes** (`mmmrpg/engine/delivery.py`): cada ráfaga se empaqueta por destinatario — textos consecutivos comparten paquete si caben (180 bytes); la **lista de opciones nunca se parte y va última** (se ve entera o no se ve, y lo que pasó llega antes que la pregunta); una ráfaga de DMs que necesita varios paquetes se **numera `[1/3]`**. La última ráfaga por jugador queda en memoria para `repetir`.

### 16.2 El grafo de interacción (una primitiva, cuatro usos)

**Salir y terminar (decisión de Marco, 2026-09-25, jugando en el T-Deck):**
- Toda lista de opciones de una conversación termina con **«9) Terminar»**, puesta por el motor. Siempre se puede salir; el ritmo es relajado y ninguna pregunta atrapa. Es 9 y no 0 para que se lea al final. El loader limita cada paso a 8 opciones propias.
- Toda conversación que termina, por la vía que sea, cierra con **`[fin]`**.
- La creación de personaje no lleva «Terminar»: no es una conversación.
- Un NPC puede declarar `farewell`: lo que hace cuando el jugador elige «9) Terminar» («Roque vuelve a sus jarras. [fin]»). Reemplaza a las opciones que solo se despedían, como «Solo miraba.», que quedaron duplicadas con el 9.
- Una opción que vuelve **a su mismo paso** trae la respuesta y la lista, sin repetir el enunciado del paso: la pregunta sigue abierta, y repetirla gasta aire (Mira repetía «Última lección…» tras cada respuesta).
- **Abierto:** si salir de una pregunta importante debería a veces tener consecuencia. Hoy salir es gratis.
- Las reglas para diseñadores (preguntas informativas que vuelven al menú, etc.) viven en `docs/campaign-design-guide.md` §0.

Creación de personaje, tutorial, prólogos de entrada y diálogo de NPC son **la misma máquina** *(el tutorial existe desde 2026-07-26: `content/demo/npcs/pregonera.toml` + `content/demo/quests/primeros_pasos.toml`, cero código de motor — el patrón está documentado en la guía de diseño §11)*: pasos con prompt + opciones numeradas, caminada por DM. Cada opción puede declarar:

- `conditions` — gate de visibilidad (DSL de condiciones, ver 16.3; AND).
- `effects` — deltas de stats con gramática de dados (`"+2"`, `"+1d4"`, `"-5"`) sobre cualquiera de los 7 stats (`max_hp`, `gold`, `attack`, `hit_chance`, `stealth`, `perception`, `initiative`) y sobre **`hp`**, los PV actuales: nunca pasan del máximo y, fuera del combate, ni los PV ni el máximo bajan de 1 (un diálogo no mata; solo un objeto usado en pelea puede, y esa muerte se anuncia como la de un golpe de criatura). Los orígenes no aceptan `hp` (se nace con PV llenos). Regla de solvencia: si el oro rodado dejaría al personaje en negativo, la opción entera falla con mensaje y se puede reintentar.
- `set_flags` / `clear_flags` — girar/limpiar flags del personaje (así se limpia un `rep.*`).
- `set_world_flags` — marcar el mundo compartido.
- `give_items` — objetos al inventario (repetir el id = varios ejemplares).
- `take_items` — el trueque: se lleva esos objetos. Misma regla que el oro: si no llevas todos los ejemplares, la opción entera falla (sin flags, sin final, sin puerta), se dice qué falta («Te falta…», «Te faltan…») y se puede reintentar. No vale en `[abandon]`, `[complete]`, orígenes ni en un final `prologue` (no se pueden rechazar ni reintentar). En un final `enter` se cobra **después de cruzar la puerta** (revisión 2026-09-30): el objeto que la puerta lee (`has.llave`) puede ser el pago. Lo puesto que se entrega se quita —y se dice («Ya no usas: …»)— solo si, aplicada la opción entera, ya no queda ningún ejemplar (un herrero que toma la espada y la devuelve afilada la deja puesta).
- `give_quest` — arrancar una sidequest.
- `give_channel` — entregar por DM el nombre+clave de un canal secreto.
- `rotate_channel` — rotar la clave de un canal; solo los holders que pasan su `keep` reciben la nueva (el silencio ES el mensaje).
- `found_settlement` — activar un settlement template (el premio; ver 16.8).
- `join_faction` / `leave_faction` — alta/baja de facción (los gates son contenido).
- `announce` — una línea pública en el canal de la sala (para lo que la sala debe presenciar).
- `lore` + `next` — texto y transición; sin `next` termina; `enter`/`at` admiten a una aventura POR SU HOOK (el contenido no puede saltarse el gate) eligiendo la sala/canal de entrada; `prologue` delega en el prólogo de una aventura.
- `move_to` — al terminar, quien eligió camina a esa sala (anunciado como `ir`). La bifurcación de las decisiones de grupo; no se combina con `next`.

Un paso puede declarar `decision = true` (en escena pública, cada presente decide por su cuenta) y `private_choice = true` (la sala no ve lo que eligió cada uno). Un NPC puede declarar `private = true` (rechaza las escenas públicas).

### 16.2b Escenas públicas y decisiones de grupo (playtest 2026-09-24)

- `!hablar <npc>` en un **canal de aventura** abre una escena: la narración y las opciones van al canal (una transmisión para todos, no N DMs). Tiene la voz quien habló primero; a los demás el DM les dice en privado que su personaje escucha. La voz tiene reloj (`turn_limit`, como un turno de combate): si calla, el canal lo anuncia una vez y **el primero que responda toma la voz**. Respuestas con `!1`, `!2`… (o por DM).
- Al llegar a un paso `decision`, la sala ve la pregunta una vez y **cada jugador presente recibe su propia decisión** (con las opciones que sus condiciones le muestran): consecuencias de cada uno, sin timer (la decisión espera a quien no decidió), y la sala ve lo que eligió cada uno salvo `private_choice`. Con `move_to`, quien discrepa toma otro camino.
- Subgrupos con objetivos distintos u opuestos: el grafo de capítulos ya lo soporta — varias salidas con condiciones distintas; la primera que se cumple cambia el capítulo para todos (interrumpiendo al otro subgrupo) con el anuncio narrativo del capítulo de destino.
- Reglas finas (revisión de código 2026-09-24): quien habla oculto en un `!hablar` público **se revela** (como `!atacar`). Cada jugador que recibe una decisión la recibe **también por DM** («Tolo espera tu decisión» + sus opciones), porque en el T-Deck se juega desde la vista de mensajes. Quien toma la voz ve **sus propias opciones** (las opciones con condición del orador anterior no se heredan); si su lista difiere, su número no se aplica y se le muestra su lista. Nadie toma la voz con una decisión propia sin responder (se le recuerda la suya). Un orador que se fue sin disparar un hook (cambio de capítulo, enviado a casa, `abandonar`, muerte) deja de tener la voz en cuanto alguien la busca. `move_to` respeta las mismas puertas que `ir`: no saca a nadie de una pelea en la que está ni de una jaula (`trapped.*`); las consecuencias de la opción sí se aplican.
- Solo en aventuras: el mundo es el espacio de lo privado y lo político. El reloj de la voz vive en memoria (un save restaurado le da uno nuevo); los modos de diálogo sí se guardan.

### 16.3 Condiciones (un solo evaluador)

`WorldState.condition_met` — el mismo DSL en opciones, hooks de entrada, objetivos de quest, `start_when`, `found_when` y `keep`:

- `flag.<nombre>` — flag del personaje · `has.<item>` — inventario · `world.<nombre>` — flag del mundo · `quest.<id>` — quest terminada · `faction.<id>` — afiliación (`faction.none` = sin facción) · `settlement.<id>` — settlement fundado · `milestones.<categoría>.<n>` — al menos n hitos (`milestone.<categoría>.*`) del personaje.
- **`not.<condición>`** niega cualquiera de las anteriores (desde el playtest 2026-09-24: «ofrecer el encargo solo a quien no lo tomó», «la aventura principal se juega una vez»). Funciona también en las salidas de capítulo (`not.flag.*`, `not.world.*`).
- Verbo desconocido = falso (contenido aspiracional no rompe) — ojo: por eso `not.<verbo desconocido>` es VERDADERO; la higiene del loader revisa lo que va adentro del `not.`.

### 16.4 Flags como funciones-evento (la arquitectura de extensión)

El motor **gira** flags con nombres que elige el contenido; el contenido los **lee** por el DSL. Catálogo de eventos que el motor reporta hoy:

| Evento | Quién lo gira |
|---|---|
| `on_death` de un encounter | muerte de esa criatura (flag de instancia → edges del capítulo) |
| `set_world_flags` de un capítulo | entrar al capítulo (el desenlace marca el mundo persistente) |
| `on_all_down` de la aventura | todos los miembros presentes caídos (party wipe) |
| `seen_by.<id>` (personaje) | CUALQUIER entidad (NPC o monstruo) pasó percepción contra tu `colarse` — uniforme, sea cual sea su reacción `on_noticing` |
| `defeated.<criatura>` (personaje) | la criatura murió con vos en el orden de la pelea — primera-vez, crédito a todos los combatientes |
| `abandoned.<id>` (personaje) | abandonaste esa aventura o misión (`abandonar`) — el costo lo decide el contenido que lo lea |
| `[complete]` de una quest | terminarla (flags, world flags, items, efectos, announce, settlement) |
| `set_flags`/`set_world_flags` de opciones | elegir la opción (creación, NPC, prólogo) |

Namespaces con significado para el motor: `seen_by.*`, `defeated.*` y `abandoned.*` (los gira el motor, los lee el contenido), **`trapped.*`** (lo gira/limpia el contenido, lo LEE el motor: bloquea todo movimiento) y **`milestone.<categoría>.<id>`** (convención de la progresión trenzada: puro contenido, contado por el verbo `milestones.*` del DSL — ver 14.2).

Convención de contenido: `rep.*` para marcas de reputación (el motor no las trata especial; se giran con `announce` público una vez y viven internas; se limpian por `clear_flags` o quest de redención).

### 16.5b Parlamento con criaturas (Marco, playtest 2026-09-25)

`hablar <criatura>` abre el parlamento que la aventura le da: `[parley.<criatura>]`, un grafo de interacción más. Es contextual a propósito: el mismo bandido del bestiario dice cosas distintas en aventuras distintas. Sin parley, la respuesta es «X no está para charlas». En plena pelea se rechaza. Hablarle a una criatura te revela si estabas oculto. Puede ser privado (DM) o una escena pública (`!hablar` en el canal de aventura).

Vocabulario nuevo en las opciones (solo en un parley, salvo `set_adventure_flags`):
- **`check = { you = <stat>, vs = <stat> }`:** tirada opuesta con la fórmula del sigilo, éxito si d100 ≤ 50 + tu stat − la de la criatura. Tus stats: attack, hit_chance, stealth, perception, initiative. Las de la criatura: damage, hit_chance, perception, initiative. El motor muestra la stat junto a la opción («Intimidarlo (ATQ)») y anuncia «(ATQ: lo logras)» o «(ATQ: fallas)». Las consecuencias de la opción solo se aplican si la tirada sale bien.
- **`fail_lore` / `fail_next` / `fail_creature`:** qué pasa si fallas.
- **`creature = "retreats" | "attacks"`:** al final de la charla, la criatura se va del cuarto (sin pelea, sin muerte, sin `defeated.*`) o ataca primero (el golpe gratis de `pounce`).
- **`set_adventure_flags`:** flags de la instancia, los que leen las transiciones de capítulo. Así una charla hace avanzar la historia igual que una muerte (demo: `guardia_se_fue` abre la guarida como `guardia_caido`).

Demo: el bandido del patio se puede sobornar (10 de oro), intimidar (ATQ contra su daño), engañar (SIG contra su PCP), comprar para que cambie de bando (15 de oro, marca `bandido_comprado`) o, si eres Cuervo, dejarlo pasar al mostrarle la marca. Mira lo enseña en su última lección («¿Y si no quiero pelear?»).

### 16.5 Combate

- Por turnos y público (anuncios por canal de la sala). `atacar` a una criatura viva abre la pelea; **todos los presentes visibles quedan dentro** (presencia = pelea), ordenados por **iniciativa: d20 sembrado + INI** por combatiente (empates estables). El golpe inicial del que abre resuelve fuera de orden.
- Turno con deadline (`turn_limit` del campaign, default 120 s): recordatorios a 1/3 y 2/3, expiración = turno perdido. Turnos de monstruo resuelven solos.
- Blancos de monstruo por afiliación: `factions` del encounter con `targeting = "prefer"/"avoid"` y `hit_mod` por facción — la pertenencia importa mecánicamente. Y **stances condicionales** (`[[...stances]]` con `when` sobre el DSL): la criatura trata según CUALQUIER condición — peso de hitos, un flag, una quest. La regla condicional gana a la tabla de facción; los raids tienen el equivalente (`chance_mod` condicional).
- Quien entra caminando a una sala en pelea, entra a la pelea (al final de la ronda). Muerte de criatura → loot de oro y de objetos (`loot_items`) para quien da el golpe final + `on_death`. Derrota/victoria → `terminal`/`return_to` del capítulo.
- Acertar, el daño y la iniciativa usan las stats **con lo que llevas puesto** (`WorldState.stat_of`).
- **Huir**: `ir` en pleno combate es un intento de fuga — solo en tu turno, consume el turno, tirada de sigilo contra la percepción más alta de las criaturas vivas. Éxito = fuera de la sala y del orden; el último en huir disuelve la pelea. `colarse` no sirve para escapar de una melé.
- Determinista: stream `combat_roll` sembrado y persistido.

### 16.6 Sigilo (hito 15)

- `colarse <lugar>`: la llegada no se difunde. Cada presente tira percepción (percentil: notado si `roll ≤ 50 + PCP − SIG`, sin clamp; stream propio persistido). Jugadores que pasan → DM privado. Monstruos y NPCs reaccionan según su `on_noticing` declarado en contenido: `shout` (descubrimiento público; default de monstruo), `quiet` (calla y recuerda; default de NPC), `attack` (solo monstruos: te salta encima con golpe de sorpresa gratis). Todo el que nota deja `seen_by.<id>` en el personaje.
- Oculto: invisible en `mirar` para quien no te notó, fuera de todo orden de combate, los raids te roban igual. Te revela: atacar (aunque sea a un blanco inexistente — el grito fue público), `ir` normal, o ser descubierto. Colarse encadenado no difunde ni la salida. Toda reubicación del motor (transición, fin de aventura, admisión) limpia el sigilo.
- Emboscada: tu ataque desde oculto recluta SOLO a tu víctima; las demás criaturas entran cuando alguien las ataca.

### 16.7 Quests

**Objetos a la vista (Marco, 2026-09-25):** todo lugar que muestra un objeto (tienda, inventario, recompensas, avisos) lo muestra con el id que se escribe («Poción (pocion)»), y el inventario agrupa repetidos. Los ejemplares iguales siguen siendo intercambiables: no hay objetos con estado propio.

**Gramática visual de los mensajes (Marco, 2026-09-25):** `[ ]` son códigos del sistema (`[1/3]`, `[fin]`), `{ }` son misiones y `« »` es habla. Todo aviso de misión (nueva, avance, cumplida) y cada línea de `misiones` empieza con `{Nombre}`, para que se reconozca aunque llegue pegado a otro mensaje en el mismo paquete.

- TOML en `content/demo/quests/`: `objectives` ordenados (`done_when`, AND), avance automático al girar flags. Progreso por personaje **por id de objetivo** (insertar objetivos no corrompe saves). Quest grupal = objetivos que leen `world.*`.
- Dos entradas (ambas válidas a la vez): `start_when` automático o `give_quest` de una opción. `[complete]` otorga en el vocabulario de opciones (16.2), incluida `complete_found_settlement` (la culminación de una cadena) y `complete_announce` público.
- **Abandonar** (decisión de Marco: el costo es del diseñador). `abandonar <misión>` la quita y marca `abandoned.<id>`; una misión abandonada no vuelve a arrancar sola por su `start_when` (el jugador dijo que no), aunque el contenido puede ofrecerla de nuevo. `abandonar` dentro de una aventura te devuelve a donde entraste (no en pleno combate: primero huir) y marca `abandoned.<aventura>`; la aventura puede declarar un bloque `[abandon]` (lore, effects, set_flags, clear_flags, set_world_flags, announce) con consecuencias inmediatas. Sin bloque, abandonar no cuesta nada.
- **Repetición periódica: después del alpha.** Documentado: la condición que reinicia una aventura será del diseñador (pasa cierto tiempo, un jugador decide algo, una facción crece…), no un temporizador fijo del motor.

### 16.8 Facciones, settlements y canales secretos

- **Facciones** (`content/demo/factions/`): identidad mínima (el costo/beneficio de pertenecer es contenido). El motor lee membresía en: condiciones `faction.*`, stances de encounters (16.5) y stances de raids. Alta/baja/cambio solo por opciones de contenido; exclusiva (un slot de settlement por radio la fuerza, §6).
- **Canales secretos** (`[secret_channels.*]` en campaign.toml): clave real minteada en runtime (`secrets.token_bytes` — la única excepción documentada al determinismo), entregada por DM (`give_channel`), rotada por `rotate_channel` contra `keep`. `canales` te lista las tuyas.
- **Settlements** (`[settlements.*]`): EL PREMIO. Template con `found_when` (la cadena dura), `faction`, `region`. Al fundarse, de una vez: sala nueva caminable en el mundo, announce en la región, clave minteada y entregada a los miembros vivos de la facción, slot de radio del DM aprovisionado en runtime (con backoff y reintentos). Fundación idempotente; orden de fundación = asignación de slots, persistido.
- **Raids** (`[[raids]]`): banda que pasa cada ~`every` s (jitter sembrado) por sus `locations`; a cada presente le roba con `chance`% un `amount` (dados), modificado por facción (`chance_mod`; −100 = ni te tocan), y un ejemplar de cada objeto de `take_items` que lleve (también lo puesto: perder el último ejemplar lo quita). Announce por canal + DM a cada víctima. Respeta la solvencia (nunca deja oro negativo).

### 16.9 Mundo, aventuras y canales

- **Mundo abierto** (`[world]`): salas planas persistentes, cada una un canal fijo (slots 1–3) con el nombre de la sala; `spawn` de nacimiento; `welcome` (lo que oye un recién nacido). **Aventuras** (`content/demo/adventures/`): instanciadas, grafo de capítulos (`paths` con condiciones sobre flags de instancia, `terminal`, `return_to`), salas propias sobre slots reciclados (4–5) que en la radio se llaman como **frecuencias genéricas de la campaña** `aventura1`, `aventura2` (`adventure_channel` en `[campaign]`), con la clave de la campaña y compartidas por TODAS las aventuras — nunca como salas (reciclar haría mentir al nombre) ni como aventuras (`cuervo1` no significa nada en el próximo quest); el DM siempre dice «(canal aventura1)». Cada capítulo puede declarar `announce`: la narración de su llegada, transmitida por todas las frecuencias de la aventura junto con dónde se juega cada sala. Donde queda el grupo va además **la descripción del lugar, una sola vez y para todos** (Marco, 2026-09-25: antes llegaba por DM a cada uno). Por DM, cada miembro recibe solo un aviso: «La historia avanza: sigue en el canal aventura1.». `entry` (hook) + `prologue` opcional, roster con `home`/`door`, `[abandon]` opcional. Una radio se aprovisiona **una vez** (`setup_channels.py <puerto>`) y sirve para cualquier aventura que use las frecuencias genéricas. **Opción abierta:** una aventura puede nombrar las suyas (`channels`, exactamente 2) y darles clave propia (`key_phrase`, solo con `channels`: el mismo nombre genérico con otra clave sería indistinguible) — para frecuencias cuyo nombre es un secreto a descubrir (setting post-apocalíptico); las radios de los jugadores se aprovisionan con `setup_channels.py <puerto> --adventure <id>`; la del DM se re-sintoniza sola en runtime: cuando arranca una aventura con frecuencias propias escribe sus slots 4–5, y al terminar vuelve a las genéricas, igual que hace con los settlements. Costo aceptado (Marco, 2026-09-24): quien jugó la aventura anterior puede escuchar la siguiente. Con `max_running = 1` nunca hay dos aventuras disputando los slots. Slot 6 = settlements; slot 7 = wildcard reservado (secretos presentes en el juego). Canal 0/LongFast jamás lleva tráfico del juego. El loader exige que los nombres de radio sean **únicos** en todo el contenido (salas del mundo, settlements, canales secretos, las frecuencias genéricas y las propias de cada aventura) y que un capítulo no tenga más salas que frecuencias (2).
- **Bestiario** (`content/demo/bestiary/`): definición separada de placement (reskin sin tocar historias); overrides inline por aventura. Monstruos: hp/damage/hit_chance/loot_gold/loot_items/perception/initiative/on_noticing (shout|quiet|attack). NPCs también declaran on_noticing (shout|quiet).
- **NPCs** (`content/demo/npcs/`): definición (+ `perception`) separada del placement (mundo o capítulo). Diálogo = el grafo de 16.2; la presencia se rechequea (reubicarte cancela el diálogo).
- **Objetos (decisión de Marco, 2026-09-30; antes: «Equipo vs. usables», 2026-09-24):** registro por campaña en `items/*.toml` (`[[items]]`: `id`, `name`, `description`). Todo lo que nombra un objeto (opciones, `[complete]`, tiendas, `loot_items`, `take_items` de patrullas, bloques `use`) nombra un id del registro; el loader rechaza el resto. Un objeto es una de tres cosas: *equipo* (`slot`, uno de `[equipment] slots` de la campaña, + `bonus` sobre attack/hit_chance/stealth/perception/initiative, negativos permitidos), *usable* (bloque `[items.use]` en el vocabulario de las opciones: effects —incluido `hp`—, flags, world flags, give/take_items, announce, lore, `conditions`; `consumed` por defecto true) o *solo se lleva* (un trofeo, una llave). Nunca equipo y usable a la vez. **Toda lectura de esas stats incluye lo puesto**: un único accesor, `WorldState.stat_of`, lo usan el combate (acierto, daño), la iniciativa, el sigilo y la percepción (ambos lados) y las tiradas de parlamento; `estado` muestra los totales y lo puesto; `inventario` marca «(en uso)»; comprar equipo avisa cómo equiparlo. Cantidades = ids repetidos. **Perder el último ejemplar de algo puesto lo quita** (venderlo, trocarlo, que te lo roben): una sola regla, `state.remove_items`.
- **Tiendas** (`[[shops]]` en campaign.toml): varias, una por sala (del mundo, de un settlement o de una aventura), con `id`, `location`, `[[shops.sells]]` (`item`, `price`, `stock` opcional) y `[[shops.buys]]` (`item`, `price`); sin `buys` no compra nada. El precio es de la tienda. El stock vive por tienda y objeto en el save; vender a una tienda que también vende ese objeto con stock lo devuelve al estante. Avisos del loader: objeto que nada da/vende/suelta (un estante con `stock = 0` no cuenta), dos objetos con el mismo nombre (escribir el nombre siempre da el primero), slot sin objetos, tienda que compra más caro de lo que alguna vende (imprime oro), sala de tienda cuyo id existe en varios lados, lista de la tienda que no cabe en un paquete. Rechazos (revisión 2026-09-30): campos desconocidos en `[[shops]]` y claves desconocidas en un archivo de `items/` (un `[[shops.buy]]` o `[[item]]` mal escrito), tablas con la forma equivocada (`[items]`, `[shops]`, `sells = ["pocion"]`), un `use` vacío, ids de objeto que no son `snake_case` en minúscula, y decimales en `price`, `stock` y `bonus`. El save rechaza stock negativo y el marcador de la migración 5→6 en un save de formato 6; el stock de algo que la tienda ya no vende con stock limitado se descarta con una nota.
- **PSKs legibles**: `key_phrase` → clave AES128 canónica que se lee como palabras (publicable en un tablón). ~~Claves de aventura propias~~ — desde 2026-09-24 las frecuencias de aventura usan la clave de la campaña (ver arriba).

### 16.10 Infraestructura visible para el diseñador

- **Persistencia** (`mmmrpg/engine/saves.py`; el save vive en `saves/<campaign_id>.json`): snapshot JSON atómico (`SAVE_FORMAT` 6, migración automática desde 2; la de 5→6 reparte el stock de la tienda única a la tienda que vende cada objeto con stock), restore estricto con nombres de referencia en los errores (salvo conversaciones a medias desactualizadas: se cierran con aviso). El reloj de pared nunca se persiste (deadlines re-arman al arrancar).
- **Loader con higiene**: valida referencias cruzadas (flags que nadie gira, condiciones sobre quests inexistentes, salas fantasma, nombres de canal >11 bytes…) y avisa por consola (`content_warnings`) de: listas de opciones que no caben enteras en un paquete (nunca se parten), narrativas largas (incluida la presentación del NPC), anuncios de capítulo largos, y **cualquier texto fuera de Latin-1** (el T-Deck no muestra, por ejemplo, la raya `—`).
- **Duplicar antes que perder (decisión de Marco, 2026-09-25):** un DM se reenvía cuando el firmware reporta un fallo explícito (`MAX_RETRANSMIT`), aunque a veces el primero sí haya llegado y solo se perdió el ACK. Mejor un duplicado ocasional, que la numeración `[n/N]` deja ver, que un mensaje perdido. No se reduce `dm_tries`.
- **Nombres de radio = voz del personaje (Marco, 2026-09-25):** todo cliente de Meshtastic firma los mensajes de canal con el nombre que el nodo declaró de sí mismo; nadie lo verifica. Se recomienda a los jugadores ponerle a su radio el nombre de su personaje, para que su charla quede en personaje. El DM sale como «GM» (el T-Beam se llama `GM_demo` / `GM`). Consecuencia **aceptada como parte del juego**: una radio puede llamarse como otro personaje y hablar «como él» en un canal. Es engaño social, coherente con un juego de diplomacia. El motor no es suplantable, porque confía solo en el id del nodo (`!xxxxxxxx`). **Idea abierta:** un comando para que el DM diga qué personaje juega cada radio, si el engaño llega a molestar más de lo que aporta.
- **Identidad del DM (banco 2026-09-24):** una radio que nunca oyó la clave pública del DM no puede mandarle DMs cifrados (PKC) y falla en silencio: dos T-Echo recién aprovisionados no llegaban al T-Beam. El firmware solo anuncia su NodeInfo cada varias horas y por el canal 0, que el juego no usa. Por eso el host anuncia su NodeInfo (con `wantResponse`) por el canal de DM del juego (slot 1) al arrancar, cada 30 min, tras cada reconexión y —a lo sumo uno por minuto— cuando oye a una radio presentarse a todos (una radio nueva lo hace al encenderse; escuchar el canal 0 está permitido, transmitir no). Las respuestas a su propio anuncio llegan dirigidas al DM y no cuentan (si no, se re-anunciaría cada minuto). Si un jugador nuevo «no recibe respuesta», reiniciar su radio fuerza el intercambio. El anuncio lleva el User **completo** de la radio, MAC incluida: la firmware se entrega a sí misma sus propios broadcasts y escribe ese User sobre su propia entrada; sin MAC, al reiniciar cree que su número está ocupado y elige otro al azar (el T-Beam cambió de id en cada reinicio del 2026-09-25 por esto). Si la radio no reporta MAC, no se anuncia.
- **Radio del host**: si la radio del DM se cae (USB, reinicio), el host la reabre solo con reintentos espaciados, sin perder la bandeja (tampoco si el primer reintento falla). Si la radio no vuelve después de escribir el canal de un settlement recién fundado, ya no se aborta el host: pasa a esa misma reconexión. El aprovisionamiento escribe todos los canales en **una sola transacción de configuración** (escribir de a uno reiniciaba las ESP32 a mitad). En el script hay hasta 6 intentos; dentro del loop del juego (settlements) solo 2, porque mientras aprovisiona nadie es atendido — si falla, reintenta más tarde con backoff.
- **Blocklist**: archivo de nodos bloqueados, recargable en caliente en el host.
- **Telemetría**: CSV opcional (una fila por rx/tx/ack con hops/SNR) para calibración.
- **Herramientas**: `python -m mmmrpg.host <campaña> <puerto>` (el nodo-DM) y `python -m mmmrpg.host.play <campaña>` (simulador de terminal); `tools/dialogue_graph.py` (grafo Mermaid de un diálogo, para diseñar), `tools/content_explorer.py` (recorre cada opción del contenido y reporta problemas; `tools/` es para autores de contenido y nunca abre una radio, `scripts/` es operación y radios), `scripts/rf_party.py` y los escenarios `rf_molino`/`rf_tregua`/`rf_cripta` (partidas guionadas de tres jugadores sobre radios reales), `scripts/setup_channels.py` (aprovisionar radios; `--qr` genera el QR único), `scripts/calibrate.py` (calibración de campo: proximidad/RSSI —solo aconseja la potencia para `radio.toml`—, barrido de `send_gap`, techo de jugadores concurrentes).
- **Interfaces de terminal (Textual)**: `mmmrpg/ui/gm_cockpit.py` — la cabina del DM (dashboard del mundo + log vivo + palancas de GM de `mmmrpg/engine/gm.py`; `--sim` para prototipar sin radio, con inyección de jugadores). `mmmrpg/ui/player_client.py` — el cliente multi-jugador (pestaña por radio serial o por jugador simulado, canales con no-leídos, ficha, apuntes, DMs jugador↔jugador estructuralmente privados). Las palancas del GM son motor (`mmmrpg/engine/gm.py`), no UI: cualquier front-end las maneja.
- **Determinismo**: todos los streams de RNG (creación, combate, diálogo, raids, sigilo) sembrados y persistidos; una partida es reproducible desde el seed. Única excepción: las PSK secretas.

---

### 16.11 Calidad: tests, mutaciones y banco de radio

- **Mutation testing (2026-09-24).** Primero una pasada a mano (87 mutantes elegidos sobre el código nuevo) y luego `mutmut` sobre todo el motor. La configuración está en `pyproject.toml`: `mutmut run`, y después `mutmut results`. Siempre se corre aislado: `systemd-run --user -p MemoryMax=6G` y `ulimit -v` por proceso, porque un mutante en bucle infinito agotó la RAM y tumbó VSCodium.
- **Lo que encontró:**
  - Los tests leían el TEXTO de las respuestas, nunca a quién ni por dónde iban. Ahora `Reply` se valida al nacer: tipo `dm`/`channel`, destino no vacío y texto de tipo texto. Lo mismo para `ContentError`, `SaveError` y `GmError`, que exigen un mensaje.
  - Ramas enteras sin ejecutar, cubiertas ahora con tests de tabla:
    - cada rechazo de un save corrupto (`tests/test_save_corruption.py`);
    - cada validación de contenido (`tests/test_content_validation.py`);
    - los bordes de escenas y diálogos, combate y estado.
  - Las condiciones `not.`/`world.` en las salidas de capítulo no tenían ningún test.
  - Un bug: cerrar una conversación con un comando por DM dejaba colgado el reloj de la escena. Ahora hay un único `interaction.close`.
  - Código muerto: cuatro helpers de `WorldState`, dos de ellos del peligroso tipo «buscar la aventura por id de sala».
- **Números (3 pasadas, 11 mil mutantes):**
  - detectados: 7.728 → 8.537 → 8.643;
  - sobrevivientes: 2.830 → 2.072 → 2.021;
  - sin cobertura: 472 → 409.
  Lo que sobrevive es mayormente de bajo valor, y de ahí no se persigue el 100%:
  - cambios en textos para el jugador;
  - defaults de campos opcionales;
  - contexto de mensajes de error y logs;
  - mutantes equivalentes (p. ej. un argumento ignorado cuando se da el destino).
  Quedan sin tests el arranque por terminal de `mesh_host.main` (hoy `mmmrpg/host/__main__.py`) y la ruta de hardware de `boot` (hoy `HostSession.boot`, `mmmrpg/host/session.py`); esas las ejercita el banco de radio.
- **Revisión de código de la noche:** 10 hallazgos, 9 corregidos con tests:
  - el disparador de NodeInfo podía inundar el canal (ahora cuenta una vez por remitente y sesión, leído de forma atómica);
  - quien toma la palabra oculto se revela;
  - tomar la palabra no borra una conversación privada;
  - el DM re-sintoniza sus slots 4–5 cuando una aventura con frecuencias propias arranca y termina;
  - un anuncio fallido se reintenta al minuto;
  - las operaciones del GM ya no disfrazan bugs internos de rechazos;
  - el aviso de largo del mensaje de misión cumplida usa el texto real (`quests.completion_text`).
  El décimo (un save con equipo desactualizado se rechaza) queda así por la regla de restauración estricta.
- **Explorador de contenido** (`tools/content_explorer.py`, corre como test y también suelto con `python tools/content_explorer.py [campaign.toml]` —la demo por defecto—; pedido de Marco: «revisa todas las posibles opciones… cada camino y cada diálogo»). Recorre y responde **cada opción de cada conversación**: NPCs del mundo y de aventuras (también en escena pública, con dos jugadores), parlamentos (tiradas en los dos sentidos), prólogos y orígenes, cada transición de capítulo y cada objetivo de misión. Cada rama corre en su propia copia del mundo, con perfiles de personaje armados desde las condiciones del camino hasta esa opción. Una opción que pide objetos (`take_items`) se responde llevándolos (el trueque tiene que poder hacerse) y otra vez sin ellos (rechazo amable, la charla sigue). Revisa que no haya fallos, que cada paquete quepa y sea Latin-1, y que toda conversación termine con `[fin]`. Usa además cada objeto usable del registro (llevándolo, con el perfil que piden sus `conditions`, y otra vez sin lo que pide) y compra y vende cada línea de cada tienda en su sala. Reporta las opciones que ningún personaje podría ver. Hoy, en la demo: 201/201 elementos (opciones, transiciones, objetivos, usos de objetos y líneas de tienda), 0 problemas. Para asegurar que puede fallar, sus propios tests le plantan un defecto.
- **Banco de radio automático:** `scripts/rf_party.py` lleva a tres jugadores guionados por la demo entera, con el DM real (`HostSession`), y mide la entrega de DMs. Detalle en `design_docs/playtest_notas.md`.

## Apéndice: principio de coherencia del diseño

Cada decisión refuerza a la siguiente: el juego es ligero *porque* es determinista y de texto; esa ligereza hace viable el nodo solar portátil; el nodo portátil hace posible "llevar el mundo a los jugadores"; el texto telegráfico encaja con el límite de tamaño de LoRa; el modelo de canales-por-ubicación da eficiencia (broadcast) e interacción social en una sola decisión; la presencia-como-autorización elimina la necesidad de garantías de la radio; el reenvío escalonado logra fiabilidad sin depender de la plataforma; y la frontera motor/contenido convierte un juego en una plataforma para que la comunidad haga juegos. El resultado: un MMO asíncrono que respira al ritmo del día de sus jugadores.
