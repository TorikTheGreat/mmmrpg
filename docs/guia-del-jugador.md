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
  tardar varios segundos. Jugá con calma; el juego está diseñado para eso.

## Ponerse en marcha

1. Conseguí los canales: los nombres y claves públicas se publican (o te los
   pasa quien organiza). Cargalos en tu app Meshtastic tal cual — el nombre y
   la clave, sin inventar nada.
2. Mandale un DM al nodo-DM: `crear <nombre>`. Te guía paso a paso: elegís un
   origen y tomás decisiones que forman tus stats y tu historia.
3. Al nacer aparecés en un lugar del mundo. Escribí `mirar` para ubicarte.

## Los comandos

Por **DM al nodo-DM** (o en el canal del lugar, con `!` adelante, cuando es
una acción pública):

| Comando | Qué hace |
|---|---|
| `crear <nombre>` | crea tu personaje (una sola vez) |
| `mirar` | dónde estás, quién está, con quién se puede hablar |
| `estado` | tu ficha: PV, ATQ, PREC, SIG, PCP, INI, oro, facción |
| `inventario` | lo que llevás |
| `ir <lugar>` | moverte; tu salida y llegada se anuncian en los canales |
| `colarse <lugar>` | moverte SIN anunciarte (solo por DM; ver Sigilo) |
| `comprar <objeto>` | comprar donde haya tienda |
| `!atacar <objetivo>` | atacar (en el canal del lugar) |
| `hablar <alguien>` | conversar con un NPC presente; respondés con números |
| `misiones` | tus misiones y en qué vas |
| `canales` | tus canales secretos, con nombre y clave para la radio |
| `ayuda` | la lista; `ayuda <comando>` para el detalle |

## Combate

Por turnos y público: los anuncios salen por el canal de la sala. Atacar a
una criatura abre la pelea; **estar en la sala es estar en la pelea**. El
orden lo decide una tirada de iniciativa (d20 + tu INI). En tu turno, actuá
— si te dormís, el turno expira (hay avisos).

**Huir**: `ir <lugar>` en plena pelea es un intento de fuga — solo en tu
turno, gasta el turno salga o no, y es una tirada de tu sigilo contra la
percepción más aguda de las criaturas. Ojo con lo que dejás atrás: abandonar
a un compañero caído es una derrota.

## Sigilo

`colarse <lugar>` entra sin anunciarte. Cada presente tira percepción contra
tu sigilo: los jugadores que te noten lo sabrán (DM privado); los NPCs que te
noten **se acuerdan** (y capaz te lo cobran en una conversación); una
criatura puede gritar — o saltarte encima. Te revelás al atacar, al moverte
abiertamente, o si te descubren. Estando oculto no aparecés en `mirar` de
quien no te notó y los monstruos no pueden elegirte de blanco.

## Facciones, canales secretos, settlements

- Unirse a una facción pasa **dentro del juego** (un NPC, un juramento, una
  marca). Cambia cómo te tratan: encuentros, bandas que roban, puertas.
- Algunas puertas dan **canales secretos**: te llega por DM un nombre y una
  clave; los cargás en la radio y tenés una frecuencia que el resto no oye.
  Si la facción rota la clave y no sos de confianza, el canal se te apaga —
  el silencio también es un mensaje.
- Lo más grande que se puede ganar: **fundar un settlement**. Una cadena de
  misiones difíciles termina con un pueblo nuevo — sala nueva, canal propio,
  llaves para tu facción.

## Consejos de radio

- No transmitas por el canal 0 (LongFast): es el canal público del mesh, no
  es del juego, y el motor lo ignora.
- Si una respuesta no llega, esperá un poco antes de repetir: el aire es
  compartido y los mensajes tardan pero llegan.
- La muerte existe: si tu personaje cae, `crear <nombre>` empieza otro. La
  reputación no se hereda — a veces eso es un alivio.
