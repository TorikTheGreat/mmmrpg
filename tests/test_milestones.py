"""The braided progression (Marco's design): milestones as a flag convention.

A milestone IS a flag `milestone.<categoría>.<id>` — granting works through the
existing vocabulary, sets make it grind-proof (can't earn one twice), and
the only engine machinery is the counting verb `milestones.<categoría>.<n>` plus
the engine's own first-time event (`defeated.<criatura>`, credited to every
combatant). The world reads accumulated WEIGHT, and thresholds tier content
by stage: 3 reads "novice", 20 reads "veteran" — different audiences, same
category (Marco's framing: thresholds are stages, not rankings).
"""

from engine.dispatch import handle_message
from engine.loader import content_warnings, load_content
from helpers import CAMPAIGN, enter_adventure, new_world, with_char
from engine.message import Message


# --- the counting verb --------------------------------------------------

def test_hitos_counts_milestones_in_a_category():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.update({"milestone.combate.primer_goblin", "milestone.combate.la_espada",
                       "milestone.politica.un_favor"})
    assert w.condition_met(char, "milestones.combate.2")        # has exactly 2
    assert not w.condition_met(char, "milestones.combate.3")    # not 3
    assert w.condition_met(char, "milestones.politica.1")
    assert not w.condition_met(char, "milestones.sigilo.1")     # empty category


def test_thresholds_tier_the_same_category_by_stage():
    """Marco's point: 3-of-20 means novice — low and high thresholds gate
    DIFFERENT content for different stages, so a growing category devalues
    nothing."""
    w = new_world()
    novato = with_char(w, "J1", location="plaza")
    novato.flags.update({f"milestone.combate.h{i}" for i in range(3)})
    veterano = with_char(w, "J2", location="plaza")
    veterano.flags.update({f"milestone.combate.h{i}" for i in range(20)})
    assert w.condition_met(novato, "milestones.combate.3")       # novice content opens
    assert not w.condition_met(novato, "milestones.combate.15")  # veteran content doesn't
    assert w.condition_met(veterano, "milestones.combate.15")


def test_a_malformed_hitos_condition_reads_false_not_crash():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    for bad in ("milestones.combate", "milestones.3", "milestones.combate.tres", "milestones."):
        assert not w.condition_met(char, bad), bad


def test_a_specific_milestone_is_just_a_flag_read():
    """`flag.milestone.combate.la_espada` needs no new machinery — the convention
    rides the existing verb."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("milestone.combate.la_espada")
    assert w.condition_met(char, "flag.milestone.combate.la_espada")


# --- the engine's first-time event --------------------------------------

def test_every_combatant_earns_the_first_defeat():
    """Marco's credit rule: participation, not the killing blow."""
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=100)
    enter_adventure(w, "J1")
    with_char(w, "J2", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J2")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    assert "defeated.goblin" in w.characters["J1"].flags     # the striker
    assert "defeated.goblin" in w.characters["J2"].flags     # the bystander drafted in


def test_earning_a_first_twice_changes_nothing():
    """Sets are grind-proof by construction."""
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=100, attack=100)
    char.flags.add("defeated.goblin")
    enter_adventure(w, "J1")               # (adds the hook flag; capture after)
    before = set(char.flags)
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    assert set(char.flags) == before


# --- conditional stances: standing becomes treatment --------------------

def test_a_creature_avoids_the_politically_heavy():
    """The reverse braid: a bandit won't touch someone with weight. The rule
    beats the faction table (specific over general). Strong assertion: with
    the nobody always standing, "avoid" means the heavy one is NEVER struck
    — a rule that merely de-prioritized J1 would fail this."""
    w = new_world()
    from engine.model import StanceRule
    w.bestiary["goblin"].hit_chance = 100          # every swing lands
    with_char(w, "J1", name="Peso", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    peso = w.characters["J1"]
    peso.flags.update({f"milestone.politica.h{i}" for i in range(3)})
    with_char(w, "J2", name="Nadie", location="plaza", hit_chance=0)
    enter_adventure(w, "J2")
    nadie = w.characters["J2"]
    peso.hp = peso.max_hp = nadie.hp = nadie.max_hp = 100   # nobody falls
    inst = w.running["cripta_del_goblin"]
    encounter = inst.adventure.chapters["descenso"].encounters[0]
    encounter.stances.append(StanceRule(when=["milestones.politica.3"], targeting="avoid"))
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    for _ in range(6):                     # several goblin turns
        handle_message(w, Message("J2", "channel", "cripta", None, "!atacar goblin"))
        if "cripta" not in w.combats:
            break
    assert peso.hp == peso.max_hp          # untouched: the weight protected them
    assert nadie.hp < nadie.max_hp         # every blow fell on the nobody


def test_a_raid_rule_spares_by_condition():
    from engine import raids
    from engine.model import RaidRule
    w = new_world()
    intocable = with_char(w, "J1", name="Peso", location="plaza", gold=50)
    intocable.flags.update({f"milestone.politica.h{i}" for i in range(5)})
    with_char(w, "J2", name="Nadie", location="plaza", gold=50)
    raid = w.campaign.raids[0]
    raid.chance = 100
    raid.stances.append(RaidRule(when=["milestones.politica.5"], chance_mod=-100))
    raids.rearm(w, now=0.0)
    raids.tick(w, now=w.raid_next[raid.id] + 1)
    assert intocable.gold == 50                       # weight spared them
    assert w.characters["J2"].gold < 50               # the nobody paid


def test_the_downed_still_earn_the_first_defeat():
    """Marco's recorded rule is ALL combatants — falling in the fight is
    participating (review fix: an alive filter was denying the downed)."""
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=5)  # 2 hits to kill
    enter_adventure(w, "J1")
    with_char(w, "J2", name="Caído", location="plaza", hit_chance=0)
    enter_adventure(w, "J2")
    from engine import combat as combat_mod
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    w.characters["J2"].hp = 0                      # falls mid-fight, stays in the order
    for _ in range(4):                             # expire whoever's turn + J1 strikes
        combat_mod.tick(w, now=10_000.0 * (_ + 1))
        handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"),
                       10_000.0 * (_ + 1))
        if "cripta" not in w.combats:
            break
    assert "cripta" not in w.combats               # the goblin fell
    assert "defeated.goblin" in w.characters["J2"].flags


def test_a_pasted_superscript_reads_false_not_crash():
    """'²'.isdigit() is True but int('²') raises — the guard is isdecimal."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("milestone.combate.x")
    assert not w.condition_met(char, "milestones.combate.²")


def test_nested_categories_count_by_prefix():
    """A flag milestone.a.b.c counts for BOTH milestones.a.N and milestones.a.b.N — the
    runtime is prefix-based, and hygiene mirrors it (see below)."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("milestone.combate.bestias.lobo")
    assert w.condition_met(char, "milestones.combate.1")
    assert w.condition_met(char, "milestones.combate.bestias.1")


# --- loader hygiene -----------------------------------------------------

def test_reading_an_empty_milestone_category_is_warned():
    c = load_content(CAMPAIGN)
    c.npcs["pregonera"].dialogue.steps["saludo"].options[0].conditions = \
        ["milestones.alquimia.2"]                          # nothing grants alquimia
    warnings = content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                                c.quests, c.factions)
    assert any("alquimia" in w for w in warnings)


def test_reading_an_engine_raised_flag_is_not_a_typo():
    """`flag.defeated.goblin` has no content setter — the ENGINE raises it;
    hygiene must not cry wolf on the event namespaces."""
    c = load_content(CAMPAIGN)
    c.npcs["pregonera"].dialogue.steps["saludo"].options[0].conditions = \
        ["flag.defeated.goblin"]
    warnings = content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                                c.quests, c.factions)
    assert not any("vencio" in w for w in warnings)


def test_a_typoed_creature_behind_the_namespace_is_still_caught():
    """The exemption validates the id: `defeated.gobblin` names no placed
    creature, so the read can never fire — warn (review fix: the blanket
    exemption was swallowing exactly this typo)."""
    c = load_content(CAMPAIGN)
    c.npcs["pregonera"].dialogue.steps["saludo"].options[0].conditions = \
        ["flag.defeated.gobblin"]
    warnings = content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                                c.quests, c.factions)
    assert any("gobblin" in w for w in warnings)


def test_a_zero_threshold_is_warned_as_vacuous():
    c = load_content(CAMPAIGN)
    c.npcs["pregonera"].dialogue.steps["saludo"].options[0].conditions = \
        ["milestones.combate.0"]
    warnings = content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                                c.quests, c.factions)
    assert any("vacuously" in w or "0" in w for w in warnings)


def test_clearing_an_engine_raised_flag_is_not_a_typo():
    """clear_flags = ["seen_by.x"] is §16.4's documented "lay low" move —
    the engine sets it, the content erases it; hygiene must stay quiet."""
    c = load_content(CAMPAIGN)
    c.npcs["pregonera"].dialogue.steps["saludo"].options[0].clear_flags = \
        ["seen_by.tabernero"]
    warnings = content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                                c.quests, c.factions)
    assert not any("visto_por" in w for w in warnings)


def test_an_edge_gated_on_hitos_is_warned():
    """Chapter edges only understand instance flag.* and world.* — a `hitos`
    gate there silently never fires; hygiene must say so."""
    from engine.model import Edge
    c = load_content(CAMPAIGN)
    crypt = c.adventures["cripta_del_goblin"]
    crypt.chapters["descenso"].paths.append(
        Edge(to="victoria", conditions=["milestones.combate.3"]))
    warnings = content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                                c.quests, c.factions)
    assert any("milestones.combate.3" in w for w in warnings)
