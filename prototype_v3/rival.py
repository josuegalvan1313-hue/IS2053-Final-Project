"""Rival AI controller for Prototype 0.3 (no pygame).

INTERFACE (used by app.py, duel.py and tests — keep stable):
  RivalController(fid, seed=0, personality="duelist")
  RivalController.command(view: sim.ArenaView, dt: float) -> sim.Command
  RivalController.reset()                 clear memory (called on arena reset)
  PERSONALITIES: dict[str, dict]          tunable personalities by name

The rival plays by the SAME rules as the player: it only returns `Command`
objects (move, aim, attack press, guard held, spell presses, dash press),
which `Arena.step` treats exactly like human input.

Fairness:
  * It only sees the `ArenaView` it is handed (positions, visible states,
    effects). It never touches the Arena, the opponent's Command or buffer.
  * Perception lag: the opponent and effects are read from a view that is
    `lag` seconds old (its own state is current: it knows what it is doing).
  * Bounded decisions: it re-plans every `interval` seconds (seeded jitter)
    and holds movement/guard between decisions; presses happen only on
    decision ticks.
  * Imperfect: personality-driven hesitation (`mistake`), guard/parry/dash
    skill rolls, its own seeded random generator. No stat boosts.

Behaviour adapted from V2's autoplay pilot: reach-based spacing, threat
evasion, cached grid-BFS pathing around pillars and picking the tool that
fits the situation.

V0.3.1 rhythm changes (owner feedback: too fast, no point to spacing):
  * Spacing by equipment range: the longer-reach fighter holds the band
    between both reaches; the shorter-reach fighter waits just outside the
    foe's reach (bait), steps out of visible windups near the edge and only
    forces entry after a personality `patience`.
  * Real openings only: exposed foes, casting foes, a foe's FINAL-stage
    recovery or a visibly missed swing. Mid-combo recoveries and brief
    hitstuns are not punished (a lagged observer would walk into the next cut).
  * Sustained pressure is answered by holding the guard (blocks; seen-early
    swings are blocked, late ones get a timed parry roll) or by giving
    ground; the guard is kept through the foe's combo and dropped for the
    final-stage opening.
  * Reset periods: after an own sequence or a hit taken, a seeded chance to
    back off to neutral spacing for a short time instead of pursuing.
  * Neutral movement mixes holding, in/out footsies and short side-steps
    (less constant orbiting).
  * Rune Glyphs lead a moving foe using a velocity estimated from the
    rival's own lagged views (visible motion only).
"""
from __future__ import annotations

import math
import random
from collections import deque

from . import config as C
from .equipment import WEAPON_BY_NAME, weapon_is_heavy
from .geometry import Rect, circle_rect_overlap, norm, segment_hits_rect
from .sim import ArenaView, Command

# Tunables per personality. lag/interval in seconds; skills/rates in 0..1;
# range_mult scales the preferred distance around the own weapon reach;
# spell_range is the preferred distance for spell play.
# V0.3.1 additions:
#   block_pref   chance to hold the guard (block) instead of attempting a timed parry
#   punish       chance to commit into a visible opening (recovery / whiff / exposed)
#   reset_chance chance to take a reset period after an own sequence or a hit taken
#   reset_time   (lo, hi) seconds of backing off to neutral spacing
#   strafe_rate  share of neutral decisions spent side-stepping (the rest: hold / footsie)
#   patience     seconds a shorter-reach fighter waits at the edge before forcing entry
PERSONALITIES: dict[str, dict] = {
    "duelist": dict(lag=0.18, interval=(0.08, 0.14), aggression=0.6, guard_skill=0.6,
                    parry_skill=0.3, dash_skill=0.6, spell_use=0.5, mistake=0.08,
                    range_mult=1.0, spell_range=150.0, combo=3, block_pref=0.55, punish=0.75,
                    reset_chance=0.6, reset_time=(0.35, 0.7), strafe_rate=0.35, patience=1.4,
                    desc="Balanced: works the edge of reach, punishes misses, resets after "
                         "sequences."),
    "berserker": dict(lag=0.16, interval=(0.07, 0.12), aggression=0.9, guard_skill=0.35,
                      parry_skill=0.1, dash_skill=0.45, spell_use=0.25, mistake=0.12,
                      range_mult=0.85, spell_range=120.0, combo=3, block_pref=0.5,
                      punish=0.6, reset_chance=0.25, reset_time=(0.2, 0.4), strafe_rate=0.25,
                      patience=0.6,
                      desc="Aggressive: presses in, rarely guards, short resets, trades hits."),
    "warden": dict(lag=0.20, interval=(0.09, 0.15), aggression=0.35, guard_skill=0.85,
                   parry_skill=0.5, dash_skill=0.5, spell_use=0.35, mistake=0.06,
                   range_mult=1.1, spell_range=150.0, combo=2, block_pref=0.6, punish=0.85,
                   reset_chance=0.7, reset_time=(0.4, 0.9), strafe_rate=0.2, patience=2.2,
                   desc="Defensive: blocks and parries most, counter-attacks openings."),
    "arcanist": dict(lag=0.20, interval=(0.09, 0.15), aggression=0.4, guard_skill=0.5,
                     parry_skill=0.2, dash_skill=0.7, spell_use=0.95, mistake=0.08,
                     range_mult=1.0, spell_range=170.0, combo=2, block_pref=0.5, punish=0.6,
                     reset_chance=0.6, reset_time=(0.35, 0.8), strafe_rate=0.4, patience=1.6,
                     desc="Spell-focused: keeps range, bolts and glyphs, dashes away."),
}

CELL = 8
BODY_R = 9.0


def _wall_rects(bounds) -> list[Rect]:
    ax, ay, aw, ah = bounds
    big = 400
    return [Rect(ax - big, ay - big, aw + 2 * big, big), Rect(ax - big, ay + ah, aw + 2 * big, big),
            Rect(ax - big, ay, big, ah), Rect(ax + aw, ay, big, ah)]


class RivalController:
    def __init__(self, fid: int, seed: int = 0, personality: str = "duelist"):
        self.fid = fid
        self.seed = seed
        self.personality = personality if personality in PERSONALITIES else "duelist"
        self.p = PERSONALITIES[self.personality]
        self.reset()

    # ------------------------------------------------------------ lifecycle
    def reset(self) -> None:
        self.rng = random.Random((self.seed * 7919 + self.fid * 104729) & 0xFFFFFFFF)
        self.t = 0.0
        self.history: deque = deque()
        self.next_decision = 0.0
        self.hold_move = (0.0, 0.0)
        self.hold_guard = False
        self.hold_aim: tuple | None = None
        self.combo_left = 0
        self.strafe = 1 if self.rng.random() < 0.5 else -1
        self.strafe_timer = 0.0
        self.path_cache = None
        self.plan = "neutral"
        self.pressed_stage = -1
        self.stance = False
        self.decisions = 0
        # V0.3.1 memory (own state is current; foe facts come from the lagged view)
        self.reset_until = -1.0           # backing-off period end time
        self.prev_hp = None
        self.prev_action = None           # own action kind at the previous decision
        self.foe_windup_hp = None         # own HP when the foe's current swing started
        self.foe_whiffed = False          # the foe's last visible swing missed us
        self.edge_since = None            # time we started waiting at the edge of range
        self.pressure = 0.0               # decaying measure of the foe's recent attacking
        self.aim_override = None

    # ------------------------------------------------------------ perception
    def _foe_velocity(self) -> tuple[float, float]:
        """Foe velocity estimated from the two oldest stored (lagged) views."""
        if len(self.history) < 2:
            return 0.0, 0.0
        (t0, v0), (t1, v1) = self.history[0], self.history[1]
        if not v0.foes or not v1.foes or t1 - t0 <= 0:
            return 0.0, 0.0
        return ((v1.foes[0].x - v0.foes[0].x) / (t1 - t0),
                (v1.foes[0].y - v0.foes[0].y) / (t1 - t0))

    def _perceived(self, view: ArenaView) -> ArenaView:
        """Latest stored view at least `lag` seconds old (oldest available at start)."""
        self.history.append((self.t, view))
        cutoff = self.t - self.p["lag"]
        while len(self.history) > 1 and self.history[1][0] <= cutoff:
            self.history.popleft()
        return self.history[0][1]

    # ------------------------------------------------------------ main entry
    def command(self, view: ArenaView, dt: float) -> Command:
        self.t += dt
        old = self._perceived(view)
        if self.t + 1e-9 < self.next_decision:
            return Command(move=self.hold_move, aim=self.hold_aim, guard=self.hold_guard)
        lo, hi = self.p["interval"]
        self.next_decision = self.t + self.rng.uniform(lo, hi)
        self.decisions += 1
        return self._decide(view.me, old, view)

    # ------------------------------------------------------------ helpers
    def _los(self, pillars, x0, y0, x1, y1) -> bool:
        return not any(segment_hits_rect(x0, y0, x1, y1, r) for r in pillars)

    def _clear(self, solids, x0, y0, x1, y1) -> bool:
        d = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(d / 4))
        for k in range(steps + 1):
            t = k / steps
            if any(circle_rect_overlap(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, BODY_R, s)
                   for s in solids):
                return False
        return True

    def _bfs(self, solids, start, goal):
        # V1: the grid covers the view bounds (larger campaign maps); for the 640x360
        # training arena this is the same grid as before.
        bx, by, bw, bh = self._bounds
        w = int(max(C.LOGICAL_W, bx + bw + CELL) // CELL)
        h = int(max(C.LOGICAL_H, by + bh + CELL) // CELL)

        def free(c):
            x, y = c[0] * CELL + CELL / 2, c[1] * CELL + CELL / 2
            return 0 <= c[0] < w and 0 <= c[1] < h and not any(
                circle_rect_overlap(x, y, BODY_R, s) for s in solids)
        prev = {start: None}
        q = deque([start])
        while q:
            c = q.popleft()
            if c == goal:
                break
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (c[0] + dx, c[1] + dy)
                if n not in prev and (n == goal or free(n)):
                    prev[n] = c
                    q.append(n)
        if goal not in prev:
            return []
        path, c = [], goal
        while c is not None and c != start:
            path.append(c)
            c = prev[c]
        return path[::-1]

    def _steer(self, view: ArenaView, me, tx, ty):
        """Direction toward (tx, ty), routing around pillars with a cached BFS."""
        if not view.pillars or self._los(view.pillars, me.x, me.y, tx, ty):
            return norm(tx - me.x, ty - me.y)
        solids = list(view.pillars) + _wall_rects(view.bounds)
        self._bounds = view.bounds
        goal = (int(tx // CELL), int(ty // CELL))
        c = self.path_cache
        if c is None or c[0] != goal or self.t - c[1] > 0.3:
            c = (goal, self.t, self._bfs(solids, (int(me.x // CELL), int(me.y // CELL)), goal))
            self.path_cache = c
        path = c[2]
        if not path:
            return norm(tx - me.x, ty - me.y)
        for cx, cy in reversed(path[:12]):
            wx, wy = cx * CELL + CELL / 2, cy * CELL + CELL / 2
            if self._clear(solids, me.x, me.y, wx, wy):
                return norm(wx - me.x, wy - me.y)
        cx, cy = path[0]
        return norm(cx * CELL + CELL / 2 - me.x, cy * CELL + CELL / 2 - me.y)

    def _keep_inside(self, view, me, move):
        ax, ay, aw, ah = view.bounds
        mx, my = move
        if me.x < ax + 24 and mx < 0:
            mx = abs(mx) * 0.5 + 0.3
        if me.x > ax + aw - 24 and mx > 0:
            mx = -abs(mx) * 0.5 - 0.3
        if me.y < ay + 24 and my < 0:
            my = abs(my) * 0.5 + 0.3
        if me.y > ay + ah - 24 and my > 0:
            my = -abs(my) * 0.5 - 0.3
        return norm(mx, my) if (mx or my) else (0.0, 0.0)

    def _roll(self, chance: float) -> bool:
        return self.rng.random() < chance

    # ------------------------------------------------------------ decision
    def _bookkeeping(self, me, foe) -> None:
        """Track own sequences, hits taken and the foe's visible misses (V0.3.1)."""
        p = self.p
        lo, hi = p["reset_time"]
        hit = self.prev_hp is not None and me.hp < self.prev_hp - 1e-6
        seq_over = (self.prev_action == "weapon" and me.action_kind is None
                    and self.combo_left <= 0)
        if (hit or seq_over) and self.t >= self.reset_until and self._roll(p["reset_chance"]):
            self.reset_until = self.t + self.rng.uniform(lo, hi)
        self.prev_hp = me.hp
        self.prev_action = me.action_kind
        self.pressure *= 0.9
        if foe.action_kind == "weapon":
            self.pressure += 1.0
        if foe.action_kind == "weapon" and foe.phase == "windup":
            if self.foe_windup_hp is None:
                self.foe_windup_hp = me.hp
            self.foe_whiffed = False
        elif foe.action_kind == "weapon" and foe.phase == "recovery":
            if self.foe_windup_hp is not None:
                self.foe_whiffed = me.hp >= self.foe_windup_hp - 1e-6
                self.foe_windup_hp = None
        elif foe.action_kind is None:
            self.foe_windup_hp = None
            self.foe_whiffed = False

    def _decide(self, me, old: ArenaView, now: ArenaView) -> Command:
        p = self.p
        foe = old.foes[0] if old.foes else None
        if foe is None:
            self.hold_move, self.hold_guard = (0.0, 0.0), False
            return Command()
        self._bookkeeping(me, foe)
        self.aim_override = None
        aim = (foe.x, foe.y)
        dx, dy = foe.x - me.x, foe.y - me.y
        dist = math.hypot(dx, dy) or 1e-6
        ux, uy = dx / dist, dy / dist
        busy = me.state in ("stagger", "hitstun", "dash", "ko")
        attack = dash = False
        spell = [False, False]
        guard = False
        hesitate = self._roll(p["mistake"])
        los = self._los(now.pillars, me.x, me.y, foe.x, foe.y)

        # -------- threats (from the lagged view) -------------------------
        threat = None            # (kind, x, y, urgency)
        for ef in old.effects:
            if ef.team == me.team:
                continue
            if ef.kind == "glyph":
                left = ef.time_left - p["lag"]
                if math.hypot(me.x - ef.x, me.y - ef.y) < ef.radius + 10 and left < 0.6:
                    threat = ("glyph", ef.x, ef.y, left)
                    break
            elif ef.kind == "bolt":
                rx, ry = me.x - ef.x, me.y - ef.y
                closing = rx * ef.vx + ry * ef.vy > 0
                if closing and math.hypot(rx, ry) < 110:
                    threat = threat or ("bolt", ef.x, ef.y, math.hypot(rx, ry))
        foe_swing = (foe.action_kind == "weapon" and foe.phase in ("windup", "active")
                     and dist < foe.reach + 22)
        if threat is None and foe_swing:
            left = max(0.0, foe.phase_total - foe.phase_time) if foe.phase == "windup" else 0.0
            threat = ("swing", foe.x, foe.y, left)

        move = self.hold_move
        self.strafe_timer -= 0.1
        if self.strafe_timer <= 0:
            self.strafe_timer = self.rng.uniform(1.0, 2.5)
            if self._roll(0.35):
                self.strafe = -self.strafe
        low_guard = me.guard_meter < 30

        if busy:
            self.combo_left = 0
        elif threat is not None and not hesitate:
            kind, tx, ty, urg = threat
            away = norm(me.x - tx, me.y - ty)
            if away == (0.0, 0.0):
                away = (-ux, -uy)
            if kind == "glyph":
                move = away
                if me.dash_ready and self._roll(p["dash_skill"] + 0.25):
                    dash = True
                self.plan = "evade"
            elif kind == "bolt":
                if not low_guard and self._roll(p["guard_skill"] + 0.15):
                    guard = True
                    move = (0.0, 0.0)
                elif me.dash_ready and self._roll(p["dash_skill"]):
                    side = (-uy * self.strafe, ux * self.strafe)
                    move, dash = side, True
                else:
                    move = (-uy * self.strafe, ux * self.strafe)
                self.plan = "evade"
            else:  # a visible foe swing that can reach us
                heavy = weapon_is_heavy(foe.weapon)
                perceived_left = urg - p["lag"] * 0.5
                edge = dist > foe.reach - 4            # near the edge: stepping out works
                early = foe.phase == "windup" and perceived_left >= 0.18
                if (me.action_kind == "weapon" and me.phase in ("windup", "active")
                        and self._roll(p["aggression"] * 0.3)):
                    pass                                   # committed: trade
                elif self.hold_guard and me.guarding and not low_guard:
                    guard = True                           # keep blocking through it
                    self.plan = "block"
                elif edge and foe.phase == "windup" and self._roll(0.35 + p["dash_skill"] * 0.5):
                    move = away                            # step out: make it whiff
                    self.plan = "step out"
                elif early and not low_guard and self._roll(
                        p["guard_skill"] * (0.6 + p["block_pref"])):
                    guard = True                           # seen early: raise and block
                    self.plan = "block"
                elif (not early and foe.phase == "windup" and not low_guard
                      and perceived_left < 0.16 and self._roll(p["parry_skill"])):
                    guard = True                           # late: timed parry attempt
                    self.plan = "parry"
                elif not low_guard and self._roll(p["guard_skill"] * p["block_pref"]):
                    guard = True
                    self.plan = "block"
                elif me.dash_ready and self._roll(p["dash_skill"] * (1.0 if heavy else 0.6)):
                    move, dash = away, True
                    self.plan = "evade"
                else:
                    move = away
                    self.plan = "retreat"
            if guard:
                move = (0.0, 0.0)
        elif (self.hold_guard and me.guarding and not low_guard and not hesitate
              and foe.action_kind == "weapon" and foe.phase == "recovery"
              and not self._final_stage(foe) and dist < foe.reach + 20
              and not self._roll(p["aggression"] * 0.35)):
            guard, move = True, (0.0, 0.0)                 # the combo is not over yet
            self.plan = "block"
        else:
            move, attack, spell = self._offense(me, foe, dist, ux, uy, los, now, hesitate)
            guard = self.stance and not attack and not any(spell)

        if self.aim_override is not None:
            aim = self.aim_override
        move = self._keep_inside(now, me, move)
        self.hold_move = move
        self.hold_guard = guard
        self.hold_aim = aim
        return Command(move=move, aim=aim, attack=attack, guard=guard, spell=tuple(spell),
                       dash=dash)

    @staticmethod
    def _final_stage(foe) -> bool:
        """Public equipment knowledge: is the foe's visible stage its weapon's last?"""
        w = WEAPON_BY_NAME.get(foe.weapon)
        return w is not None and foe.stage_index >= len(w.stages) - 1

    def _offense(self, me, foe, dist, ux, uy, los, view, hesitate):
        p = self.p
        attack = False
        spell = [False, False]
        reach = me.reach
        heavy = weapon_is_heavy(me.weapon)
        foe_reach = foe.reach
        foe_open = foe.exposed            # a brief hitstun is over before a lagged observer sees it
        foe_casting = foe.action_kind == "spell" and foe.phase == "windup"
        foe_recovering = foe.action_kind == "weapon" and foe.phase == "recovery"
        whiff = foe_recovering and self.foe_whiffed
        # combo continuation: one press per stage (the sim holds a press made during the
        # committed part of a swing, so pressing during active/recovery queues the next stage)
        if me.action_kind == "weapon" and me.phase in ("active", "recovery") \
                and self.combo_left > 0 and self.pressed_stage != me.stage_index \
                and dist < reach + 10 and not hesitate:
            self.combo_left -= 1
            self.pressed_stage = me.stage_index
            return (0.0, 0.0), True, spell
        if me.action_kind is None:
            self.pressed_stage = -1
        if me.action_kind is not None:
            return (0.0, 0.0), False, spell
        # -------- punish visible openings (exposed, stunned, casting, recovering)
        final = foe_recovering and self._final_stage(foe)
        # Only real openings: a mid-combo recovery is NOT one (the next stage is
        # usually already winding up by the time a lagged observer sees it).
        opening = foe_recovering and (whiff or final)
        if foe_open or foe_casting or (opening and self._roll(p["punish"])):
            self.plan = "punish"
            self.edge_since = None
            move = self._steer(view, me, foe.x, foe.y) if dist > reach - 4 else (0.0, 0.0)
            if dist < reach + 8 and not hesitate:
                attack = True
                self.combo_left = (p["combo"] - 1) if not heavy else 1
                self.reset_until = -1.0
            elif foe_casting and dist > reach + 30 and me.spell_ready[0] and los \
                    and self._roll(p["spell_use"]):
                spell[0] = True
            elif dist < reach + 60 and me.dash_ready and (foe_open or whiff) \
                    and self._roll(p["aggression"] * 0.5):
                return (ux, uy), False, [False, False]   # walk in hard; no dash-in spam
            return move, attack, spell
        # -------- under sustained pressure: hold the guard or give ground
        pressed = self.pressure > 2.5 and dist < foe_reach + 30
        if pressed and not hesitate:
            self.edge_since = None
            if me.guard_meter > 35 and self._roll(p["guard_skill"] * p["block_pref"] * 2.0):
                self.plan = "pressure guard"
                self.stance = True
                return (0.0, 0.0), False, spell
            self.stance = False
            self.plan = "give ground"
            side = (-uy * self.strafe * 0.4, ux * self.strafe * 0.4)
            return norm(-ux + side[0], -uy + side[1]), False, spell
        # -------- reset period: back off to neutral spacing, no pursuit
        neutral_d = max(reach, foe_reach) + 26
        if self.t < self.reset_until:
            self.plan = "reset"
            self.stance = False
            if dist < neutral_d:
                return (-ux, -uy), False, spell
            return (0.0, 0.0), False, spell
        # -------- spells at range
        close_danger = dist < foe_reach + 40 and foe.action_kind == "weapon"
        if not close_danger and not hesitate:
            if me.spell_ready[1] and dist < 185 and (foe.guarding or dist > 90) \
                    and self._roll(p["spell_use"] * (0.9 if foe.guarding else 0.3)):
                spell[1] = True
                self.plan = "glyph"
                vx, vy = self._foe_velocity()
                lead = 0.7                       # most of the rune's visible delay
                self.aim_override = (foe.x + vx * lead, foe.y + vy * lead)
                return (0.0, 0.0), False, spell
            if me.spell_ready[0] and dist > 90 and los and self._roll(p["spell_use"] * 0.5):
                spell[0] = True
                self.plan = "bolt"
                return (0.0, 0.0), False, spell
        # -------- spacing by equipment range
        spell_mode = p["spell_use"] > 0.8 and (me.spell_ready[0] or me.spell_ready[1])
        if spell_mode:
            target_d = p["spell_range"]
        elif reach > foe_reach + 6:
            # longer reach: hold the band between the foe's reach and ours
            target_d = (reach + foe_reach) / 2 + 10
        elif foe_reach > reach + 6:
            # shorter reach: wait just outside the foe's reach (bait), enter after patience
            target_d = foe_reach + 12
        else:
            target_d = reach * p["range_mult"] + 8
        waiting_edge = foe_reach > reach + 6 and not spell_mode
        if waiting_edge and abs(dist - target_d) < 18:
            if self.edge_since is None:
                self.edge_since = self.t
        elif not waiting_edge:
            self.edge_since = None
        if not los:
            move = self._steer(view, me, foe.x, foe.y)
            self.plan = "path"
        elif dist > target_d + 14:
            move = (ux, uy) if not view.pillars else self._steer(view, me, foe.x, foe.y)
            self.plan = "approach"
        elif dist < target_d - 12:
            move = (-ux, -uy)
            self.plan = "back off"
        else:
            r = self.rng.random()
            if r < p["strafe_rate"]:
                move = (-uy * self.strafe * 0.6, ux * self.strafe * 0.6)
                self.plan = "side-step"
            elif r < p["strafe_rate"] + 0.3:
                k = 0.5 if self.rng.random() < 0.5 else -0.5
                move = (ux * k, uy * k)                  # in/out footsie along the line
                self.plan = "footsie"
            else:
                move = (0.0, 0.0)
                self.plan = "hold"
        # -------- shorter reach: forcing entry after patience runs out
        if waiting_edge and self.edge_since is not None \
                and self.t - self.edge_since > p["patience"] and not hesitate:
            if foe.action_kind is None and me.dash_ready and self._roll(p["aggression"]):
                self.edge_since = None
                self.plan = "dash in"
                return (ux, uy), False, spell
        # -------- guard stance near the foe's reach (defensive personalities)
        if (dist < foe_reach + 16 and me.guard_meter > 50 and foe.action_kind is None
                and self._roll(p["guard_skill"] * 0.25)):
            self.plan = "stance"
            self.stance = True
            return (0.0, 0.0), False, spell
        self.stance = False
        # -------- commit an attack only when the target is really in reach
        in_reach = dist < reach + 4
        if in_reach and not hesitate:
            chance = p["aggression"] * (0.6 if foe.guarding else 1.0)
            if heavy and foe_reach < reach:
                chance *= 1.2 if dist > foe_reach + 4 else 0.7     # prefer swinging at range
            if self._roll(min(1.0, chance)):
                attack = True
                self.combo_left = (p["combo"] - 1) if not heavy else 0
                move = (0.0, 0.0)
                self.plan = "attack"
        return move, attack, spell
