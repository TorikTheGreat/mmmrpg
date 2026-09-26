# Notas de playtest

Observaciones de Marco jugando sobre radio real, anotadas en el momento.
Cada nota es un pendiente hasta que se implemente (o se descarte).

## 2026-09-24 — T-Deck (jugador) + T-Beam (DM), campaña demo

- [x] **El tutorial no es evidente.** Al nacer, el jugador no sabe que existe.
  Propuesta de Marco: que el DM mande un mensaje al nacer explicando cómo
  empezar el tutorial (p.ej. «habla con Mira en la plaza: `hablar pregonera`»).
  → HECHO: `welcome` de campaña al nacer («hablar Mira»).
- [x] **Hablar con un NPC por su nombre no funciona.** Marco escribió `hablar Mira`
  (el nombre que muestra `mirar`) y el motor solo acepta el id `pregonera`.
  Lo natural es aceptar también el nombre (o una palabra de él).
  Agravante visto después: `hablar Borin` (mayúscula) también falla contra el
  id `borin` — la búsqueda distingue mayúsculas. Los argumentos del jugador
  (NPCs, salas, objetos, blancos de ataque) deberían compararse sin distinguir
  mayúsculas ni tildes: el teclado del T-Deck pone mayúscula inicial solo.
  → HECHO: `engine/names.py`: id o nombre, sin mayúsculas ni tildes, una palabra si no es ambigua; en hablar, atacar, ir/colarse, comprar, usar, abandonar.
- [x] **Ráfagas de DMs: orden ambiguo.** Tras «Sí, explícame» llegaron 4 DMs
  seguidos y Marco no pudo saber si estaban en orden. Ya hay 3 s entre envíos
  (`SEND_GAP`); la causa probable es el reintento del firmware (un DM perdido
  llega después del siguiente). Propuesta de Marco: numerar las ráfagas
  `[1/4]`, `[2/4]`… cuando van varios mensajes seguidos al mismo destino.
  Complemento: fusionar DMs consecutivos al mismo jugador en un solo paquete
  cuando caben en 180 bytes (menos aire, menos chances de desorden); numerar
  solo lo que no cabe.
  → HECHO: `engine/delivery.py`: fusión en paquetes, numeración `[n/N]` en ráfagas de DMs.
- [x] **Orden de origen raro en el tutorial.** El avance de misión («ve a la
  tienda…») sale DESPUÉS del prompt de la lección siguiente de Mira, que aún
  no se contestó: el jugador lee la instrucción antes que la lección.
  → HECHO: las opciones van siempre al final de la ráfaga («la pregunta va última»).
- [x] **Comando `repetir`.** Que el jugador le pida al DM reenviar lo último que
  le mandó, por si un mensaje no llegó completo. Encaja con la numeración
  `[n/N]`: el jugador ve que falta el 3/4 y pide repetir. Implementación: el
  motor recuerda por jugador su última ráfaga de DMs (en memoria basta). Solo
  reenvía por DM, al que la pide, así que no gasta aire de los demás.
  → HECHO: `repetir` reenvía la última ráfaga tal cual.
- [x] **Consultar sin cerrar la conversación** (decisión de Marco). `estado`,
  `inventario` y `misiones` se pueden usar en medio de un diálogo sin cerrarlo;
  el resto de acciones sí lo cierran. Motivo: antes de aceptar una misión hay
  que poder ver si estás preparado, si tienes el objeto que el NPC pide, o si
  ya tienes otra misión que preferís terminar. (Hoy `estado` cerró la charla
  con Mira.) A decidir al implementar: (a) tras la consulta, recordar en una
  línea que la charla sigue abierta («sigues hablando con Mira: responde con un
  número»). DECIDIDO: `ayuda` y `canales` entran en la misma lista (son solo
  de lectura). Lista final: estado, inventario, misiones, ayuda, canales.
  → HECHO: con recordatorio + opciones de nuevo.
- [x] **`estado` debería decir dónde estás.** En el T-Deck la vista de canales es
  caótica, así que Marco juega desde el menú de mensajes (DMs) y ahí es fácil
  perderse. Agregar la ubicación actual a la línea de estado (nombre + id de
  sala, p.ej. «· en Tienda de Borin (tienda)»). Cabe: la línea usa ~75 de 180
  bytes. Observación de fondo: el jugador de DMs puro existe, y el juego debe
  poder jugarse sin mirar los canales.
  → HECHO: `· en <sala> (canal)` al final de la ficha.
- [x] **Opciones siempre en un mensaje propio e indivisible** (decisión de Marco).
  Al abrir el diálogo con Borin, nombre + descripción + pregunta + opciones
  superaron 180 bytes; el transporte cortó en el último salto de línea y la
  opción 3 llegó en otro paquete. Regla: la narrativa (descripción, lore,
  pregunta) va en su mensaje, y la LISTA DE OPCIONES en uno aparte que nunca se
  parte — el jugador ve todas las opciones o ninguna, nunca decide con la lista
  a medias. Si un bloque de opciones solo no cabe en 180 bytes, es error de
  contenido (el loader debe avisarlo).
  → HECHO: `Reply.block`: la lista nunca se parte y va última; el loader avisa si no cabe.
- [x] **(técnico) Hueco en la higiene de largo.** El chequeo de 180 bytes del
  loader no incluye la presentación del NPC («Borin, el tendero — …») que se
  antepone al primer paso del diálogo; el caso de Borin pasó sin aviso.
  → HECHO: la narrativa se mide con la presentación del NPC.
- [ ] **(observar) Coordinación de grupo: asíncrona, por diseño.** Marco confirma
  el modelo: no hay "formar grupo"; cada jugador entra por su propio gancho y
  prólogo cuando quiere, todos a la MISMA instancia (una corriendo a la vez),
  el tardío entra al capítulo actual, y la coordinación ("¿vamos esta noche?")
  es social, en los canales. Caso a vigilar en el playtest: si el primero
  termina solo antes de que llegue el segundo, la instancia se cierra y el
  segundo entra a una nueva (enemigos repuestos).
- [x] **Aventura principal única + seguimiento** (idea de Marco). Repetir la
  misma aventura da impresión de mundo NO persistente. Propuesta: la aventura
  principal se juega una vez; ganada, pasa a un seguimiento (Borin: «se
  deshicieron del jefe de los Cuervos, pero sus mercenarios todavía vienen cada
  tanto»). Lo que YA sale con contenido: el seguimiento entra con
  `world.hierro_recuperado` (la victoria ya marca ese flag de mundo y Borin ya
  lo lee). Lo que BLOQUEA: apagar la principal una vez ganada exige mostrar la
  opción de Borin «solo si NO se recuperó el hierro», y el DSL no tiene
  negación. Es el hueco ya conocido (diálogos farmeables); esta idea lo vuelve
  prioritario — candidato: verbo `not.<condición>` en el DSL.
  **Instancias a arreglar en el contenido demo cuando exista la negación:**
  (1) Borin re-ofrece el encargo ("Preguntar por el robo" → "Aceptar") a quien
  ya lo aceptó: gatear con `not.flag.acepte_el_encargo` y dar un atajo directo
  a "salir hacia la bodega". (2) Mira saluda «¡Recién llegado!» a quien ya hizo
  el tutorial: saludo distinto con `flag.tutorial_iniciado`/`not.…`.
  → HECHO (motor + demo): `not.` en el DSL; Borin ya no re-ofrece el encargo y deja de ofrecerlo tras la victoria («¿Y los Cuervos?» como eco); Mira ya no saluda «¡Recién llegado!». La aventura de SEGUIMIENTO en sí no se escribió (es contenido de campaña).
- [x] **`misiones` muestra solo las activas** (decisión de Marco). Las cumplidas
  van a `misiones cumplidas`, para que la lista del día a día sea corta y
  legible (a la larga las cumplidas crecen sin fin). Detalle a resolver: si no
  hay activas, decirlo y sugerir `misiones cumplidas`.
  → HECHO: `misiones` / `misiones cumplidas`.
- [x] **Prosa de la lista de misiones: dos puntos, no raya.** «El hierro de
  Borin — Da con la banda…» se lee mal; debe ser «El hierro de Borin: Da con la
  banda…». Revisar las demás líneas de misión en `vocab_es.py` (QUEST_LINE,
  QUEST_ADVANCED, QUEST_LINE_DONE) con el mismo criterio.
  → HECHO.
- [x] **El T-Deck no renderiza la raya `—`.** Hipótesis casi confirmada: su
  fuente cubre solo Latin-1 — Marco confirma que «» y · se ven bien (ambos
  Latin-1); `…` nunca se usó en ningún texto, así que no hubo prueba. El único
  carácter no-Latin-1 que llega al jugador es la raya `—` (51 apariciones entre
  contenido y `vocab_es.py`, algunas en comentarios TOML que no importan).
  Arreglo:
  regla de que todo texto player-facing sea Latin-1, que la cumpla el loader
  (aviso por carácter fuera de rango, como el de 180 bytes) y un test sobre
  `vocab_es.py`. Probar también la app del teléfono (probablemente renderiza
  todo, pero el mínimo común es el que manda).
  → HECHO: rayas fuera de los textos que llegan por radio; el loader avisa de todo carácter fuera de Latin-1 en el contenido.
- [x] **El tutorial no enseña a pelear ni a colarse.** Al llegar a la bodega
  Marco no sabía qué podía hacer: el tutorial de Mira solo cubre mirar/estado/
  inventario/moverse/comprar. Faltan lecciones de `!atacar` (acción pública,
  por canal) y `colarse` (emboscada). Candidato: extender el tutorial, o un
  micro-tutorial al entrar a la primera aventura.
  → HECHO: Mira suma el paso «peligros» (pelear, colarse, `!!`, `usar`, `abandonar`).
- [x] **Al entrar a una sala no se ven las salidas ni las acciones.** La entrada
  a la bodega mostró solo las descripciones del patio y la bodega; no quedó
  claro que eran dos lugares a los que moverse, ni qué hacer. `mirar` hoy NO
  lista a dónde se puede ir (las salidas solo aparecen en el error de `ir`).
  Propuesta: que `mirar` (y la llegada) incluyan «Puedes ir a: patio» y, si hay
  criaturas, algo como «Hay un bandido aquí».
  → HECHO: `mirar` lista criaturas y salidas, una cosa por línea.
- [x] **El cambio de capítulo no dice en qué canal quedó la sala nueva.** Al
  pasar a la guarida, la sala pasó al slot 4, que en la radio del jugador se
  llama `patio` (los slots se reciclan por capítulo). El mensaje de llegada
  («La guarida del Cuervo: …») no mostró la etiqueta de canal, así que el
  jugador no sabe que para actuar ahí debe escribir en `patio`. Las etiquetas
  (Hito 9) existen; el banner de transición de capítulo no las usa.
  **Propuesta de Marco:** anunciar el cambio de capítulo en el canal de la sala
  que se cierra (p.ej. `patio` tras vencer al bandido): una breve descripción
  narrativa de lo que pasó + las instrucciones de dónde se juega ahora cada
  sala («La guarida se habla en el canal patio»). Ojo técnico: la instrucción
  NO puede ser renombrar el canal en la radio — en Meshtastic el nombre es
  parte de la identidad del canal (hash nombre+clave); renombrarlo lo rompe.
  El texto narrativo del anuncio es contenido (un campo del capítulo).
  → HECHO: `announce` del capítulo por todas las frecuencias y por DM, con dónde se juega cada sala.
- [x] **DECISIÓN (Marco): los canales de aventura llevan nombres neutros, no de
  sala.** Motivo: al reciclar slots por capítulo, un canal con nombre de sala
  miente (`patio` llevando la guarida) — confuso, y triplemente para quien
  recién entra. Regla: los canales del MUNDO siguen con nombre de sala (nunca
  se reciclan, nunca mienten); los dos slots de AVENTURA se llaman como
  frecuencias de la aventura (p.ej. `cuervo1`/`cuervo2`: aventura + número,
  ≤11 bytes; el sabor diegético del nombre es decisión de contenido), y el DM
  dice siempre dónde está cada sala («Estás en la guarida (canal cuervo1)»).
  Descartadas: un canal por sala sin reciclar (limita la aventura a 2 salas en
  total) y reaprovisionar las radios de los jugadores en cada capítulo
  (inviable). Esto REEMPLAZA el problema de la nota «el cambio de capítulo no
  dice en qué canal quedó la sala» — el anuncio de capítulo propuesto por Marco
  sigue en pie, ahora simple («El Cuervo te espera en la guarida: canal
  cuervo1»). Toca: aprovisionamiento, mapa de canales/etiquetas, mensajes,
  schema de aventura (nombre base de sus frecuencias) y la guía de diseño.
  → HECHO: `channel_base` → `<base>1/2`; aprovisionamiento, etiquetas, cliente y mensajes. REVISADO por Marco (2026-09-24): nombres genéricos de campaña (`adventure_channel`, por defecto `aventura1/aventura2`) con la clave de la campaña, compartidos por todas las aventuras — «si hay más de un quest el nombre de cuervo pierde el sentido». Se aprovisiona una vez (`setup_channels.py <puerto>`). Opción abierta (Marco): una aventura puede declarar sus propias frecuencias (`channels`, y `key_phrase` opcional) — renombrar canales es mecánica del setting post-apocalíptico; entonces se aprovisiona con `--adventure <id>`. PENDIENTE: reaprovisionar el T-Beam y el T-Deck antes del próximo playtest (Marco lo pedirá).
- [x] **DECISIÓN (Marco): escenas de diálogo públicas en canales de aventura.**
  Origen: en la guarida cada jugador hablaría con Tolo por DM y todos oirían lo
  mismo (N veces el mismo texto por el aire). Diseño:
  - `!hablar <npc>` en un canal de AVENTURA abre una escena pública (una sola
    transmisión para todos). Solo aventura: el mundo es el espacio de lo
    privado y político; la limitación es deliberada y genera diseño. `hablar`
    por DM sigue siendo privado en todas partes.
  - Tiene la palabra el primero que habla (estilo Baldur's Gate 3); a los demás
    el DM les dice en privado que su personaje está escuchando. Timer como el
    de combate: si el que habla calla, el canal lo anuncia y el primero que
    responda toma la conversación. Respuestas en canal: `!1`, `!2`…
  - **Puntos de decisión con consecuencias** (lo que no es solo color): los
    decide CADA jugador presente, no el más rápido; las consecuencias
    personales (fama, recompensas, flags) le caen a cada uno según su
    elección. Las opciones pueden llevar a cada jugador a una sala distinta:
    el desacuerdo se vuelve BIFURCACIÓN, no pelea entre jugadores.
  - Quien no responde el punto de decisión: la decisión lo espera sin plazo
    (puede tomarla después por DM); los demás siguen. Un timer no decide lo
    moral por nadie.
  - Lo que elige cada uno se ve en el canal por defecto (drama de grupo); el
    contenido puede hacerlo privado.
  - **Subgrupos con objetivos distintos u opuestos** (idea de Marco): tras la
    bifurcación, cada subgrupo persigue su objetivo; el primero que lo cumple
    decide lo que sigue — cambia el capítulo para TODOS, interrumpiendo al otro
    subgrupo, con la narración de lo que logró el grupo ganador. El motor ya lo
    soporta casi entero: varias salidas del capítulo con condiciones distintas
    (la primera en cumplirse gana y reubica a todos los vivos), y la narración
    es la descripción del capítulo de destino + el anuncio de cambio de
    capítulo. El grafo decide si las ramas se reúnen o divergen.
  - Límites del motor: un solo capítulo activo por aventura, así que la
    bifurcación vive dentro de las ≤2 salas del capítulo actual.
  - A implementar: `!hablar` público + turno con timer; puntos de decisión
    por jugador; opción que mueve a su sala a quien la elige; marca de
    contenido «solo privado» para NPC/paso. A verificar: que un cambio de
    capítulo a mitad de combate cierre limpia la pelea del otro subgrupo.
    Empates: gana la salida listada primero (determinista). Tono a probar en
    playtest: objetivos opuestos = carrera competitiva entre jugadores.
  → HECHO: `!hablar` público, voz con reloj y toma de palabra, `decision`, `private_choice`, `move_to`, NPC `private`. Tolo es el punto de decisión de la demo.
- [x] **Abandonar y repetir** (Marco). **DECIDIDO (2026-09-24):** (1) el
  costo de abandonar lo decide el DISEÑADOR, no el motor — depende de la
  narrativa; el motor solo ofrece `abandonar` y deja las consecuencias abiertas
  al contenido. (2) Las aventuras periódicas van DESPUÉS del alpha, pero bien
  documentadas: la condición que reinicia una aventura también es del
  diseñador (pasa cierto tiempo, un jugador toma una decisión, una facción
  llega a cierto tamaño…), no un temporizador fijo del motor. Precisa la nota de «aventura principal
  única»: la repetición es una PROPIEDAD DE CADA aventura/misión, no una regla
  global. La principal se juega una vez; otras pueden repetirse de forma
  periódica y, como el grafo admite varios finales, terminar distinto la
  próxima vez. Y si a un jugador no le gusta lo que pasó, siempre puede
  abandonar. Estado del motor: (a) NO existe `abandonar` — de una aventura
  hoy solo se sale ganando o perdiendo; hay que decidir qué cuesta abandonar
  (volver al mundo limpio, o dejar marca); (b) una aventura ya puede
  rejugarse si su condición de entrada lo permite, pero una MISIÓN cumplida
  queda cumplida para siempre en el personaje; (c) lo periódico («vuelve cada
  tanto») pide un mecanismo nuevo de disponibilidad en el tiempo (enfriamiento).
  → HECHO (lo decidido): `abandonar` aventura/misión, marca `abandono.<id>`, bloque `[abandon]` opcional. Periódicas: documentadas, después del alpha.
- [x] **(contenido demo) Tolo: la opción de dejarlo atado no tiene motivo.**
  «Dejarlo atado — un testigo menos» presupone que el personaje oculta algo:
  crueldad sin motivo, elección arbitraria. Propuesta de Marco: que el motivo
  sea desconfianza razonable (no sabemos si creerle que es prisionero del
  Cuervo; habla incoherente, podría atacarnos) — convierte la elección en un
  dilema real. Consecuencia a ajustar en coherencia: la marca `rep.desalmado`
  (y su anuncio y la misión de redención) asume crueldad; con motivo de
  prudencia debe ser algo como «el que abandonó al aprendiz de Borin» — el
  pueblo no conoce tus razones, solo lo que hiciste. Criterio general para
  la guía de diseño: el motivo de una opción y su consecuencia deben
  coincidir.
  → HECHO: motivo de desconfianza; marca `rep.abandono_al_aprendiz`.
- [x] **PRIORIDAD: no se pueden usar objetos (`usar pocion`).** **DECIDIDO
  (2026-09-24): usar un objeto en combate gasta el turno** (curarse es la
  acción del turno: ¿curo o pego?). Marco compró y
  recibió pociones (tutorial + reja) y al llegar al jefe no hay forma de
  usarlas: no existe el comando y los objetos no tienen efecto mecánico (gap
  conocido: `heal`/`damage` de la tienda son decorativos). Confirmado en
  playtest que comprar algo que no hace nada rompe la confianza. Necesita:
  comando `usar <objeto>` + efectos de objeto declarados en contenido
  (curar, y la espada con su daño), consumibles que se gastan.
  → HECHO: `usar` con `heal`; en combate gasta el turno. DECIDIDO por Marco (2026-09-24): equipo ≠ usables; comando `equipar`, un slot por tipo, el `damage` del arma suma a ATQ → HECHO.
- [x] **(contenido demo) Tras liberar a Tolo no queda claro qué sigue.** La
  ficción dice «el hierro está detrás del trono», pero el trono no es
  interactuable: lo que cierra el capítulo es vencer al Cuervo, y nada lo
  dice (la misión solo dice «Recupera el hierro», y `mirar` no muestra al
  Cuervo). Arreglo: que el objetivo de misión nombre la acción real («Vence al
  Cuervo y recupera el hierro»), y/o que Tolo lo diga («el Cuervo duerme sobre
  él»). Mismo criterio: lo que la ficción promete debe ser lo que la mecánica
  pide.
  → HECHO: objetivo «Vence al Cuervo y recupera el hierro»; Tolo lo dice.
- [x] **Atajo para repetir tu último comando** (Marco). Hoy pelear es escribir
  `!atacar x` una y otra vez; en el T-Deck escribir cuesta. Propuesta de
  nombre: `!!` (como en la terminal): repite el último comando del jugador en
  ese mismo medio (canal o DM). No confundir con `repetir` (que el DM REENVÍE
  su último mensaje): nombres distintos a propósito. El motor recuerda el
  último comando por jugador (en memoria basta). De fondo, Marco espera que el
  combate gane opciones (hoy es solo atacar): el atajo alivia, no resuelve.
  → HECHO: `!!`.
- [x] **(técnico) El host no se reconecta si la radio se cae.** El T-Beam se
  reinició a los ~8 s de arrancar el motor (USB disconnect en el kernel); el
  host quedó vivo pero sordo. El nodo solar lo va a necesitar sí o sí.
  → HECHO: el transporte escucha «conexión perdida» y el host reabre con reintentos espaciados, sin perder la bandeja.

## 2026-09-24 (noche) — banco técnico: T-Beam (DM) + 2 T-Echo + Heltec V3, sin Marco

Corrida automática `scripts/rf_party.py`: tres jugadores guionados recorren
la demo entera por radio (creación, `estado`, `repetir`, tienda, `equipar`,
encargo de Borin, dos puertas, pelea compartida con `!!`, cambio de capítulo,
escena pública con Tolo y decisión por jugador, jefe, regreso). Las cuatro
radios se reaprovisionaron (`aventura1/2`, al primer intento: la transacción
de canales funciona en hardware real) y se bajaron a **5 dBm** (antes: T-Beam
10, resto 30) porque están a centímetros.

- [x] **(técnico) Radios nuevas no pueden mandarle DMs al DM.** Los dos T-Echo
  no tenían la clave pública del T-Beam: sus DMs cifrados no salían, en
  silencio (4 min sin nada). El firmware solo anuncia NodeInfo cada varias
  horas y por el canal 0.
  → HECHO: el host anuncia su NodeInfo por el canal de DM del juego (slot 1)
  al arrancar, cada 30 min, tras reconectar y —a lo sumo 1/min— cuando oye a
  una radio presentarse. Para el playtest abierto: si un jugador «no recibe
  respuesta», reiniciar su radio fuerza el intercambio.
- [ ] **(observar) Comandos de canal durante la ráfaga del DM.** Un
  `!hablar tolo` enviado justo durante el anuncio de capítulo se perdió
  (broadcast sin ACK, colisión); el reenvío llegó. Un humano lee antes de
  escribir, pero vale verlo en el playtest abierto.
- [x] **Mensaje de misión cumplida partido por 4 bytes** («[5/5] +25)»).
  → HECHO: aviso nuevo del loader para mensajes de cierre largos; el lore de
  «El hierro de Borin» pierde «dos veces».
- Resultado: los tres jugadores llegaron al final; decisión con Tolo correcta
  por jugador (Ana y Bruno lo liberaron por el canal, Cai lo dejó atado por DM
  y cargó con `rep.abandono_al_aprendiz`). Entrega de DMs: 32/32, 30/30 y
  30/32 (los 2 «perdidos» seguían en vuelo cuando el guion cerró las radios;
  corregido: el guion ahora espera a que se vacíe la cola).
- [x] **(decisión de Marco) DMs duplicados en ráfagas.** 4.ª
  corrida (con el anuncio de NodeInfo ya activo): sin un solo reenvío del
  guion, entrega 31/31, 29/29 y 34/31. Los 3 «de más» de Cai fueron: un
  paquete tardío de la corrida anterior, que la radio guardó y entregó al
  reconectar (comportamiento conocido de Meshtastic), y `[2/3]`/`[3/3]` del
  anuncio de capítulo repetidos. Esto último probablemente viene del
  reintento del transporte: si el firmware no recibe el ACK de un DM que sí
  llegó, lo reenvía una vez. La numeración `[n/N]` deja ver el duplicado.
  Ajustar `dm_tries` es elegir entre duplicar a veces y perder a veces.
  → DECIDIDO por Marco (2026-09-25): «duplicar a veces me parece mejor que
  perder». Se mantiene el reintento ante fallo explícito del firmware.
- Nota: `scripts/rf_playtest.py` (un jugador) quedó desactualizado respecto
  del contenido nuevo; `rf_party.py` lo cubre.

## 2026-09-25 — Marco solo con el T-Deck (DM: T-Beam), mundo desde cero

- [x] **Al nacer, el lugar se dice dos veces.** La ficha termina en «· en Plaza
  del pueblo (plaza)» y la línea siguiente dice «Llegas a Plaza del pueblo
  (plaza).». → HECHO: en el nacimiento la ficha no repite el lugar
  (`status_line(..., place=False)`); `estado` lo sigue mostrando.
- [x] **La bienvenida dice «escríbele … por mensaje directo».** Confuso: no
  se le escribe a Mira sino al DM, y el mensaje ya llega por DM. Propuesta de
  Marco: «escribe aquí» o solo «escribe hablar Mira». → HECHO: «Mira, la
  pregonera, está en la plaza y enseña a los recién llegados. Escribe aquí
  «hablar Mira».»
- [x] **Contestar «2» a Mira terminó la conversación sin aviso.** «¿Alguna
  novedad?» era un final de conversación. Propuestas de Marco:
  1. marcar con un código cuándo termina una conversación;
  2. que el jugador siempre pueda terminarla;
  3. que diálogos informativos como este no la terminen;
  4. un rulebook para el diseñador.
  → HECHO:
  1. el motor cierra toda conversación con `[fin]`;
  2. toda lista termina con «9) Terminar» (9 para que sea la última; máx. 8 opciones por paso). Queda abierto si salir de una pregunta importante debería costar algo;
  3. las preguntas informativas de Mira, Borin y Roque vuelven a su menú;
  4. reglas del diseñador en `docs/campaign-design-guide.md` §0.
- [x] **Tutorial interrumpido sin forma de retomarlo.** Al cortar con Mira a
  mitad del tutorial, «Soy nuevo» ya no aparece (tutorial iniciado) y «Ya
  compré la poción» todavía no. → HECHO: opción «¿Qué me tocaba?»
  (iniciado, sin poción, sin completar) que vuelve a la lección; regla nueva
  en el rulebook («lo que tiene varios pasos se puede retomar»).
- [x] **«hablar Mira» en medio de la conversación con Mira la reinicia.**
  Narrativamente raro: te vas y vuelves a entrar a mitad de la frase.
  → HECHO: `hablar` a quien ya le estás hablando, en el mismo lugar, te
  recuerda la pregunta abierta (igual que `!hablar` en las escenas); hablar
  con otra persona sí cierra la conversación actual (con `[fin]`).
- [x] **Los avisos de misión no se distinguen.** Propuesta de Marco: un
  indicador visual como `{Primeros pasos}`. → HECHO: todo aviso de misión y
  cada línea de `misiones` empieza con `{Nombre}`. Gramática visual: `[ ]`
  sistema, `{ }` misiones, `« »` habla (regla «deja `[ ]` y `{ }` al motor» del rulebook, guía del jugador).
- [x] **Mira repite «Última lección: afuera no todo se compra» tras cada
  respuesta, y la frase no se entiende.** → HECHO:
  - en el motor, una opción que vuelve a su mismo paso ya no repite el enunciado (solo la respuesta y la lista);
  - en el contenido, el enunciado ahora es «Última lección: allá afuera hay peligros. ¿Qué quieres saber?».
- [x] **Roque: las opciones 1 y 3 parecen iguales** («Preguntar por
  rumores» / «¿Qué se cuenta?»), pero una era el gancho de la cripta y la
  otra el mentidero. → HECHO (decisión de Marco): juntas en el mentidero; el
  gancho es el tema «Lo del ladrón de la ladera». Regla nueva en el
  rulebook («las opciones de una lista se leen distintas»).
- [ ] **(contenido, decide Marco) El mismo robo en dos aventuras.** Roque
  dice que al ladrón del puesto de Borin lo vieron huir hacia la cripta
  (goblin); Borin dice que fue la banda del Cuervo (bodega). Pendiente.
- [x] **(técnico) El host no arrancó tras editar a Roque.** Marco estaba en
  plena conversación con Roque; al cambiar sus opciones, la conversación
  guardada apuntaba a opciones que ya no existían y la restauración estricta
  rechazó la partida entera. → HECHO (decisión de Marco): una conversación a
  medias que ya no calza con el contenido se cierra con un aviso en el log;
  todo lo demás sigue estricto.
- [x] **«Solo miraba.» es superflua** con «9) Terminar». → HECHO (con
  Marco): quitadas de Roque y Borin; su sabor pasa al campo nuevo
  `farewell` del NPC, que el DM dice al elegir 9 («Roque vuelve a sus
  jarras. [fin]»). Regla del rulebook «no goodbye-only options»: no escribir opciones que solo
  se despiden; las negativas a una oferta concreta sí se quedan.
- [x] **El aviso de compra dice «equipar Espada corta»**, pero la tienda
  lista «Espada corta (espada_corta)» y Marco compró con el id. → HECHO: los
  avisos que sugieren un comando usan el id («equipar espada_corta»): una
  palabra, la misma forma que muestra la tienda. El nombre sigue funcionando.
- [x] **Cada objeto debería mostrar su identificador** (Marco: «esto
  funciona ahora que hay solo una espada»). Aclarado con él: la meta es que
  se vea qué escribir, no ejemplares únicos. → HECHO: todo lugar que muestra
  un objeto lo muestra con su id («Espada corta (espada_corta, en uso)»,
  «Recibes: Poción (pocion).»); el inventario agrupa repetidos
  («Poción (pocion) x2»). Dos objetos iguales siguen siendo intercambiables.
- [x] **«Estás solo aquí» con un NPC delante.** Se refería a otros
  jugadores. → HECHO: «No hay otros jugadores aquí.» / «Otros jugadores
  aquí: …»; los NPCs y las criaturas tienen sus propias líneas.
- [x] **«GM =» en el canal; ¿y si el T-Deck se llamara como el personaje?**
  Todo cliente firma los mensajes de canal con el nombre que el nodo declaró
  (el T-Deck muestra «nombre =», el teléfono el nombre junto al mensaje).
  → ESCRITO (a Marco le gusta): se recomienda nombrar la radio como el
  personaje (guía del jugador); la suplantación en la charla se acepta como
  engaño social; el motor solo confía en el id del nodo. Idea abierta en
  DESIGN: un comando para verificar quién juega cada radio.
- [x] **Hablar con el bandido** (idea de Marco: convencerlo de traicionar
  al Cuervo, intimidarlo, engañarlo o sobornarlo). → HECHO (Marco: ahora,
  completo, con tiradas stat contra stat): parlamento `[parley.<criatura>]`
  con tiradas opuestas (`check`), salidas `creature = retreats|attacks` y
  flags de instancia (`set_adventure_flags`). El bandido del patio tiene las
  cuatro vías, más la marca del Cuervo; Mira lo enseña («¿Y si no quiero
  pelear?»). DESIGN §16.5b, guía de diseño §6, guía del jugador.
- [x] **Tras vencer al bandido, la descripción del lugar nuevo llegó por
  DM.** Marco: mejor en el mismo canal aventura1. → HECHO: el canal donde
  queda el grupo recibe la narración, dónde se juega y la descripción del
  lugar, una vez para todos; por DM solo «La historia avanza: sigue en el
  canal aventura1.» (para quien juega desde la vista de mensajes).
- [ ] **(técnico, observar) El T-Beam cambió de id de nodo.** Tras escribir
  su config LoRa (tx_power), el T-Beam volvió como `!0552d323` (antes
  `!1c5f59f8`), con el mismo nombre, canales y potencia. Firmware 2.7.15;
  causa no identificada. Consecuencia: los jugadores tienen al DM guardado
  con el id viejo; sus DMs ahí no llegan, y pueden ver dos «GM_demo». Si se
  repite, conviene documentar para el playtest abierto: «escríbele al
  GM_demo más reciente».
  → Se repitió: al subir la potencia a 30 volvió como `!1b417d9b`. Cambia
  en cada escritura de config LoRa (el 2026-09-24, con el mismo cambio, no
  cambiaba). Investigar antes del playtest abierto; mientras tanto, no
  tocar la config del DM una vez repartida a los jugadores.
  → CAUSA (confirmada en el T-Beam y en el código de fw 2.7.15): su base
  de nodos tiene entradas propias con la MAC en ceros; al arrancar,
  `pickNewNodeNum()` ve su propio número con otra MAC, lo cree ocupado y
  elige uno al azar, y se repite en cada reinicio. El disparador de la MAC
  en ceros: DISPARADOR ENCONTRADO Y ARREGLADO (2026-09-26). Era nuestro
  anuncio de identidad del DM (llegó el mismo día que el nombre GM_demo, de
  ahí la sospecha del nombre): la firmware se entrega a sí misma todo
  broadcast que manda el cliente y su módulo NodeInfo escribe ese User sobre
  su propia entrada; nuestro User no llevaba MAC. Probado en el T-Beam: un
  anuncio viejo deja la MAC en ceros, uno con MAC la restaura. Ahora el
  anuncio copia el User completo de la radio (MAC, rol) y no se manda si la
  radio no reporta MAC. Tras anunciar y reiniciar, el T-Beam mantuvo
  `!53370451`. Las 4 entradas viejas propias (ids de ayer) se borraron
  de su base de nodos.
- [ ] **(técnico) Prueba de alcance desde la calle, 2026-09-25: sin enlace.**
  El T-Beam (5 dBm y luego 30 dBm) no oye al nodo solar «L'isola bussola»
  (`!75a0f497`, última vez hace ~72 días) ni al T-Deck: ping y traceroute por
  el canal del juego, sin respuesta. Marco cree que bajaron el nodo que le
  daba visibilidad al solar; queda pendiente subir el solar al techo.
