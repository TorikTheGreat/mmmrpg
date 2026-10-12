# Backlog: lo que necesita a Marco

Todo lo que quedó esperando una decisión tuya, en un solo lugar (armado la
noche del 2026-09-27). Cada punto trae la recomendación de Claude cuando la
hay. Al decidir algo, se registra en DESIGN.md y se borra de aquí.

---

## 1. Decisiones de diseño del juego

### Mecánicas
- ~~**Objetos como mecánica general**~~ — **implementado (2026-09-30)**
  según el diseño de DESIGN.md («Objetos como mecánica general — DISEÑO»);
  el estado actual está en DESIGN §16.9. Quedan por revisar los puntos de
  abajo.
- **Objetos generales: tres puntos decididos por omisión** (Claude tomó sus
  recomendaciones porque «todo suena bien» no los cerró): las tiendas pueden
  comprar (`[[shops.buys]]` + comando `vender`); `use` admite `conditions`;
  el botín de objetos es para quien da el golpe final. Y uno nuevo: el efecto
  `hp` fuera del combate no baja de 1 (un diálogo no mata). Revisar.
- **Objetos generales: detalles que la implementación decidió sola**
  (Claude, 2026-09-30; revisar): perder el último ejemplar de algo puesto
  lo quita (vender, trocar, que te lo roben: misma regla; no hay
  `desequipar`); vender a una tienda que también vende ese objeto con stock
  lo devuelve al estante; una tienda por sala (dos en la misma sala, error);
  la tienda puede estar en un settlement además del mundo o una aventura; un
  objeto no puede ser equipo y usable a la vez (como antes); `bonus` admite
  negativos (armadura pesada: SIG −5); `usar` se niega sin gastar si solo
  cura y estás al máximo; los orígenes no aceptan `hp` (se nace con PV
  llenos) ni `take_items`; el `hp` negativo de un objeto usado en pelea sí
  puede matar; la demo agrega que Borin recompra la espada a 5; la lista de
  `ayuda` perdió su encabezado «Comandos:» para que `vender` quepa en un
  paquete.
- **Objetos: decisiones abiertas tras la revisión adversaria (2026-09-30).**
  Cada una con la recomendación de Claude:
  - *Comerciar en combate*: hoy `comprar` y `vender` no miran la pelea (ni
    el turno): si la tienda está en una sala de aventura, se compra gratis
    en mitad del combate. Recomendado: prohibirlo mientras peleas.
  - *`desequipar`*: no hay forma de quitarse equipo; con un `bonus`
    negativo queda puesto para siempre (salvo cambiarlo por otro o
    perderlo). Recomendado: agregar el comando.
  - *Mostrar la `description`* de un objeto: hoy nada la muestra.
    Recomendado: `mirar <objeto>`.
  - *Tiendas sin `conditions`* (una tienda solo para una facción, o que
    abre tras un flag), con oro infinito para comprar y sin reposición del
    stock. Recomendado: `conditions` en la tienda primero; oro y reposición
    cuando una campaña los pida.
  - *Una tienda por sala*: ¿se queda la regla? Recomendado: sí, mientras
    `comprar`/`vender` no nombren la tienda.
  - *Equipo XOR usable*: ¿un objeto que se equipa y además se usa (una
    antorcha)? Recomendado: mantenerlo así hasta que una campaña lo pida.
  - *Un bucle de dinero no avisado*: el árbol del trueque (agua a 2 en una
    tienda → coco por trueque → coco se vende a 3) imprime oro; el aviso de
    hoy solo detecta comprar y revender el mismo objeto. Recomendado:
    extender el aviso a cadenas tienda→trueque→tienda.
  - *`has.<objeto desconocido>`*: hoy es un aviso; ahora que hay registro,
    ¿error? Recomendado: error (un id mal escrito nunca es intencional).
  - *Los robos nombran a víctimas ocultas* (previo a esta revisión): la
    línea pública de la patrulla delata a quien está escondido.
    Recomendado: no anunciar en público a un personaje oculto.
  - *Borrar o renombrar una tienda o un tipo de equipo* deja la partida
    guardada sin cargar hasta editarla a mano. Recomendado: descartar con
    nota, como ya se hace con el stock de lo que una tienda dejó de vender.
- **Fundar antes de tiempo.** Hoy `found_when` se evalúa al fundar: si la
  cadena no está completa, el jugador oye «Todavía no es tiempo…», pero el
  costo de la opción (oro, flags) ya se cobró. Recomendación: que una opción
  con `found_settlement` se OCULTE mientras la cadena no esté completa
  (como una condición más), así el aviso nunca hace falta.
- **Recompensas de misiones grupales**: cobran todos los que tienen la
  misión, aporten o no. Visto por radio: en el pan, Cai no puso nada y
  terminó con más oro (21) que Ana y Bruno (16). Idea: crédito por aporte
  personal.
- **Poción de la puerta** (orden de efectos): una opción que da algo y
  además entra a una aventura aplica sus flags antes de comprobar la puerta;
  si la entrada se niega, la recompensa de «una sola vez» se quema. Afecta a
  la cripta y al molino. Arreglarlo cambia el motor y una prueba.
- **Leer flags de la aventura desde diálogos**: un NPC dentro de una aventura
  no puede reaccionar al progreso de la instancia (Ruperta/Nando, Jacinta,
  lo que ve el espía Pascual). Idea: verbo `aventura.<flag>`.
- **Condiciones «o»** y **«misión en curso»**: hoy se simulan con flags
  puente (`tregua_resuelta`, `sabe_del_pan`). ¿Extender el lenguaje?
- **Plazos**: no hay temporizadores (una tregua de «una semana»).
- **Acción simultánea**: la coordinación en dos salas son dos flags; un
  jugador solo siempre la resuelve.
- **`check` en diálogos de NPC**, no solo en parlamentos.
- **Tope de 8 opciones**: cuenta también opciones que nunca se ven juntas
  (condiciones excluyentes). Idea: descontar pares `x`/`not.x` al medir.
- **Evennia** (pregunta de Marco, 2026-09-27): ¿usar ese motor MUD en vez
  del propio? Respuesta de Claude: no para este proyecto — Evennia supone
  conexiones en tiempo real (telnet/web) y textos largos; aquí el medio (180
  bytes, segundos, 7 canales = salas, canal vs DM) ES la mecánica y habría que
  construirlo igual; su contenido se escribe en Python y la tesis es TOML sin
  código; pesa (Django + Twisted + base de datos) frente a un nodo solar con
  solo la biblioteca estándar; y no apunta a campañas reproducibles por
  semilla. Tomar ideas (documentación, EvMenu), no el código. ¿Registrarlo en
  DESIGN.md como alternativa evaluada y descartada?
- **Reglas de la casa** (7 estadísticas, daño plano, base 50): se quedan hasta
  que una campaña pida otra cosa (decidido).

### Contenido del demo
- **El robo de Borin** lo reclaman dos aventuras (Roque: la cripta; Borin:
  los Cuervos).
- **El Faro**: el camino de un solo jugador (30 oro) sigue abierto junto al
  grupal; si la fundación debe exigir varios milicianos, hay que cambiar
  tres pruebas. Tampoco se pudieron ocultar «Tomar la empresa» / «Aportar
  materiales» tras fundar (una prueba recorre la cadena dos veces).
- **Dos anuncios de capítulo del molino no entran en un paquete**: al medir
  la línea real «Ahora se juega en: …», `la_muela` da 189 bytes y `el_sotano`
  198 (el límite es 180); la estimación del loader decía 166 y 163, así que no
  avisaba. Por radio llegarían partidos en dos. Acortar esos `announce`, y
  decidir si el loader debe medir la línea real (sumaría esos dos avisos).
- **Venganza del traicionado** (idea): `rotate_channel el_nido` para dejar
  fuera a un Cuervo traidor.
- **«Capaz te lo cobran»** en la guía del jugador: «capaz» es rioplatense;
  «quizás» sería más neutro.
- **README**: todavía dice «Alpha, phase 1» en el estado del proyecto.

---

## 2. Decisiones técnicas propuestas (de la revisión /simplify)

Implementación, pero cambios grandes o con algo de comportamiento; mejor
que los veas antes:

- **Un sistema de logs único** (`logging` de Python, un logger por paquete;
  cada front-end instala su salida). Hoy los avisos salen por cinco caminos y
  la cabina del GM todavía se pierde algunos (intentos de reaprovisionar,
  «sala sin canal»). Recomendado.
- **El idioma como parte del mundo**, no como estado global que fija el
  loader al leer una campaña. Hoy funciona porque hay un solo idioma y una
  campaña por proceso. Recomendado antes de la segunda traducción.
- **Terminar de unificar los otorgamientos**: `grants.py` aplica flags,
  objetos y efectos, pero las consecuencias que siguen (llaves, fundaciones,
  deudas, misiones) se repiten en 3–4 lugares. Recomendado.
- **`mmmrpg.host.play` sobre la sesión real** (`HostSession`): hoy el simulador de
  terminal tiene su propio bucle y muestra los mensajes sin empaquetar
  (distinto de lo que va por el aire). Cambia lo que imprime el simulador.
- **Reloj virtual en `--sim`**: el modo simulado acelera las esperas del
  arnés pero no el reloj del juego (turnos, patrullas, escenas).
- **Reabrir la radio tras reaprovisionar** con la misma reconexión del host
  (quita ~20 líneas); cambia el ritmo de reintentos (5 s duplicando, en vez
  de 5 intentos cada 3 s).
- **Validar listas de tablas** (`[[monsters]]`, `[[paths]]`…) con el mismo
  lector estricto: hoy un valor mal escrito puede leerse sin error.
- **Aviso de `quest.<id>` desconocido** en la higiene del loader (no
  decidido: los verbos desconocidos son silencio a propósito, pero una
  misión mal escrita es casi siempre un error).

---

- **Publicar en PyPI** (idea de Marco, 2026-09-27: «como Evennia»). Falta:
  (1) ~~un espacio de nombres propio (`mmmrpg.engine`, `mmmrpg.host`…;
  `engine`/`host`/`transport`/`ui` chocaban con otros paquetes)~~ **HECHO
  (2026-09-28):** todo vive bajo `mmmrpg/`; los comandos pasan a
  `python -m mmmrpg.engine`, `python -m mmmrpg.host`, etc. (DESIGN §8);
  (2) comandos instalables
  (`mmmrpg-host`, `mmmrpg-play`, `mmmrpg-check`, `mmmrpg-radio`,
  `mmmrpg-explore`); (3) un andamiaje `mmmrpg new <campaña>`; (4) versionar
  el formato del TOML con aviso y migración, como `SAVE_FORMAT`; (5) versión,
  changelog, CI, nombre libre en PyPI. Recomendación: (1) pronto, (2)–(5)
  después de la campaña alpha, con el formato estable.

## 3. Radios y red

- **Nodo portero en el slot público (nota de Marco, 2026-09-28):** un nodo
  en el mesh público al que la gente le escribe y que responde con el enlace
  de configuración (copiar/pegar o tocar) — la «puerta misteriosa» original.
  A resolver: el enlace de la demo mide 265 caracteres y un mensaje lleva unos
  230 (partido en dos no se puede copiar ni tocar entero; acortarlo implica
  decisiones: menos canales en el enlace, claves más cortas); una radio en un
  solo slot, así que el portero sería otra radio del host en el slot 20 (se
  cruza con el GM de varias radios); y la regla «el juego no transmite en el
  mesh público» tendría una excepción (un DM pedido por la persona).
- **Varias aventuras a la vez con un GM de varias radios (nota de Marco,
  2026-09-28):** para que con muchos jugadores no haya que rotar aventuras
  sin parar; aventuras chicas de pocos canales o una épica con muchos. A
  tener presente: más radios en el mismo slot dan más CANALES, no más AIRE (el
  techo medido, ~16 jugadores, es de aire); separar el aire exige otros slots,
  y entonces el jugador cambia de slot para entrar. Las radios de los
  jugadores siguen teniendo 7 canales: dos aventuras simultáneas necesitan
  frecuencias distintas y el jugador tendría que cargar las de la suya al
  entrar (las «frecuencias propias» existen; faltaría entregarlas, p.ej. el
  enlace por DM); una aventura épica de muchas salas le quita canales de mundo
  o asentamiento. Recomendación: diseño propio, después de medir cuántos
  jugadores reales hay.
  **Matiz de Marco:** una épica no necesita más canales por jugador — puede
  ser una narrativa común resuelta en varios FRENTES de 2 canales, cada grupo
  en el suyo, con acciones que se afectan entre sí. Buena parte ya se escribe
  hoy (los `world.*` son compartidos entre aventuras; el patrón de subgrupos
  con objetivos distintos existe dentro de una aventura). Lo que falta es lo
  mismo que arriba: que varios frentes corran a la vez (hoy `max_running = 1`
  y todas comparten las dos frecuencias), cada uno con sus propias
  frecuencias; el aire sigue siendo uno solo para todos los frentes.
- **Probar las interfaces de terminal con radios reales (nota de Marco):** la
  cabina del GM y el cliente de jugador solo se probaron simulados. Encaja en
  el playtest multijugador: la cabina en la laptop como GM, el T-Deck y el
  teléfono como jugadores, quizás el cliente de jugador con otra radio.

- **IMPORTANTE (encontrado por radio, 2026-09-27): una radio con reset DE
  FÁBRICA (o reflasheada) queda muda ante el GM** — un reinicio normal o
  borrar la lista de nodos NO lo provoca (las claves se conservan), y los
  canales siguen funcionando (usan la clave del canal); lo que se rompe son
  los DMs, que es todo lo personal del juego. El reset de fábrica de la
  configuración le genera un par de claves nuevo; el GM guarda la clave vieja de ese nodo y la firmware se niega
  a reemplazarla (protección contra suplantación), así que los DMs del jugador
  llegan pero el GM no los puede descifrar — sin ningún aviso, ni al jugador
  ni al GM. Nos pasó con el Heltec `!09d64884` tras la prueba del QR (reset +
  QR es justo el flujo de onboarding). Esta noche lo destrabé borrando esa
  entrada vieja de la lista de nodos del GM (no es configuración, no reinicia;
  el GM reaprende la clave). Opciones para el juego real: que el host detecte
  al jugador mudo (p.ej. oye su NodeInfo con otra clave) y lo avise/olvide
  solo; o documentar el paso para el GM; o pedir al jugador que no resetee
  (poco realista). Decisión tuya: ¿olvidar sola una clave cambiada es seguro,
  o abre la puerta a suplantar a un jugador?

- **IMPORTANTE (encontrado por radio, 2026-10-02): a potencia máxima y a un
  metro, los mensajes LARGOS del GM no llegan.** En la prueba con la T-Deck y
  el T-Echo, las respuestas de más de ~110 bytes (las de la creación, por
  ejemplo) fallaban y las cortas llegaban en 2 s. Prueba controlada T-Beam →
  T-Deck, 10 cortos y 10 largos alternados: con el T-Beam en `tx_power` 30
  (el máximo) cortos 10/10 y largos **0/10**; con 5 dBm, **10/10 y 10/10**.
  Es saturación del receptor: el paquete largo tiene más símbolos y basta uno
  dañado para perderlo. Un Heltec a 30 sí llegaba con mensajes largos a la
  T-Deck, así que depende de la radio; el GM pesa más porque es quien manda
  los textos largos. Dejé en 5 dBm todas las radios conectadas (T-Beam,
  T-Deck, los dos Heltec y el T-Echo `!f59a4085`; el T-Echo `!dd10b8e6` no
  estaba conectado y no lo revisé). Para el juego
  falta decidir (tuyo):
  - **Avisar al organizador**: hoy `radio.toml` solo menciona la potencia
    baja como algo opcional. ¿Una línea en la guía, o que el host avise al
    arrancar con su radio a potencia alta?
  - **Que el GM detecte el patrón** «fallan los largos, pasan los cortos» con
    un mismo jugador y lo avise (en la cabina o en la telemetría). Datos para
    eso ya hay: la telemetría registra cada ACK con su tamaño.
  - Mitigación posible del lado del motor, sin decidir: bajar el tamaño de
    paquete (hoy 180 bytes) cuesta más paquetes por respuesta y más aire.
  - Nota: las radios de los jugadores cerca del GM no molestan tanto, porque
    lo que mandan es corto; aun así, un amigo pegado al GM con su radio a
    tope puede perder los mensajes largos del GM si su receptor se satura.
    Solución inmediata en la sala: separarse un par de metros.
  - Telemetría: ahora hay columna `relay` (quién retransmitió un paquete); el
    CSV viejo se conserva sin pisar los `.old` anteriores.
- **Clave vieja entre jugadores**: la T-Deck tiene una clave vieja del
  Heltec `!09d64884` (sus DMs le llegan con `NO_CHANNEL`). No afecta al juego
  (los jugadores solo escriben al GM); el GM tiene las claves correctas.

- **Slot de frecuencia del juego real**: 20 (el público: el GM aparece en la
  lista de nodos de todos, la «puerta misteriosa» sin configurar nada) o 40
  (red aparte, sin molestar al mesh). Hoy `radio.toml` dice 40.
- **T-Deck y T-Echo `!f59a4085`**: HECHO (2026-10-02), los dos en el slot 40.
- **Nodo solar**: sigue en el slot por defecto; si queda ahí, no repite el
  juego.
- **Probar el QR**: si la app ofrece «agregar» o solo «reemplazar», y si al
  importar pisa la potencia propia del jugador (debería quedar la suya).
- **Probar de punta a punta**: un teléfono nuevo, que nunca habló con el GM,
  escanea el QR y entra al juego solo con eso.
- **`LEGACY_NAMES`** en `setup_channels.py`: se retira cuando las 7 radios
  estén reaprovisionadas (por QR o script).
- **Duplicado de comando = segunda respuesta**: el reintento de NUESTRO
  cliente de jugador manda un paquete nuevo y el DM lo aplica a la pregunta
  siguiente (visto por radio). Opciones: que el cliente de jugador no
  reintente, o que el DM descarte un texto idéntico del mismo nodo en pocos
  segundos (riesgo: dos «1» legítimos).
- **Techo de jugadores**: esta noche dio 16 (en julio, 12); no está aislado
  por qué subió (slot 40, distancia entre radios, host reescrito). Repetir la
  medición antes de tomar el 16 como número (DESIGN, Hito 16).
- **Firmware 2.8** para el T-Beam (el id ya no cambia al reiniciar desde el
  arreglo del anuncio; actualizar sigue siendo opcional).

---

## 4. Git

Los commits de la limpieza /simplify y de las pruebas de esta noche
quedan sin hacer; los comandos están al final del informe de la mañana.
Antes del PR a `main`: borrar `design_docs/playtest_notas.md`,
`design_docs/revision_legibilidad.md` y este backlog una vez vaciado.
