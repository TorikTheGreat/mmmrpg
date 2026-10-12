# Guía del jugador

Estás por jugar un RPG de texto multijugador **por radio**. Sin internet, sin
servidores: tu radio Meshtastic habla con un nodo-máster (el DM) que lleva el
mundo. Todo pasa por mensajes de texto cortos.

## La idea en un minuto

- **Cada lugar del mundo es un canal de radio.** Estar en la plaza es tener
  el canal `plaza`; lo que se grita ahí, lo oyen todos los presentes.
- **Lo privado va por DM.** Tu ficha, tus diálogos con NPCs, tus claves
  secretas: mensajes directos cifrados entre tu nodo y el DM.
- **El mundo respira lento.** Esto no es un chat veloz: las respuestas pueden
  tardar varios segundos. Juega con calma; el juego está diseñado para eso.

## Ponerse en marcha

1. Consigue los canales: los nombres y claves públicas se publican (o te los
   pasa quien organiza). Cárgalos en tu app Meshtastic tal cual — el nombre y
   la clave, sin inventar nada. Pon también la región y el *slot* de
   frecuencia que te indiquen (en la configuración LoRa): una radio en otro
   slot no oye el juego.
2. Mándale un DM al nodo-DM: `crear <nombre>`. Te guía paso a paso: eliges un
   origen y tomas decisiones que forman tus stats y tu historia.
3. Al nacer apareces en un lugar del mundo. Escribe `mirar` para ubicarte.

## Los comandos

Por **DM al nodo-DM** (o en el canal del lugar, con `!` adelante, cuando es
una acción pública):

| Comando | Qué hace |
|---|---|
| `crear <nombre>` | crea tu personaje (una sola vez) |
| `mirar` | dónde estás (y en qué canal), quién está, qué criaturas, con quién hablar y a dónde puedes ir |
| `estado` | tu ficha: PV, ATQ, PREC, SIG, PCP, INI, oro, facción y dónde estás |
| `inventario` | lo que llevas |
| `ir <lugar>` | moverte; tu salida y llegada se anuncian en los canales |
| `colarse <lugar>` | moverte SIN anunciarte (solo por DM; ver Sigilo) |
| `comprar <objeto>` | comprar en la tienda del lugar donde estás |
| `vender <objeto>` | venderle a esa tienda algo que ella compre; te paga en oro |
| `!atacar <objetivo>` | atacar (en el canal del lugar) |
| `hablar <alguien>` | conversar con un NPC presente; respondes con números |
| `!hablar <alguien>` | en una aventura, en el canal: la conversación la escucha todo el grupo |
| `usar <objeto>` | usar algo que llevas (una poción cura); en combate gasta tu turno |
| `equipar <objeto>` | ponerte equipo: suma a tus stats mientras lo llevas (un arma, a tu ATQ); uno por tipo; en combate gasta tu turno |
| `misiones` | tus misiones activas; `misiones cumplidas` para las terminadas |
| `canales` | tus canales secretos, con nombre y clave para la radio |
| `abandonar [misión]` | dejar la aventura en la que estás, o una misión |
| `repetir` | el DM te reenvía su último mensaje, por si algo no llegó |
| `!!` | repite tu último comando (ideal para `!atacar` una y otra vez) |
| `ayuda` | la lista; `ayuda <comando>` para el detalle |

Los nombres se escriben como los ves: `hablar Tolo`, `comprar Pocion`,
`ir Plaza` — mayúsculas y tildes dan igual.

En toda conversación, la última opción es `9) Terminar`: siempre puedes
irte. Cuando una conversación termina, el DM lo marca con `[fin]`.

Cómo leer los mensajes del DM: lo que va entre `[ ]` es del sistema
(`[1/3]`, `[fin]`); lo que va entre `{ }` es una misión (`{Primeros pasos}
Ahora: …`); lo que va entre `« »` lo dice alguien.

## Objetos y tiendas

Cada tienda está en un lugar: `mirar` ahí te dice qué vende (con su precio
y, si lo que vende es limitado, cuántos quedan: `[x2]`, o `[x0]` si se
agotó) y qué compra. `comprar pocion` te cobra el
precio de esa tienda; `vender espada` te paga lo que ella ofrece, y solo si
compra eso. Si vendes lo único que tienes puesto, te lo quitas.

Lo repetido se cuenta: «Poción (pocion) x2». Lo que dice «en uso» lo
llevas puesto.

Hay tres clases de objetos: **equipo** (`equipar`: suma a tus stats
mientras lo llevas), **lo que se usa** (`usar`: una poción te cura; se gasta
al usarlo, salvo que diga lo contrario) y **lo que solo se lleva** (una
llave, un trofeo: alguien te lo va a pedir). Algunos objetos solo se pueden
usar en ciertas condiciones: si no es el momento, el DM te lo dice y no se
gasta.

En algunas conversaciones te piden algo a cambio (un trueque): si no llevas
todo lo que te piden, el DM te dice qué te falta y no pasa nada; vuelve
cuando lo tengas. Una criatura puede soltar objetos además de oro, y una
patrulla puede quitarte objetos además de oro.

Mientras hablas con alguien puedes mirar tu `estado`, `inventario`,
`misiones`, `ayuda` o `canales` sin cortar la conversación: el DM te
responde y te vuelve a mostrar las opciones.

Cuando el DM te manda varios mensajes seguidos que no entran en uno, llegan
numerados: `[1/3]`, `[2/3]`, `[3/3]`. Si te falta alguno, `repetir`. Las
opciones de una conversación siempre llegan enteras y al final.

## Hablar antes que pelear

A una criatura de una aventura también se le puede hablar: `hablar bandido`.
A veces se la soborna, se la intimida o se la engaña. Si una opción muestra
una estadística entre paréntesis, como «Intimidarlo (ATQ)», es una tirada:
tu estadística contra la de la criatura. Si sale bien, consigues lo que
buscabas; si sale mal, te lo cuenta y a veces te ataca primero. No se
puede charlar en plena pelea.

## Combate

Por turnos y público: los anuncios salen por el canal de la sala. Atacar a
una criatura abre la pelea; **estar en la sala es estar en la pelea**. El
orden lo decide una tirada de iniciativa (d20 + tu INI). En tu turno, actúa
— si te duermes, el turno expira (hay avisos).

**Curarte**: `usar pocion` en tu turno. Te cura, pero ese es tu turno:
¿curas o pegas?

**Armarte**: una espada comprada no hace nada en la mochila: `equipar espada`
y suma a tu ATQ en cada golpe. Todo lo que llevas puesto cuenta siempre:
al pegar, en la iniciativa, al colarte, al notar a otros y en las tiradas
de una conversación; tu `estado` muestra los totales y lo que llevas.
Mejor equiparte antes de la pelea: en combate, equiparte es tu turno.

**Huir**: `ir <lugar>` en plena pelea es un intento de fuga — solo en tu
turno, gasta el turno salga o no, y es una tirada de tu sigilo contra la
percepción más aguda de las criaturas. Ojo con lo que dejas atrás: abandonar
a un compañero caído es una derrota.

## Aventuras en grupo

Cada uno entra a la aventura a su ritmo (por su propio encargo o gancho);
todos caen en la misma. Las salas de la aventura se juegan en **frecuencias**
de aventura, `aventura1` y `aventura2` (las mismas para todas las
aventuras). El DM siempre te dice en cuál está cada sala («La guarida del
Cuervo (canal aventura1)»), y cuando la
historia avanza de capítulo lo anuncia, con dónde se juega ahora.

Si en una sala de aventura alguien escribe `!hablar <alguien>` en el canal,
la conversación es **pública**: la escucha todo el grupo. Habla el primero;
si se queda callado un buen rato, cualquiera puede tomar la palabra
respondiendo `!1`, `!2`… Cuando llega una **decisión importante**, cada uno
decide por su cuenta y carga con lo que eligió — nadie gana fama por
escribir más rápido. A veces elegir distinto te lleva a otra sala: el grupo
se separa, y quizás compitan por llegar primero.

Si no te gusta a dónde fue la historia, siempre puedes `abandonar`. Lo que
eso cueste depende de la campaña.

## Sigilo

`colarse <lugar>` entra sin anunciarte. Cada presente tira percepción contra
tu sigilo: los jugadores que te noten lo sabrán (DM privado); los NPCs que te
noten **se acuerdan** (y capaz te lo cobran en una conversación); una
criatura puede gritar — o saltarte encima. Te revelas al atacar, al moverte
abiertamente, o si te descubren. Estando oculto no apareces en `mirar` de
quien no te notó y los monstruos no pueden elegirte de blanco.

## Facciones, canales secretos, settlements

- Unirse a una facción pasa **dentro del juego** (un NPC, un juramento, una
  marca). Cambia cómo te tratan: encuentros, bandas que roban, puertas.
- Algunas puertas dan **canales secretos**: te llega por DM un nombre y una
  clave; los cargas en la radio y tienes una frecuencia que el resto no oye.
  Si la facción rota la clave y no eres de confianza, el canal se te apaga —
  el silencio también es un mensaje.
- Lo más grande que se puede ganar: **fundar un settlement**. Una cadena de
  misiones difíciles termina con un pueblo nuevo — sala nueva, canal propio,
  llaves para tu facción.

## Consejos de radio

- **Ponle a tu radio el nombre de tu personaje.** Lo que escribes en un
  canal sale firmado con el nombre de tu radio, en cualquier pantalla o
  app. Así tu charla queda en personaje. Lo que narra el DM sale firmado
  como «GM».
- Ese nombre lo elige cada uno y nadie lo verifica: otra radio podría
  llamarse igual que tu personaje y hablar «como tú» en un canal. Tus
  comandos y tu personaje no corren peligro, porque el DM te reconoce por
  la radio y no por el nombre. Pero desconfía de lo que «dice» alguien:
  en un mundo de facciones, el engaño también se juega.

- No transmitas por el canal 0 (LongFast): es el canal público del mesh, no
  es del juego, y el motor lo ignora.
- La potencia de tu radio es cosa tuya: el QR del juego no la cambia (salvo
  que quien organiza lo haya decidido). Si juegan todos cerca, por ejemplo
  en una misma casa, bajarla ahorra batería y aire compartido.
- Si una respuesta no llega, espera un poco antes de repetir: el aire es
  compartido y los mensajes tardan pero llegan.
- La muerte existe: si tu personaje cae, `crear <nombre>` empieza otro. La
  reputación no se hereda — a veces eso es un alivio.
