"""Covenant runtime mechanics (Resolve / Weaving / Flow). No pygame.

INTERFACE (used by expedition.py, ui and tests — keep stable):
  make_runtime(build) -> Runtime
  Runtime.attach(world)      register hooks on a new room's World (called by World.__init__)
  Runtime.reset_transient()  clear local combat resources (room boundaries)
  Runtime.hud() -> dict      {"resource": str, "value": int|float, "max": int|float,
                              "window": float (s left of a special window, 0 if none),
                              "label": str (short state text), "rank": int}

Local resources (Resolve charges, glyph anchors, Flow window) reward execution
inside a fight but NEVER change `build.rank`; ranks change only via
`Build.grant_milestone` (expedition milestones). This module only READS rank.

Every effect spawned here carries the tag "covenant" (plus a specific tag) and
uses its own activation (slot None: no rejection penalty). Covenant reactions
ignore covenant-tagged effects, so nothing here can trigger itself recursively.
"""
from __future__ import annotations

import math

from . import config as C
from .rules import Build, Covenant, Element, Form

COV = "covenant"

# ---- tunables (experimental) ---------------------------------------------
RESOLVE_MAX = 3
RESOLVE_PER_WARD = 2          # a single ward activation can store at most this much
COUNTER_WINDOW = 0.6
FORTIFIED_PULSE_CD = 0.35

ANCHOR_MAX = 2
ANCHOR_LIFE = 5.0
ANCHOR_R = 10.0               # touch radius of an anchor
LEY_LIFE = 2.5
LEY_INTERVAL = 0.5
ECHO_RATIO = 0.6              # echoes deal at most 60% of the cast
ECHO_MAX = 2

FLOW_WINDOW = 1.0
FLOW_STEP_DISTANCE = 0.6
FINISHER_RADIUS = 44.0
FINISHER_POWER_CAP = 40.0
FINISHER_OPENING = 0.6


def _tags(effect) -> set:
    return getattr(effect, "tags", None) or set()


def _is_covenant(effect) -> bool:
    return COV in _tags(effect)


class Runtime:
    """No covenant mechanics (the Unblessed, and the base class)."""

    def __init__(self, build: Build):
        self.build = build
        self.world = None

    @property
    def rank(self) -> int:
        return self.build.rank

    def attach(self, world) -> None:
        self.world = world
        self._register(world)

    def _register(self, world) -> None:
        pass

    def reset_transient(self) -> None:
        pass

    def hud(self) -> dict:
        return dict(resource="Fragments", value=len(self.build.fragments), max=0, window=0.0,
                    label="", rank=self.build.rank)

    # ---- helpers ---------------------------------------------------------
    def _act(self, label: str, elements):
        act = self.world.new_activation(None, label, elements)
        act.pending = False
        return act

    def _spawn(self, stage: dict, elements, x, y, angle=0.0, aim=None, tag="", follow=None,
               label="Covenant"):
        w = self.world
        act = self._act(label, elements)
        return w.spawn_stage(stage, elements, act, x, y, angle, aim=aim, secondary=True,
                             follow=follow, source=w.player, tags={COV, tag})

    def _set_markers(self, markers: list[dict]) -> None:
        w = self.world
        w.markers = [m for m in w.markers if not m.get("cov")] + [dict(m, cov=True)
                                                                   for m in markers]

    def _flash(self, x, y, text, element=None, r=14.0) -> None:
        self.world.markers.append(dict(shape="ring", x=x, y=y, r=r, element=element,
                                       label=text, life=0.4))

    def _player_item(self, act):
        if act is None or act.slot is None:
            return None
        return self.build.slots[act.slot].item


# ==========================================================================
# Kharos — Resolve: guard, commit, release
# ==========================================================================
class KharosRuntime(Runtime):
    def __init__(self, build: Build):
        super().__init__(build)
        self.reset_transient()

    def reset_transient(self) -> None:
        self.resolve = 0
        self.counter_window = 0.0
        self.ward_credit: dict[int, list] = {}   # id(ward) -> [ward, resolve stored]
        self.fortified: dict[int, list] = {}     # id(ward) -> [ward, power, cooldown]

    def _register(self, w) -> None:
        w.on("block", self._on_block)
        w.on("hit", self._on_hit)
        w.on("pre_action", self._on_pre_action)
        w.on("action_active", self._on_action_active)
        w.on("tick", self._on_tick)

    def _on_block(self, w, ev) -> None:
        if not ev["result"].meaningful:
            return
        wards = ev.get("wards") or []
        if wards:
            ward = wards[0]
            rec = self.ward_credit.setdefault(id(ward), [ward, 0])
            if rec[1] < RESOLVE_PER_WARD and self.resolve < RESOLVE_MAX:
                rec[1] += 1
                self.resolve += 1
                self._flash(w.player.x, w.player.y - 10, f"RESOLVE {self.resolve}", Element.ROCK)
        if self.rank >= 1:
            self.counter_window = COUNTER_WINDOW
        if self.rank >= 2:      # fortified ward strikes back on every block (cooldown-bounded)
            for ward in wards:
                rec = self.fortified.get(id(ward))
                if rec and rec[0] is ward and rec[2] <= 0:
                    rec[2] = FORTIFIED_PULSE_CD
                    p = w.player
                    stage = dict(shape="ring", radius=40, power=rec[1], impact=25,
                                 knockback=220, active=0.12)
                    self._spawn(stage, (ward.affinity,), p.x, p.y, follow=p, tag="fortified",
                                label="Fortified Strike")

    def _on_hit(self, w, ev) -> None:
        if self.resolve <= 0 or ev.get("secondary") or _is_covenant(ev.get("effect")):
            return
        res = ev["result"]
        if res is None or res.total <= 0:
            return
        item = self._player_item(ev.get("act"))
        if item is None or item.form is not Form.MELEE:
            return
        n = self.resolve
        self.resolve = 0
        tgt = ev["target"]
        elements = tuple(c.element for c in res.components)
        stage = dict(shape="ring", radius=28 + 6 * n, power=min(40.0, 8 + 10 * n),
                     impact=15 * n, knockback=160, active=0.12)
        self._spawn(stage, elements, tgt.x, tgt.y, tag="resolve", label="Resolve Release")
        self._flash(tgt.x, tgt.y, "RELEASE", elements[0], r=stage["radius"])

    def _on_pre_action(self, w, ev) -> None:
        req = ev["req"]
        slot = self.build.slots[req["slot"]]
        item = slot.item
        if self.rank >= 2 and slot.enhanced and self.resolve > 0:
            n = self.resolve
            self.resolve = 0
            base = item.stage(0, True)
            if item.form is Form.MELEE:
                st = dict(base, name="Fortified Quake", shape="ring", radius=60,
                          power=base["power"] + 8 * n, impact=base.get("impact", 0) + 20 * n,
                          knockback=240, windup=min(base["windup"], 0.18), active=0.14)
            elif item.form is Form.RANGED:
                st = dict(base, name="Charged Shot", shape="bolt", pierce=3,
                          radius=base.get("radius", 5) * 1.8, power=base["power"] + 8 * n,
                          speed=base.get("speed", 250), count=1)
            else:
                st = dict(base, name="Fortified Ward", power=base["power"] + 10 * n)
            req["stage"] = st
            req["stage_index"] = 0
            req["tags"].update({"fortified", "no_follow"})
            req["fortify_charges"] = n
            return
        if self.rank >= 1 and self.counter_window > 0 and item.form is Form.MELEE:
            self.counter_window = 0.0
            req["windup_mult"] = 0.0
            req["drop_ward"] = True
            req["tags"].add("counter")

    def _on_action_active(self, w, ev) -> None:
        a = ev["action"]
        if "fortified" not in a.tags or a.item.form is not Form.DEFENSE:
            return
        for eff in ev.get("effects") or []:
            if hasattr(eff, "durability"):
                power = 10 + 0.3 * eff.max_durability
                self.fortified[id(eff)] = [eff, power, 0.0]

    def _on_tick(self, w, ev) -> None:
        dt = ev["dt"]
        self.counter_window = max(0.0, self.counter_window - dt)
        live = {id(x) for x in w.player.wards}
        for rec in self.fortified.values():
            rec[2] = max(0.0, rec[2] - dt)
        self.fortified = {k: v for k, v in self.fortified.items() if k in live and v[0] in w.player.wards}
        self.ward_credit = {k: v for k, v in self.ward_credit.items() if k in live}
        p = w.player
        marks = []
        if self.resolve:
            marks.append(dict(shape="ring", x=p.x, y=p.y - 9, r=11 + 3 * self.resolve,
                              element=Element.ROCK, label=f"Resolve {self.resolve}"))
        if self.counter_window > 0:
            marks.append(dict(shape="text", x=p.x, y=p.y - 34, r=0, element=Element.ROCK,
                              label="COUNTER"))
        self._set_markers(marks)

    def hud(self) -> dict:
        label = ""
        if self.counter_window > 0:
            label = "COUNTER"
        elif self.rank >= 2 and self.resolve > 0:
            label = "FORTIFY READY"
        return dict(resource="Resolve", value=self.resolve, max=RESOLVE_MAX,
                    window=self.counter_window, label=label, rank=self.build.rank)


# ==========================================================================
# Veyra — Weaving: prepare, connect, release
# ==========================================================================
class VeyraRuntime(Runtime):
    def __init__(self, build: Build):
        super().__init__(build)
        self.reset_transient()

    def reset_transient(self) -> None:
        self.anchors: list[dict] = []   # {x, y, elements, slot, life}
        self.ley = None                 # active Field

    def _register(self, w) -> None:
        w.on("effect_end", self._on_effect_end)
        w.on("glyph_fire", self._on_glyph_fire)
        w.on("action_active", self._on_action_active)
        w.on("tick", self._on_tick)

    # ---- anchors
    def place_anchor(self, x, y, elements, slot) -> dict:
        ax, ay, aw, ah = C.ARENA
        a = dict(x=min(max(x, ax + 8), ax + aw - 8), y=min(max(y, ay + 8), ay + ah - 8),
                 elements=tuple(elements), slot=slot, life=ANCHOR_LIFE)
        self.anchors.append(a)
        if len(self.anchors) > ANCHOR_MAX:
            self.anchors.pop(0)          # oldest replaced
        return a

    def _spell_source(self, effect):
        """The slot of a player spell effect that may leave an anchor, else None."""
        if effect is None or getattr(effect, "hostile", True) or _is_covenant(effect):
            return None
        if getattr(effect, "secondary", False):
            return None
        act = getattr(effect, "act", None)
        item = self._player_item(act)
        if item is None or item.form is not Form.RANGED:
            return None
        return act.slot

    def _on_effect_end(self, w, ev) -> None:
        eff = ev["effect"]
        if type(eff).__name__ != "Bolt":
            return
        slot = self._spell_source(eff)
        if slot is not None:
            self.place_anchor(ev["x"], ev["y"], eff.elements, slot)

    def _on_glyph_fire(self, w, ev) -> None:
        eff = ev["effect"]
        if eff.hostile or _is_covenant(eff):
            return
        act = eff.act
        if act is not None and act.slot is not None:
            for a in list(self.anchors):
                if a["slot"] != act.slot and math.hypot(a["x"] - eff.x, a["y"] - eff.y) <= eff.radius + ANCHOR_R:
                    self._detonate(a)
        slot = self._spell_source(eff)
        if slot is not None:
            self.place_anchor(eff.x, eff.y, eff.elements, slot)

    def _detonate(self, a: dict) -> None:
        if a not in self.anchors:
            return
        self.anchors.remove(a)
        stage = dict(shape="ring", radius=30, power=18, impact=14, knockback=120, active=0.12)
        self._spawn(stage, a["elements"], a["x"], a["y"], tag="weave", label="Glyph Burst")
        self._flash(a["x"], a["y"], "BURST", a["elements"][0], r=30)

    def _touches(self, eff, a) -> bool:
        if type(eff).__name__ == "Strike":
            dx, dy = a["x"] - eff.x, a["y"] - eff.y
            d = math.hypot(dx, dy)
            if d > eff.reach + ANCHOR_R:
                return False
            if eff.shape == "ring" or d <= ANCHOR_R:
                return True
            diff = abs((math.atan2(dy, dx) - eff.angle + math.pi) % (2 * math.pi) - math.pi)
            return diff <= eff.half_angle + math.asin(min(1.0, ANCHOR_R / d))
        return math.hypot(a["x"] - eff.x, a["y"] - eff.y) <= eff.radius + ANCHOR_R

    def _check_detonations(self, w) -> None:
        if not self.anchors:
            return
        effects = [s for s in w.strikes if not s.hostile] + \
                  [b for b in w.bolts if not b.hostile and not b.dead]
        for eff in effects:
            act = getattr(eff, "act", None)
            if _is_covenant(eff) or act is None or act.slot is None:
                continue
            for a in list(self.anchors):
                if a["slot"] != act.slot and self._touches(eff, a):
                    self._detonate(a)

    # ---- link / echo
    def _on_action_active(self, w, ev) -> None:
        a = ev["action"]
        if _is_covenant(a) or "echo" in a.tags:
            return
        slot = self.build.slots[a.slot]
        if self.rank >= 2 and slot.enhanced and self.anchors:
            self._echo(a)
            return
        if (self.rank >= 1 and a.item.form is Form.RANGED and len(self.anchors) >= 2
                and (self.ley is None or self.ley.life <= 0)):
            a1, a2 = self.anchors[0], self.anchors[1]
            els = []
            for e in a1["elements"] + a2["elements"]:
                if e not in els:
                    els.append(e)
            act = self._act("Ley Line", tuple(els[:2]))
            self.ley = w.spawn_field("line", a1["x"], a1["y"], a2["x"], a2["y"], 6, 9,
                                     tuple(els[:2]), LEY_LIFE, LEY_INTERVAL, act,
                                     tags={COV, "ley"})

    def _echo(self, a) -> None:
        w = self.world
        p = w.player
        if a.stage["shape"] == "ward":
            return
        anchors, self.anchors = self.anchors[:ECHO_MAX], []
        for anc in anchors:
            st = dict(a.stage)
            st["power"] = st["power"] * ECHO_RATIO
            st["windup"] = 0.0
            ang = math.atan2(p.aim[1] - anc["y"], p.aim[0] - anc["x"])
            self._spawn(st, a.elements, anc["x"], anc["y"], ang, aim=(anc["x"], anc["y"]),
                        tag="echo", label="Echo")
            self._flash(anc["x"], anc["y"], "ECHO", a.elements[0], r=16)

    def _on_tick(self, w, ev) -> None:
        dt = ev["dt"]
        self._check_detonations(w)
        for a in self.anchors:
            a["life"] -= dt
        self.anchors = [a for a in self.anchors if a["life"] > 0]
        if self.ley is not None and self.ley.life <= 0:
            self.ley = None
        marks = [dict(shape="ring", x=a["x"], y=a["y"], r=ANCHOR_R, element=a["elements"][0],
                      label="glyph") for a in self.anchors]
        if self.ley is not None:
            f = self.ley
            marks.append(dict(shape="line", x=f.x0, y=f.y0, x2=f.x1, y2=f.y1, r=f.radius,
                              element=f.elements[0], label="ley"))
        self._set_markers(marks)

    def hud(self) -> dict:
        label = ""
        if self.rank >= 2 and self.anchors:
            label = "ECHO READY"
        elif self.rank >= 1 and len(self.anchors) >= 2 and self.ley is None:
            label = "LINK READY"
        return dict(resource="Glyphs", value=len(self.anchors), max=ANCHOR_MAX,
                    window=self.ley.life if self.ley is not None else 0.0, label=label,
                    rank=self.build.rank)


# ==========================================================================
# Syth — Flow: react, reposition, chain
# ==========================================================================
class SythRuntime(Runtime):
    def __init__(self, build: Build):
        super().__init__(build)
        self.reset_transient()

    def reset_transient(self) -> None:
        self.flow = 0.0
        self.step_ready = False
        self.step_armed_by = None     # activation id that armed the current step
        self.finisher_used = False

    def _register(self, w) -> None:
        w.on("dodge", self._open_flow)
        w.on("parry", self._open_flow)
        w.on("pre_action", self._on_pre_action)
        w.on("hit", self._on_hit)
        w.on("pre_dash", self._on_pre_dash)
        w.on("chain_end", self._on_chain_end)
        w.on("tick", self._on_tick)

    def _open_flow(self, w, ev) -> None:
        self.flow = FLOW_WINDOW
        self._flash(w.player.x, w.player.y - 10, "FLOW", Element.SCISSORS)

    def _on_pre_action(self, w, ev) -> None:
        req = ev["req"]
        slot = self.build.slots[req["slot"]]
        item = slot.item
        chain = w.player.chain
        if (self.rank >= 2 and slot.enhanced and req["chained"] and chain.hits >= 2
                and not self.finisher_used):
            self.finisher_used = True
            base = item.stage(0, True)
            els = tuple(chain.elements[:3]) or item.elements
            req["stage"] = dict(base, name="Flow Finisher", shape="ring", radius=FINISHER_RADIUS,
                                power=min(FINISHER_POWER_CAP, base["power"] * 1.2),
                                impact=max(base.get("impact", 0), 30), knockback=150,
                                windup=min(base["windup"], 0.08), active=0.12)
            req["stage_index"] = 0
            req["elements"] = els
            req["tags"].update({"flow_finisher", "no_follow"})
        if self.flow > 0:
            self.flow = 0.0
            req["windup_mult"] = 0.0
            if req["stage"] is None and item.stages >= 2:
                req["stage_index"] = max(req["stage_index"], 1)
            req["tags"].add("flow")
            req["free"] = True

    def _on_hit(self, w, ev) -> None:
        eff = ev.get("effect")
        if "flow_finisher" in _tags(eff):
            tgt = ev["target"]
            tgt.opening = max(tgt.opening, FINISHER_OPENING)
            return
        if ev.get("secondary") or _is_covenant(eff):
            return
        act = ev.get("act")
        a = w.player.action
        if act is None or act.slot is None or a is None or act is not a.act:
            return
        if self.rank >= 1 and act.id != self.step_armed_by:
            self.step_ready = True
            self.step_armed_by = act.id

    def _on_pre_dash(self, w, ev) -> None:
        if self.rank < 1 or not self.step_ready:
            return
        ch = w.player.chain
        if ch.count <= 0 or ch.window <= 0:
            return
        req = ev["req"]
        req["ignore_cooldown"] = True
        req["keep_chain"] = True
        req["distance"] = FLOW_STEP_DISTANCE
        self.step_ready = False
        self._flash(w.player.x, w.player.y - 10, "FLOW STEP", Element.SCISSORS)

    def _on_chain_end(self, w, ev) -> None:
        self.step_ready = False
        self.finisher_used = False

    def _on_tick(self, w, ev) -> None:
        self.flow = max(0.0, self.flow - ev["dt"])
        p = w.player
        marks = []
        if self.flow > 0:
            marks.append(dict(shape="ring", x=p.x, y=p.y - 9, r=14, element=Element.SCISSORS,
                              label="FLOW"))
        self._set_markers(marks)

    def hud(self) -> dict:
        chain = self.world.player.chain if self.world is not None else None
        hits = chain.hits if chain is not None else 0
        label = ""
        if self.flow > 0:
            label = "FLOW"
        elif (self.rank >= 2 and hits >= 2 and not self.finisher_used
              and (chain.window > 0 or self.world.player.action is not None)):
            label = "FINISHER READY"
        elif self.rank >= 1 and self.step_ready:
            label = "STEP READY"
        return dict(resource="Flow", value=hits, max=C.CHAIN_MAX, window=self.flow,
                    label=label, rank=self.build.rank)


def make_runtime(build: Build) -> Runtime:
    return {Covenant.KHAROS: KharosRuntime, Covenant.VEYRA: VeyraRuntime,
            Covenant.SYTH: SythRuntime}.get(build.covenant, Runtime)(build)


__all__ = ["Runtime", "KharosRuntime", "VeyraRuntime", "SythRuntime", "make_runtime",
           "Covenant"]
