"""The flag names the engine reserves: the ones it raises or reads itself.

Content reads these in conditions (`flag.defeated.goblin`) and, for
`trapped.*` and `milestone.*`, raises them itself. They are infrastructure,
so they are English whatever language a campaign is written in (Marco,
2026-09-27); the flags a designer invents are the designer's. The engine
modules that raise them, the condition evaluator, the loader's hygiene and
the save migration all read the names from here.
"""

DEFEATED = "defeated."        # defeated.<creature>: every combatant, when it dies
SEEN_BY = "seen_by."          # seen_by.<npc or creature>: it noticed you sneaking
ABANDONED = "abandoned."      # abandoned.<adventure or quest>: you walked out
TRAPPED = "trapped."          # trapped.<anything>: content's shackle — no movement
MILESTONE = "milestone."      # milestone.<category>.<id>: content grants these
# Lost more gold than they had where it couldn't be refused; how the debt
# is paid is the campaign's.
DEBTOR = "debtor"

MILESTONES = "milestones"     # the counting condition: milestones.<category>.<n>

# Raised by the engine, never by content: hygiene checks the ids after them.
ENGINE_RAISED = (SEEN_BY, DEFEATED, ABANDONED)

# The Spanish names these had before 2026-09-27, for migrating old saves.
LEGACY_PREFIXES = {"vencio.": DEFEATED, "visto_por.": SEEN_BY, "abandono.": ABANDONED,
                   "atrapado.": TRAPPED, "hito.": MILESTONE}
