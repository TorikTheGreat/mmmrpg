# Campaña alpha (postapocalíptica)

La campaña del alpha, en construcción. La demo (`content/demo/`) es el
ejemplo de referencia: cada mecánica del motor aparece allí funcionando.

## Qué va dónde

| Carpeta / archivo | Qué contiene |
|---|---|
| `campaign.toml` | el mundo persistente: salas, arranque del personaje, tienda, patrullas, asentamientos, canales secretos, idioma |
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
    python tools/content_explorer.py                        # (hoy recorre la demo)
    python -m mmmrpg.host.play content/alpha/campaign.toml   # jugarla en la terminal

`campaign.toml` es hoy una plantilla comentada: la campaña carga cuando sus
campos obligatorios (`[campaign]`, `[world]`, `[character_start]`) y al menos
un origen están escritos.
