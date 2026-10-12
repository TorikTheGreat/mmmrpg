# Campaña alpha (postapocalíptica)

La campaña del alpha, en construcción. La demo (`content/demo/`) es el
ejemplo de referencia: cada mecánica del motor aparece allí funcionando.

## Qué va dónde

| Carpeta / archivo | Qué contiene |
|---|---|
| `campaign.toml` | el mundo persistente: salas, arranque del personaje, tipos de equipo, tiendas, patrullas, asentamientos, canales secretos, idioma |
| `items/` | el registro de objetos: lo que se lleva, se usa (`use`) o se equipa (`slot`); todo lo que da, vende, suelta o roba algo nombra estos ids |
| `origins/` | un archivo por origen: cómo nace un personaje |
| `npcs/` | un archivo por personaje no jugador y su diálogo |
| `adventures/` | un archivo por aventura: salas, capítulos, encuentros, prólogo, parlamentos |
| `bestiary/` | qué ES cada criatura (las aventuras las colocan) |
| `quests/` | misiones: objetivos y recompensa |
| `factions/` | facciones: identidad (lo que cuesta o da pertenecer lo decides en el resto) |
| `manual/` | la historia en LaTeX: el mundo, las facciones, la cronología, las notas de diseño |

La referencia completa de cada archivo está en
[`docs/campaign-design-guide.md`](../../docs/campaign-design-guide.md).

## Probarla

    python -m mmmrpg.engine content/alpha/campaign.toml      # valida y resume
    python tools/content_explorer.py content/alpha/campaign.toml   # recorre cada opción
    python -m mmmrpg.host.play content/alpha/campaign.toml   # jugarla en la terminal

`campaign.toml` es hoy una plantilla comentada: la campaña carga cuando sus
campos obligatorios (`[campaign]`, `[world]`, `[character_start]`) y al menos
un origen están escritos.
