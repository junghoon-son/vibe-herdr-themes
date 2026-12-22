"""Herdr Desktop (`herdr-app`) & Herdr TUI (`herdr`) theme + layout application, live reload, and export/import."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.toml_document import TOMLDocument

from vibe_herdr.backgrounds import cached_background_image, ensure_background_image
from vibe_herdr.models import (
    DEFAULT_PALETTE,
    HERDR_BASE_THEMES,
    THEME_TOKENS,
    HerdrTheme,
    ensure_contrast,
    normalize_color,
    readable_fg_for,
    slugify,
)

VIBE_LAYOUT_NAME = "vibe"
# Mods earlier versions installed and no longer use: folder name -> a marker that proves the
# folder still holds our mod. They are deleted on the next apply.
RETIRED_MODS = {
    "vibe-fx": "class VibeFx extends View",
    "vibe-flight": "class VibeFlight extends View",
}

VIBE_PANE_MOD_NAME = "vibe-pane"

VIBE_PANE_MOD_JSON = '{ "place": "none", "title": "Vibe pane header" }\n'

# Pane header that also marks the focused pane with a glow. It shows the same facts as
# Herdr's own `sheet-pane` header (program, name, folder, branch, agent status, pane buttons)
# and reuses the shipped pane icons.
VIBE_PANE_MAIN_JS = """import { View, div, svg, image, PathBuilder, Background } from "gpui-kit";
import { h_flex } from "gpui-base";
import { panes, props, run, settings, theme, home } from "herdr";

const RECT = PathBuilder.fill().move_to("0%", "0%").line_to("100%", "0%").line_to("100%", "100%").line_to("0%", "100%").close().build();
const fade = (angle, from, to) =>
  globalThis.window.paint_path(RECT, Background.linear_gradient(angle, from, to)).absolute().top(0).left(0).size_full();

function tilde(cwd) {
  if (!cwd) return "";
  const h = home();
  if (cwd === h) return "~";
  return cwd.startsWith(h + "/") ? "~" + cwd.slice(h.length) : cwd;
}

// Readable header colours on top of a full-screen program's own background.
function inkOn(t, background) {
  const lin = [1, 3, 5].map((i) => {
    const c = parseInt(background.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  const lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  const fg = lum > 0.179 ? "#000000" : "#ffffff";
  return { ...t, foreground: fg, muted: fg, dim: fg + "c4", hover: fg + "20", accent: fg, working: fg, blocked: fg, done: fg };
}

export default class VibePane extends View {
  init() { this.hovered = false; this.width = 0; }

  button(t, id, icon, command, args) {
    return div()
      .id(id)
      .p(3)
      .rounded(4)
      .text_color(t.dim)
      .hover((s) => s.bg(t.hover).text_color(t.foreground))
      .on_click((_e, cx) => { cx.stop_propagation(); run(command, args); })
      .child(svg(`mods/pane/${icon}.svg`).size(14));
  }

  // The glow hugs the pane's outer edge (top, or bottom when the header sits there).
  focusGlow(t, style, atBottom) {
    const a = t.accent;
    const inward = atBottom ? 0 : 180;
    const onEdge = (el) => (atBottom ? el.bottom(0) : el.top(0));
    const layer = () => div().absolute().top(0).left(0).size_full();
    const haze = (alpha) => layer().child(fade(inward, a + alpha, a + "00"));
    const rail = () => onEdge(div().absolute().left(0).w("100%").h(2).bg(a));

    if (style === "pulse") {
      return layer().child(haze("70")).child(rail()).loop("opacity", { from: 0.28, to: 1, period: 2600 });
    }
    if (style === "sweep") {
      // the reported width is in window pixels; the sweep is drawn in pixels at zoom 1
      const len = 260, width = Math.max((this.width || 900) / (Number(settings().zoom) || 1), len);
      return layer().overflow_hidden()
        .child(haze("3a"))
        .child(onEdge(div().absolute().left(0).w("100%").h(1).bg(a + "66")))
        .child(
          onEdge(h_flex().absolute().h(3).w(len))
            .child(div().relative().flex_1().h_full().child(fade(90, a + "00", a)))
            .child(div().relative().flex_1().h_full().child(fade(90, a, a + "00")))
            .loop("left", { from: -len * 0.4, to: width - len * 0.6, period: 4400, easing: "ease-in-out" })
        );
    }
    if (style === "shimmer") {
      const bands = [[a, 1500], [t.ansi4 || a, 1900], [t.ansi6 || a, 2300], [t.ansi5 || a, 1700], [t.ansi3 || a, 2100]];
      return layer()
        .child(haze("4c"))
        .child(
          onEdge(h_flex().absolute().left(0).w("100%").h(2)).children(
            bands.map(([col, period]) => div().flex_1().h_full().bg(col).loop("opacity", { from: 0.25, to: 1, period }))
          )
        );
    }
    return layer().child(haze("5c")).child(rail());
  }

  render() {
    const pr = props() || {};
    const pane = pr.pane;
    const all = panes();
    const p = all.find((x) => x.pane === pane);
    if (!p) return div();

    const base = theme();
    const background = p.program_background;
    const t = background ? inkOn(base, background) : base;
    const prog = p.program || {};
    const title = p.title && p.title !== p.terminal && !/^t\\d+$/.test(p.title) ? p.title : null;
    const label = p.name || ((prog.agent || prog.shell) ? prog.name : null) || title || prog.name || "terminal";
    const where = p.branch ? `${tilde(p.cwd)} · ${p.branch}` : tilde(p.cwd);
    const tint = p.focused ? t.foreground : t.dim;
    const pic = !prog.icon ? null
      : prog.tint ? svg(prog.icon).size(14).flex_none().text_color(tint)
      : image(prog.icon).w(14).h(14).flex_none();
    const siblings = all.filter((o) => o.tab === p.tab).length;

    const row = h_flex()
      .relative()
      .size_full()
      .px(14)
      .gap(8)
      .items_center()
      .text_size(12.5)
      .when(Boolean(pic), (el) => el.child(div().flex_none().opacity(p.focused || background ? 1 : 0.6).child(pic)))
      .child(div().flex_none().truncate().max_w(260).font_medium().text_color(p.focused ? t.foreground : t.muted).child(label))
      .when(p.zoomed, (el) => el.child(
        h_flex().id(`vp-zoomed-${pane}`).flex_none().h(20).px(7).gap(5).items_center().rounded(6)
          .bg(t.accent + "24").text_size(11).font_medium().text_color(t.accent).cursor_pointer()
          .hover((s) => s.bg(t.accent + "38")).tooltip("Show all panes")
          .on_click((_e, cx) => { cx.stop_propagation(); run("pane.zoom", { pane }); })
          .child(svg("mods/pane/unzoom.svg").size(12))
          .child(`Zoomed · ${siblings} panes`)))
      .child(div().flex_1().truncate().text_color(t.dim).child(where))
      .when(p.status === "working", (el) => el.child(svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(t.working).spin(900)))
      .when(p.status === "blocked", (el) => el.child(
        div().flex_none().px(6).h(18).flex().items_center().rounded(5).bg(t.blocked + "26")
          .text_size(10.5).font_semibold().text_color(t.blocked).child("Needs you")))
      .when(p.status === "done", (el) => el.child(div().size(7).flex_none().rounded(4).bg(t.done)))
      .when(this.hovered, (el) => el
        .child(this.button(t, `vp-r-${pane}`, "split-right", "pane.split", { direction: "right", pane }))
        .child(this.button(t, `vp-d-${pane}`, "split-down", "pane.split", { direction: "down", pane }))
        .child(this.button(t, `vp-z-${pane}`, p.zoomed ? "unzoom" : "zoom", "pane.zoom", { pane }))
        .child(this.button(t, `vp-x-${pane}`, "close", "pane.close", { pane })));

    return div()
      .id(`vibe-pane-${pane}`)
      .relative()
      .size_full()
      .when(!background, (el) => el.bg(t.background))
      .on_size_change((size, cx) => {
        if (Math.abs(size.width - this.width) > 1) { this.width = size.width; cx.notify(); }
      })
      .on_hover((hovered, cx) => { this.hovered = hovered; cx.notify(); })
      .on_click(() => run("pane.focus", { pane }))
      .when(p.focused, (el) => el.child(this.focusGlow(base, pr.focus || "glow", pr.pos === "bottom")))
      .child(row);
  }
}
"""


VIBE_HIVE_MOD_NAME = "vibe-hive"
VIBE_SCENE_BLOCK_ID = "vibe-scene"
# Above the terminals the card has a fixed height (the block adds the pane gap below it);
# in the sidebar it takes the Agents list's place and shares the height with Spaces by weight.
VIBE_SCENE_HEIGHTS = {"regular": 116, "large": 164}
VIBE_SCENE_SIDE_BACKING = 0.82  # the scene's own fill in a see-through sidebar
VIBE_SCENE_WEIGHTS = {"regular": 1.0, "large": 1.7}

VIBE_HIVE_MOD_JSON = '{ "place": "none", "title": "Vibe hive" }\n'

# A flat, top-down honeycomb of hexagon tiles, one per repo that has agents, that shows where
# work is going on. An agent belongs to the repo its live folder is in: the folder Herdr
# reports for its pane now, as its sidebar uses, not the one its terminal started in. Git
# names the repo; a folder that is no repo goes by its own name, and an agent in the home
# folder goes on an "Unknown" tile. Nothing about anyone's repos is configured or stored.
#
# A tile with work in progress lights up inside a bright continuous outline that pulses while
# a soft halo breathes around it, with small particles flying in towards it and a count when
# more than one agent is working there; a blocked agent's tile takes the "blocked" colour;
# tiles with nothing going on fade back. Only work is marked: which pane has the keyboard
# changes nothing here. The pulse and fade are Herdr's native opacity loop and transition; a particle is handed a new target a
# few times a second and Herdr slides it there. One timer steps the particles while work is
# in progress, another checks every two seconds that what is drawn still matches the agents.
VIBE_HIVE_MAIN_JS = """import { View, div, PathBuilder } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { agents, exec, home, panes, props, run, settings, spaces, terminals, theme, window } from "herdr";

const W3 = Math.sqrt(3);
const TICK_MS = 280;
const LAP = 6;   // ticks in a particle's round: armed, three in flight, fading, at rest
// A flat-top hexagon of radius r is 2r wide and sqrt(3)*r tall: wide enough for a name.
// Its outline is built once in percent of that box, so it scales with the div.
const CORNERS = [0, 1, 2, 3, 4, 5].map((i) => [Math.cos((i * Math.PI) / 3), Math.sin((i * Math.PI) / 3)]);
const HEX_PTS = CORNERS.map(([x, y]) => [`${(50 + 50 * x).toFixed(3)}%`, `${(50 + (100 * y) / W3).toFixed(3)}%`]);
const HEX_FILL = PathBuilder.fill().add_polygon(HEX_PTS, true).build();
const HEX_LINE = PathBuilder.stroke(1.5).add_polygon(HEX_PTS, true).build();
const HEX_RING = PathBuilder.stroke(2.6).add_polygon(HEX_PTS, true).build();
// Herdr has no blur, so a glow is the same outline drawn several times: wider and fainter
// each time, which adds up to a soft falloff either side of the line.
// Many thin steps, so the falloff reads as one soft edge and not as rings.
const HEX_GLOW = [[4, "26"], [7, "22"], [10, "1e"], [14, "1a"], [18, "17"], [22, "14"], [27, "12"], [32, "10"], [37, "0e"], [43, "0c"], [49, "0a"]]
  .map(([width, alpha]) => [PathBuilder.stroke(width).add_polygon(HEX_PTS, true).build(), alpha]);
const glow = (el, color) => HEX_GLOW.reduce((box, [path, alpha]) => box.child(paint(path, color + alpha)), el);
const paint = (path, color) => globalThis.window.paint_path(path, color).absolute().top(0).left(0).size_full();
const hexBox = (x, y, r) => div().absolute().left(x - r).top(y - (W3 * r) / 2).w(2 * r).h(W3 * r);
const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; };

const chance = (key) => (hash(key) % 10007) / 10007;   // a steady 0..1 for a key

// A colour brought part of the way to white, for an outline that stands off its own tile.
function lighten(color, by) {
  const n = parseInt(color.slice(1, 7), 16);
  const up = (v) => Math.round(v + (255 - v) * by).toString(16).padStart(2, "0");
  return "#" + up(n >> 16) + up((n >> 8) & 255) + up(n & 255);
}

// A repo's name from what `git rev-parse --git-common-dir` says: the folder holding .git
// (also for a linked worktree, which shares it), or a bare repo's own name.
function repoName(common) {
  const parts = common.replace(/\\/+$/, "").split("/");
  const last = parts.pop();
  if (last === ".git" || last === ".bare") return parts.pop() || null;
  return (last || "").replace(/\\.git$/, "") || null;
}

// A tile shows its repo's full name on up to three lines. Breaks fall at spaces and after
// hyphens or underscores, and lines are filled no wider than the longest single piece.
function nameLines(name) {
  const tokens = name.replace(/([-_])/g, "$1\\u0000").split(/[\\u0000\\s]+/).filter(Boolean);
  const glue = (a, b) => (/[-_]$/.test(a) ? a + b : `${a} ${b}`);
  if (tokens.length < 2) return [name];
  const widest = Math.max(...tokens.map((x) => x.length), Math.ceil(name.length / 3));
  const lines = [];
  for (const tok of tokens) {
    const last = lines.length - 1;
    if (last >= 0 && glue(lines[last], tok).length <= widest) lines[last] = glue(lines[last], tok);
    else lines.push(tok);
  }
  while (lines.length > 3) lines.splice(lines.length - 2, 2, glue(lines[lines.length - 2], lines[lines.length - 1]));
  return lines;
}

// What to call a folder until git has answered, or when it is not a repo: the folder under
// the first directory in the home folder (~/Projects/<name>/...), or the folder itself
// outside home. Home and its top-level folders have no name of their own.
function repoOf(cwd) {
  const h = home();
  if (!cwd || cwd === h) return null;
  const inHome = cwd.startsWith(h + "/");
  const parts = (inHome ? cwd.slice(h.length) : cwd).split("/").filter(Boolean);
  if (!parts.length || (inHome && parts.length < 2)) return null;
  return inHome ? parts[1] : parts[parts.length - 1];
}

// Where n tiles go: columns of `rows` tiles, every other column dropped half a tile, which
// is what interlocks flat-top hexagons. One row makes a zigzag strip; more are used only
// when that lets the tiles be bigger (a narrow sidebar slot).
function honeycomb(n, boxW, boxH, cap) {
  let best = null;
  for (let rows = 1; rows <= Math.min(n, 6); rows++) {
    const cols = Math.ceil(n / rows), stagger = cols > 1 ? 0.5 : 0;
    const r = Math.min(boxW / (1.5 * (cols - 1) + 2), boxH / (W3 * (rows + stagger)), cap);
    if (!best || r > best.r * 1.04) best = { rows, cols, r, stagger };
  }
  const { rows, cols, r, stagger } = best;
  const w = (1.5 * (cols - 1) + 2) * r, h = W3 * (rows + stagger) * r, spots = [];
  for (let i = 0; i < n; i++) {
    const col = Math.floor(i / rows), row = i % rows;
    spots.push({ x: r + 1.5 * r * col, y: (W3 * r) / 2 + W3 * r * (row + (col % 2) * stagger) });
  }
  return { r, w, h, spots };
}

export default class VibeHive extends View {
  init(_props, cx) {
    this.size = { width: 1200, height: 116 };
    this.rows = [];
    this.seen = "";
    this.git = new Map();   // folder -> repo name from git, null if it is no repo, undefined while asking
    this.tick = 0;
    this.busy = false;
    // Particles move a step at a time, and only while some repo has work in progress.
    cx.timer.every(TICK_MS, (cx) => {
      if (!this.busy || window()?.visible === false) return;
      this.tick++;
      cx.notify();
    });
    // Herdr redraws a mod when its live data changes, but a change can slip through. A slow
    // check catches that: it redraws only when the agents, their statuses or their folders
    // really are different from what is on screen.
    cx.timer.every(2000, (cx) => {
      if (window()?.visible === false) return;
      if (this.snapshot() !== this.seen) cx.notify();
    });
  }

  // Each agent's live folder. Herdr knows it for a pane; failing that the agent's space says
  // where it is; only then the folder its terminal started in, which goes stale as soon as
  // the shell moves on.
  folders() {
    const byPane = new Map(panes().map((x) => [x.pane, x.cwd]));
    const bySpace = new Map(spaces().map((s) => {
      const tabs = new Set(s.tabs.map((tab) => tab.id));
      return [s.id, panes().find((x) => tabs.has(x.tab) && x.cwd)?.cwd || s.folder || ""];
    }));
    const started = new Map(terminals().map((x) => [x.address, x.cwd]));
    return new Map(agents().map((a) => [a.address, byPane.get(a.pane) || bySpace.get(a.space) || started.get(a.address) || ""]));
  }

  // The machine each agent's space lives on (null: this computer), so git is asked there.
  machines() {
    const bySpace = new Map(spaces().map((s) => [s.id, s.machine || null]));
    return new Map(agents().map((a) => [a.address, bySpace.get(a.space) || null]));
  }

  snapshot() {
    const cwd = this.folders();
    return agents().map((a) => `${a.address}:${a.status}:${cwd.get(a.address)}`).join(",");
  }

  // The repo a folder is in. Git is asked once per folder; until it answers, and for a
  // folder that is no repo, the folder's own name stands in.
  repoFor(cwd, on, cx) {
    if (!cwd) return null;
    const key = `${on || ""}:${cwd}`;
    if (!this.git.has(key)) {
      this.git.set(key, undefined);
      cx.spawn(async (cx) => {
        let name = null;
        try {
          const r = await exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd, on, timeout: 5000 });
          if (r.code === 0) name = repoName(r.stdout.trim());
        } catch (_e) { /* no git, or the folder is gone */ }
        this.git.set(key, name);
        cx.notify();
      });
    }
    return this.git.get(key) || repoOf(cwd);
  }

  // One group per repo that has agents, in name order, then Unknown if anyone is in no repo.
  groups(t, cx) {
    const cwdOf = this.folders(), onOf = this.machines();
    const byRepo = new Map();
    const unknown = { key: "unknown", name: "Unknown", agents: [] };
    this.rows = [];   // one per agent: which repo it is in and which tile that makes it
    for (const a of agents()) {
      const repo = this.repoFor(cwdOf.get(a.address), onOf.get(a.address), cx);
      if (repo && !byRepo.has(repo)) byRepo.set(repo, { key: `r-${repo}`, name: repo, agents: [] });
      const g = repo ? byRepo.get(repo) : unknown;
      g.agents.push(a);
      // With no repo folder to go on, the list names the agent's space instead
      this.rows.push({ a, g, repo: repo || a.space_name || "no repo" });
    }
    const list = [...byRepo.values()].sort((x, y) => x.name.localeCompare(y.name));
    // A repo keeps its colour whatever else comes and goes: it is picked by the name's hash
    const palette = [t.ansi4, t.ansi6, t.ansi5, t.ansi3, t.ansi2, t.ansi1, t.accent, t.ansi12, t.ansi14];
    list.forEach((g) => { g.color = palette[hash(g.name) % palette.length] || t.accent; });
    unknown.color = t.unknown || t.dim;
    const all = unknown.agents.length ? [...list, unknown] : list;
    for (const g of all) {
      g.working = g.agents.filter((a) => a.status === "working");
      g.blocked = g.agents.filter((a) => a.status === "blocked");
      g.done = g.agents.filter((a) => a.status === "done");
    }
    return all;
  }

  render(cx) {
    const t = theme();
    const p = props() || {};
    // Herdr reports the block's size in window pixels; everything drawn here is in pixels
    // at zoom 1, so at any other zoom the two differ by that factor.
    const zoom = Number(settings().zoom) || 1;
    const w = Math.max(140, this.size.width / zoom - (p.ml || 0) - (p.mr || 0));
    const h = Math.max(24, this.size.height / zoom - (p.mb || 0));
    const groups = this.groups(t, cx);
    this.seen = this.snapshot();
    this.busy = groups.some((g) => g.working.length);
    // A wide card (above the terminals) puts the agent list on the left and the honeycomb
    // beside it; a tall one (in the sidebar) stacks summary, honeycomb and the list.
    const tall = h > w * 0.75, pad = 10, head = tall ? 34 : 0, listW = 250;

    const layers = [];
    let listTop = head + 8, used = listW + 20;
    if (groups.length) {
      const boxW = tall ? w - pad * 2 : Math.max(120, w - listW - 60);
      const boxH = tall ? Math.max(60, (h - head) * 0.56) : h - 16;
      const fit = honeycomb(groups.length, boxW, boxH, tall ? 44 : 60);
      const r = fit.r, R = r * 0.94;
      const x0 = tall ? (w - fit.w) / 2 : listW + 36, y0 = tall ? head + 4 : (h - fit.h) / 2;
      listTop = y0 + fit.h + 12;
      used = x0 + fit.w + 18;
      const layer = () => div().absolute().top(0).left(0).size_full();
      // Highlights and particles are drawn over every tile, whichever repo they belong to.
      // The count and the click target go over those again.
      const marks = [], sparks = [], tops = [];
      // Where a particle may start: inside the card, clear of the agent list.
      const field = tall ? { l: 4, r: w - 4, t: head, b: y0 + fit.h + 8 } : { l: listW + 12, r: Math.min(w, used) - 4, t: 4, b: h - 4 };
      // one text size for every tile: the largest that fits the longest name
      for (const g of groups) g.text = nameLines(g.name);
      const inner = 2 * R * 0.84;
      const fs = Math.max(7, Math.min(13, ...groups.map((g) =>
        Math.min(inner / (Math.max(...g.text.map((x) => x.length)) * 0.6), (W3 * R * 0.8) / g.text.length - 2))));

      groups.forEach((g, i) => {
        const x = x0 + fit.spots[i].x, y = y0 + fit.spots[i].y;
        const hot = g.working.length > 0, stuck = g.blocked.length > 0, col = stuck && !hot ? t.blocked : g.color;
        const text = g.text;
        // The tile fades back when nothing is going on in its repo, and comes up again when
        // work starts.
        layers.push(layer().id(`hv-tile-${g.key}`)
          .opacity(hot || stuck ? 1 : g.done.length ? 0.72 : 0.5)
          .transition("opacity", { duration: 900 })
          .child(hexBox(x, y, R).child(paint(HEX_FILL, col + (hot || stuck ? "e6" : "4d"))).child(paint(HEX_LINE, col + (hot || stuck ? "ff" : "c0"))))
          .child(v_flex().absolute().left(x - inner / 2).top(y - (text.length * (fs + 2)) / 2).w(inner).items_center()
            .text_size(fs).line_height(`${fs + 2}px`).font_semibold().text_color(hot || stuck ? t.background : t.foreground)
            .children(text.map((line) => div().max_w(inner).truncate().child(line)))));
        // The highlight: a bright continuous outline that pulses on a repo with work in
        // progress (faster, in the blocked colour, when an agent needs you) while a soft halo
        // breathes out and back around it.
        if (hot || stuck) {
          const period = hot ? 1800 : 1100, a = R * 1.04, b = R * 1.2;
          // a glow that is always there, hugging the tile
          marks.push(glow(hexBox(x, y, R * 1.03).id(`hv-glow-${g.key}`), col)
            .loop("opacity", { from: 1, to: 0.6, period }));
          // the halo grows and shrinks about the tile's centre: a box of its largest size
          // holds it in the middle while its own width and height swing
          marks.push(hexBox(x, y, b).flex().items_center().justify_center()
            .child(glow(div().id(`hv-halo-${g.key}`).relative().flex_none().w(2 * a).h(W3 * a), lighten(col, 0.25))
              .loop("width", { from: 2 * a, to: 2 * b, period }).loop("height", { from: W3 * a, to: W3 * b, period })
              .loop("opacity", { from: 1, to: 0.25, period })));
          marks.push(hexBox(x, y, R * 1.05).id(`hv-select-${g.key}`).child(paint(HEX_RING, lighten(col, 0.7)))
            .loop("opacity", { from: 1, to: 0.6, period }));
        }
        // Particles fly in towards a repo while agents work on it: each starts somewhere
        // around the tile, is handed a point on the tile's edge as its target, and fades as
        // it gets there. A fainter dot follows a beat behind as its tail.
        if (hot) {
          const count = Math.min(32, 18 + 5 * (g.working.length - 1));
          for (let j = 0; j < count; j++) {
            const id = `${g.key}/${j}`, step = this.tick + (hash(id) % LAP), phase = step % LAP, lap = Math.floor(step / LAP);
            // the first of a few steady guesses that starts inside the card and off the
            // other tiles' names
            let angle = 0, far = 0;
            for (let k = 0; k < 12; k++) {
              angle = chance(`${id}/${lap}/a${k}`) * Math.PI * 2;
              far = (1.6 + 1.5 * chance(`${id}/${lap}/d${k}`)) * r;
              const sx = x + Math.cos(angle) * far - x0, sy = y + Math.sin(angle) * far - y0;
              const inside = sx + x0 > field.l && sx + x0 < field.r && sy + y0 > field.t && sy + y0 < field.b;
              if (inside && !fit.spots.some((o) => Math.hypot(o.x - sx, o.y - sy) < 0.72 * r)) break;
            }
            const near = 0.92 * r, flying = phase >= 1 && phase <= 3, arrived = phase >= 4, at = flying || arrived ? near : far;
            const size = 2.4 + 2.8 * chance(`${id}/s`), ms = flying ? 3 * TICK_MS - 60 : 16;
            const dot = (tail) => {
              const d = tail ? size * 0.62 : size, delay = tail && flying ? 90 : 0;
              return div().id(`hv-dot-${g.key}-${j}${tail ? "t" : ""}`).absolute()
                .left(x + Math.cos(angle) * at - d / 2).top(y + Math.sin(angle) * at - d / 2).size(d).rounded(d / 2)
                .bg(j % 3 ? lighten(col, 0.3) : t.foreground)
                .opacity(flying ? (tail ? 0.5 : 0.95) : 0)
                .transition("left", { duration: ms, delay, easing: "ease-in" })
                .transition("top", { duration: ms, delay, easing: "ease-in" })
                .transition("opacity", { duration: flying ? 220 : arrived ? 200 : 16, delay });
            };
            sparks.push(dot(true), dot(false));
          }
        }
        if (g.working.length > 1)   // more than one agent at work here
          tops.push(div().absolute().left(x + R * 0.5).top(y - (W3 * R) / 2 - 4).h(15).px(5).flex().items_center().rounded(8)
            .bg(t.working).text_size(9.5).font_semibold().text_color(t.background).child(String(g.working.length)));
        const tally = ["working", "blocked", "done", "idle"].map((st) => [g.agents.filter((a) => a.status === st).length, st])
          .filter(([n]) => n).map(([n, st]) => `${n} ${st === "blocked" ? "needs you" : st}`).join(", ");
        const inside = [...new Set(this.rows.filter((row) => row.g === g).map((row) => row.repo))].join(", ");
        const first = g.working[0] || g.blocked[0] || g.agents[0];
        tops.push(hexBox(x, y, R).id(`hv-hit-${g.key}`).tooltip(g.key === "unknown" ? `No repo · ${tally} · ${inside}` : `${g.name} · ${tally}`)
          .cursor_pointer().on_click(() => run("agent.focus", { terminal: first.address })));
      });
      layers.push(...marks, ...sparks, ...tops);
    }
    const working = groups.reduce((n, g) => n + g.working.length, 0);
    const blocked = groups.reduce((n, g) => n + g.blocked.length, 0);

    // Who is working where: one line per agent, naming its repo. Above the terminals the
    // card lists the agents in progress beside the honeycomb; in the sidebar, where it stands
    // in for the Agents list, it lists every agent under it.
    const chip = (n, color, text) =>
      h_flex().flex_none().gap(6).items_center().child(div().size(6).rounded(3).bg(color)).child(div().text_color(t.muted).child(`${n} ${text}`));
    const rank = { working: 0, blocked: 1, done: 2, idle: 3 };
    const word = { working: "working", blocked: "needs you", done: "done", idle: "idle" };
    const tint = { working: t.working, blocked: t.blocked, done: t.done, idle: t.idle || t.dim };
    const everyone = [...this.rows].sort((x, y) => (rank[x.a.status] ?? 9) - (rank[y.a.status] ?? 9) || (y.a.seq || 0) - (x.a.seq || 0));
    const agentLine = (row, width) =>
      h_flex().id(`hv-agent-${row.a.address}`).w(width).h(18).px(4).gap(7).items_center().rounded(5).text_size(11.5).cursor_pointer()
        .hover((st) => st.bg(t.hover)).on_click(() => run("agent.focus", { terminal: row.a.address }))
        .child(div().flex_none().size(6).rounded(3).bg(tint[row.a.status] || t.dim))
        .child(div().flex_1().truncate().text_color(row.a.status === "idle" ? t.muted : t.foreground).child(row.repo))
        .child(div().flex_none().text_color(t.dim).text_size(10.5).child(word[row.a.status] || ""));
    const summary = h_flex().h(20).px(4).gap(12).items_center().text_size(11.5)
      .when(working > 0, (el) => el.child(chip(working, t.working, "working")))
      .when(blocked > 0, (el) => el.child(chip(blocked, t.blocked, blocked === 1 ? "needs you" : "need you")))
      .when(!working && !blocked, (el) => el.child(div().text_color(t.dim).child(groups.length ? "agents idle" : "no agents")));

    let readout;
    if (tall) {
      readout = summary.absolute().left(pad - 4).top(6).w(w - pad * 2);
      const room = Math.max(0, Math.floor((h - listTop - 6) / 19)), width = w - pad * 2;
      everyone.slice(0, room).forEach((row, i) => layers.push(agentLine(row, width).absolute().left(pad).top(listTop + i * 19)));
    } else {
      const busy = everyone.filter((x) => x.a.status === "working" || x.a.status === "blocked");
      const room = Math.max(0, Math.floor((h - 34) / 19));
      const shown = busy.length > room ? busy.slice(0, Math.max(0, room - 1)) : busy;
      readout = v_flex().absolute().left(10).top(7).w(listW)
        .child(summary)
        .children(shown.map((row) => agentLine(row, listW)))
        .when(shown.length < busy.length, (el) => el.child(div().px(4).h(18).text_size(10.5).text_color(t.dim).child(`+${busy.length - shown.length} more`)));
    }

    return div()
      .id("root")
      .size_full()
      .pl(p.ml || 0)
      .pr(p.mr || 0)
      .pb(p.mb || 0)
      .on_size_change((size, cx) => {
        if (Math.abs(size.width - this.size.width) > 1 || Math.abs(size.height - this.size.height) > 1) {
          this.size = size;
          cx.notify();
        }
      })
      .child(
        div()
          .relative()
          .h_full()
          .w(tall ? w : Math.min(w, used))   // above the terminals the card is only as wide as what is on it
          .overflow_hidden()
          .rounded(p.radius || 0)
          .when(Boolean(p.fill), (el) => el.bg(p.fill))
          .when((p.border || 0) > 0, (el) => el.border(p.border).border_color(t.border))
          .children(layers)
          .child(readout)
      );
  }
}
"""


def ensure_vibe_hive_mod(app_home: Path) -> Path:
    """Install/update the `vibe-hive` mod that draws the hexagon scene."""
    mod_dir = app_home / "mods" / VIBE_HIVE_MOD_NAME
    for name, content in (("mod.json", VIBE_HIVE_MOD_JSON), ("main.js", VIBE_HIVE_MAIN_JS)):
        target = mod_dir / name
        if not target.exists() or target.read_text(encoding="utf-8") != content:
            _atomic_write_text(target, content)
    return mod_dir


def ensure_vibe_pane_mod(app_home: Path) -> Path:
    """Install/update the `vibe-pane` header mod that draws the focused-pane glow."""
    mod_dir = app_home / "mods" / VIBE_PANE_MOD_NAME
    for name, content in (("mod.json", VIBE_PANE_MOD_JSON), ("main.js", VIBE_PANE_MAIN_JS)):
        target = mod_dir / name
        if not target.exists() or target.read_text(encoding="utf-8") != content:
            _atomic_write_text(target, content)
    return mod_dir


def remove_retired_mods(app_home: Path) -> list[str]:
    """Delete mods an earlier version installed. Returns the names removed.

    Only a folder that still holds our own mod is touched.
    """
    removed: list[str] = []
    for name, marker in RETIRED_MODS.items():
        mod_dir = app_home / "mods" / name
        main_js = mod_dir / "main.js"
        try:
            if main_js.is_file() and marker in main_js.read_text(encoding="utf-8"):
                shutil.rmtree(mod_dir)
                removed.append(name)
        except OSError:
            continue
    return removed


def get_herdr_config_path(override: Path | str | None = None) -> Path:
    """Resolve the active Herdr TUI config.toml path."""
    if override is not None:
        return Path(override).expanduser()
    env_path = os.environ.get("HERDR_CONFIG_PATH")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".config" / "herdr" / "config.toml"


def get_herdr_app_home(override: Path | str | None = None) -> Path:
    """Resolve the Herdr Desktop (`herdr-app`) configuration directory."""
    if override is not None:
        return Path(override).expanduser()
    env_home = os.environ.get("HERDR_APP_HOME")
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".config" / "herdr-app"


def has_herdr_app(app_home: Path | None = None) -> bool:
    """Return True if Herdr Desktop (`herdr-app`) is installed or configured."""
    home = get_herdr_app_home(app_home)
    return home.is_dir() or shutil.which("herdr-app") is not None


def herdr_app_theme_slug(theme: HerdrTheme) -> str:
    """Stable theme filename stem inside `~/.config/herdr-app/themes/`."""
    return f"vibe-{slugify(theme.name)}"


@dataclass
class ReloadResult:
    applied_to_file: bool
    reloaded_live: bool
    message: str


@dataclass
class OriginalThemeSnapshot:
    """Pre-vibe theme & layout snapshot for Herdr TUI and Herdr Desktop."""

    had_config: bool = False
    had_theme_section: bool = False
    theme_data: dict[str, Any] = field(default_factory=dict)
    # Herdr Desktop (`herdr-app/settings.json` + `shared.json`)
    had_app_settings: bool = False
    had_app_theme: bool = False
    app_theme: Any = None
    had_app_appearance: bool = False
    app_appearance: Any = None
    had_app_min_contrast: bool = False
    app_min_contrast: Any = None
    app_layout: str = "main"

    def to_dict(self) -> dict[str, Any]:
        return {
            "had_config": self.had_config,
            "had_theme_section": self.had_theme_section,
            "theme_data": self.theme_data,
            "had_app_settings": self.had_app_settings,
            "had_app_theme": self.had_app_theme,
            "app_theme": self.app_theme,
            "had_app_appearance": self.had_app_appearance,
            "app_appearance": self.app_appearance,
            "had_app_min_contrast": self.had_app_min_contrast,
            "app_min_contrast": self.app_min_contrast,
            "app_layout": self.app_layout,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OriginalThemeSnapshot:
        return cls(
            had_config=bool(data.get("had_config", False)),
            had_theme_section=bool(data.get("had_theme_section", False)),
            theme_data=dict(data.get("theme_data") or {}),
            had_app_settings=bool(data.get("had_app_settings", False)),
            had_app_theme=bool(data.get("had_app_theme", False)),
            app_theme=data.get("app_theme"),
            had_app_appearance=bool(data.get("had_app_appearance", False)),
            app_appearance=data.get("app_appearance"),
            had_app_min_contrast=bool(data.get("had_app_min_contrast", False)),
            app_min_contrast=data.get("app_min_contrast"),
            app_layout=str(data.get("app_layout") or "main"),
        )


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.vibe-", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load_toml_doc(path: Path) -> TOMLDocument:
    if not path.exists():
        return tomlkit.document()
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return tomlkit.document()
    return tomlkit.parse(raw)


def _load_json_dict(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


def _fallback_main_layout_template() -> dict[str, Any]:
    """Minimal faithful clone of Herdr Desktop's shipped `main.json` layout."""
    return {
        "id": "root",
        "type": "row",
        "title": "Vibe Theme",
        "preview": "mods/sheet-tabs/preview.svg",
        "titlebar": "none",
        "traffic_lights": [12, 16],
        "background": "chrome",
        "terminal_padding": [6, 18],
        "children": [
            {
                "id": "sidebar",
                "type": "column",
                "size": {"px": 268},
                "min": 44,
                "max": 480,
                "resizable": False,
                "children": [
                    {
                        "id": "sidebar-top",
                        "type": "block",
                        "size": {"px": 46},
                        "window_drag": True,
                        "content": {"mod": "sheet-side", "props": {"part": "top"}},
                    },
                    {
                        "id": "sidebar-lists",
                        "type": "column",
                        "divider": {
                            "width": 1,
                            "color": "border",
                            "hover": "accent",
                            "active": "accent",
                        },
                        "children": [
                            {
                                "id": "spaces",
                                "type": "block",
                                "size": {"weight": 1},
                                "min": 90,
                                "content": {
                                    "mod": "sheet-side",
                                    "props": {"part": "spaces"},
                                },
                            },
                            {
                                "id": "agents",
                                "type": "block",
                                "size": {"weight": 1},
                                "min": 90,
                                "content": {
                                    "mod": "sheet-side",
                                    "props": {"part": "agents"},
                                },
                            },
                        ],
                    },
                    {
                        "id": "sidebar-footer",
                        "type": "block",
                        "size": {"px": 32},
                        "content": {"mod": "sheet-side", "props": {"part": "foot"}},
                    },
                ],
            },
            {
                "id": "work",
                "type": "column",
                "resizable": False,
                "children": [
                    {
                        "id": "tabs",
                        "type": "block",
                        "size": {"px": 46},
                        "window_drag": True,
                        "content": {"mod": "sheet-tabs"},
                    },
                    {
                        "id": "work-body",
                        "type": "row",
                        "resizable": False,
                        "children": [
                            {
                                "id": "sheet-left-margin",
                                "type": "row",
                                "size": {"px": 8},
                                "hidden": True,
                                "children": [],
                            },
                            {
                                "id": "sheet",
                                "type": "row",
                                "background": "background",
                                "children": [
                                    {
                                        "id": "main",
                                        "type": "block",
                                        "background": "border",
                                        "content": {
                                            "tab": "active",
                                            "pane": {
                                                "gap": 1,
                                                "background": "background",
                                                "border": {
                                                    "width": 1,
                                                    "color": "background",
                                                },
                                                "focus": {
                                                    "width": 1,
                                                    "color": "accent",
                                                },
                                                "focus_lone": False,
                                                "veil": 0.15,
                                                "lone": True,
                                                "header": {
                                                    "content": {"mod": "sheet-pane"},
                                                    "program_background": True,
                                                    "height": 32,
                                                },
                                            },
                                        },
                                    },
                                    {
                                        "id": "panel",
                                        "type": "column",
                                        "hidden": True,
                                        "size": {"px": 368},
                                        "min": 280,
                                        "max": 900,
                                        "children": [
                                            {
                                                "id": "panel-body",
                                                "type": "stack",
                                                "active": "files",
                                                "children": [
                                                    {
                                                        "id": "files",
                                                        "type": "block",
                                                        "content": {
                                                            "mod": "files",
                                                            "props": {"bare": True},
                                                        },
                                                    },
                                                    {
                                                        "id": "changes",
                                                        "type": "block",
                                                        "content": {
                                                            "mod": "changes",
                                                            "props": {"bare": True},
                                                        },
                                                    },
                                                ],
                                            }
                                        ],
                                    },
                                ],
                            },
                            {
                                "id": "sheet-right-margin",
                                "type": "row",
                                "size": {"px": 8},
                                "children": [],
                            },
                        ],
                    },
                    {
                        "id": "work-bottom",
                        "type": "row",
                        "size": {"px": 8},
                        "children": [],
                    },
                ],
            },
        ],
    }


def _find_node(node: dict[str, Any], node_id: str) -> dict[str, Any] | None:
    if node.get("id") == node_id:
        return node
    for child in node.get("children") or []:
        if isinstance(child, dict):
            found = _find_node(child, node_id)
            if found is not None:
                return found
    return None


def _replace_node(node: dict[str, Any], node_id: str, replacement: dict[str, Any]) -> bool:
    """Swap the node with `node_id` for `replacement`, wherever it sits in the tree."""
    children = node.get("children")
    if not isinstance(children, list):
        return False
    for i, child in enumerate(children):
        if isinstance(child, dict) and child.get("id") == node_id:
            children[i] = replacement
            return True
        if isinstance(child, dict) and _replace_node(child, node_id, replacement):
            return True
    return False


def _hex_with_alpha(hex_color: str, opacity: float) -> str:
    norm = normalize_color(hex_color) or "#181825"
    alpha = max(0, min(255, int(round(opacity * 255))))
    return f"{norm}{alpha:02x}"


def build_herdr_app_layout_dict(
    theme: HerdrTheme,
    *,
    base_layout: dict[str, Any] | None = None,
    bg_image_rel: str | None = None,
    bg_placeholder: bool = False,
) -> dict[str, Any]:
    """Build a complete Herdr Desktop `layouts/vibe.json` applying panels and backgrounds.

    `bg_placeholder` stands in for artwork that is still rendering: the window gets the
    theme gradient and the same translucent sidebar the finished image will have.
    """
    doc = copy.deepcopy(base_layout) if isinstance(base_layout, dict) and base_layout else _fallback_main_layout_template()
    ls = theme.layout
    t = theme.tokens
    slug = herdr_app_theme_slug(theme)
    panel_bg = t["sidebar_bg"] if t["panel_bg"] == "reset" else t["panel_bg"]

    # Root metadata & theme binding
    doc["title"] = f"Vibe: {theme.name}"
    doc["theme"] = slug
    doc["terminal_padding"] = list(ls.terminal_padding)
    doc["terminal_opacity"] = ls.terminal_opacity

    # Keep non-layout-conflicting options (sidebar_button, space_marks, helpers), drop pane_gaps
    # so vibe's own pane_gap / radius / shadows / backgrounds always apply cleanly.
    if isinstance(doc.get("options"), dict):
        doc["options"].pop("pane_gaps", None)

    # Window background: rendered artwork > frosted glass > gradient > solid
    has_art = bool(bg_image_rel) or bg_placeholder
    if bg_image_rel:
        doc["background"] = {"image": bg_image_rel, "fit": "cover"}
        doc.pop("window_blur", None)
    elif ls.window_bg_type == "glass" and not bg_placeholder:
        doc["window_blur"] = True
        doc["background"] = _hex_with_alpha(t["sidebar_bg"], 0.62)
    elif ls.window_bg_type == "gradient" or bg_placeholder:
        c_from = ls.bg_gradient_from or t["sidebar_bg"]
        c_to = ls.bg_gradient_to or t["surface_dim"]
        doc["background"] = {
            "gradient": [c_from, c_to],
            "angle": ls.bg_gradient_angle,
        }
        doc.pop("window_blur", None)
    else:
        doc["background"] = "chrome"
        doc.pop("window_blur", None)

    # Sidebar sizing, background & left/right placement
    sidebar = _find_node(doc, "sidebar")
    work = _find_node(doc, "work")
    if sidebar is not None:
        sidebar["size"] = {"px": ls.sidebar_width}
        if ls.window_bg_type == "glass" and not has_art:
            sidebar["background"] = _hex_with_alpha(t["sidebar_bg"], 0.45)
        elif has_art or ls.window_bg_type == "gradient":
            alpha = 0.72 if theme.mode == "light" else 0.58
            sidebar["background"] = _hex_with_alpha(t["sidebar_bg"], alpha)
        else:
            sidebar.pop("background", None)

    if sidebar is not None and work is not None and isinstance(doc.get("children"), list):
        if ls.sidebar_position == "right":
            doc["children"] = [work, sidebar]
        else:
            doc["children"] = [sidebar, work]

    left_margin = _find_node(doc, "sheet-left-margin")
    right_margin = _find_node(doc, "sheet-right-margin")
    if left_margin is not None and right_margin is not None:
        if ls.sidebar_position == "right":
            left_margin["hidden"] = False
            right_margin["hidden"] = True
        else:
            left_margin["hidden"] = True
            right_margin["hidden"] = False

    # Sheet container: transparent so window gradient / glass shines between cards
    sheet = _find_node(doc, "sheet")
    if sheet is not None:
        sheet.pop("corners", None)
        sheet["background"] = "#00000000"
        sheet["gap"] = ls.pane_gap
        if ls.pane_gap > 0:
            sheet.pop("divider", None)
        else:
            sheet["divider"] = {"width": 1, "color": "border"}

    # Main terminal panes block
    main = _find_node(doc, "main")
    if main is not None:
        main["background"] = "#00000000"
        content = main.setdefault("content", {"tab": "active"})
        pane = content.setdefault("pane", {})
        pane.pop("corners", None)
        pane["gap"] = ls.pane_gap
        pane["lone"] = True
        pane["focus_lone"] = True
        pane["veil"] = ls.pane_veil

        if ls.terminal_opacity < 0.99:
            pane["background"] = _hex_with_alpha(panel_bg, ls.terminal_opacity)
        else:
            pane["background"] = "background"

        if ls.pane_radius > 0:
            pane["radius"] = ls.pane_radius
        else:
            pane.pop("radius", None)

        if ls.pane_border_width > 0:
            pane["border"] = {"width": ls.pane_border_width, "color": "border"}
        else:
            pane.pop("border", None)

        glowing = ls.focus_style != "line"
        pane["focus"] = {
            "width": max(ls.pane_focus_width, 2) if glowing else ls.pane_focus_width,
            "color": "accent",
        }

        if ls.pane_shadow != "none":
            pane["shadow"] = ls.pane_shadow
        else:
            pane.pop("shadow", None)

        header = pane.get("header")
        if not isinstance(header, dict):
            header = {"content": {"mod": "sheet-pane"}, "height": 32}
        header["program_background"] = ls.terminal_opacity >= 0.99
        header["position"] = ls.header_position
        header["reveal"] = ls.header_reveal
        if glowing:
            # Our header mod draws the same facts as the shipped one plus the focus glow
            header["content"] = {
                "mod": VIBE_PANE_MOD_NAME,
                "props": {"focus": ls.focus_style, "pos": ls.header_position},
            }
        elif (header.get("content") or {}).get("mod") == VIBE_PANE_MOD_NAME:
            header["content"] = {"mod": "sheet-pane"}
        pane["header"] = header

    # Optional scene: a card between the tab bar and the terminals, or the Agents list's slot
    # in the sidebar
    if work is not None and isinstance(work.get("children"), list):
        work["children"] = [
            c for c in work["children"]
            if not (isinstance(c, dict) and c.get("id") == VIBE_SCENE_BLOCK_ID)
        ]
    if ls.scene == "hive":
        scene_props: dict[str, Any] = {}
        in_sidebar = ls.scene_place == "side" and _replace_node(doc, "agents", {
            "id": VIBE_SCENE_BLOCK_ID,
            "type": "block",
            "size": {"weight": VIBE_SCENE_WEIGHTS[ls.scene_size]},
            "min": 120,
            "content": {"mod": VIBE_HIVE_MOD_NAME, "props": scene_props},
        })
        if in_sidebar and sidebar is not None and sidebar.get("background"):
            # A sidebar over artwork or glass is see-through, which is fine behind a list but
            # leaves the tiles and their names fighting the picture. The scene brings its own
            # backing: with the sidebar's tint under it, about nine tenths opaque.
            scene_props["fill"] = _hex_with_alpha(t["sidebar_bg"], VIBE_SCENE_SIDE_BACKING)
        if not in_sidebar and work is not None and isinstance(work.get("children"), list):
            on_right = ls.sidebar_position == "right"
            scene_props.update({
                # Framed like a pane and lined up with them: flush against the sidebar, an
                # 8px margin on the other side
                "fill": _hex_with_alpha(panel_bg, ls.terminal_opacity) if ls.terminal_opacity < 0.99 else panel_bg,
                "radius": ls.pane_radius,
                "border": ls.pane_border_width,
                "ml": 8 if on_right else 0,
                "mr": 0 if on_right else 8,
                "mb": ls.pane_gap,
            })
            work["children"].insert(1 if work["children"] else 0, {
                "id": VIBE_SCENE_BLOCK_ID,
                "type": "block",
                "size": {"px": VIBE_SCENE_HEIGHTS[ls.scene_size] + ls.pane_gap},
                "background": "#00000000",
                "content": {"mod": VIBE_HIVE_MOD_NAME, "props": scene_props},
            })

    # Side panel (Files / Changes) styled to match the pane cards
    panel = _find_node(doc, "panel")
    if panel is not None:
        panel.pop("corners", None)
        panel["padding"] = 0
        if ls.terminal_opacity < 0.99:
            panel["background"] = _hex_with_alpha(panel_bg, max(0.85, ls.terminal_opacity))
        else:
            panel["background"] = "background"
        if ls.pane_radius > 0:
            panel["radius"] = ls.pane_radius
        else:
            panel.pop("radius", None)
        if ls.pane_border_width > 0:
            panel["border"] = {"width": ls.pane_border_width, "color": "border"}
        else:
            panel.pop("border", None)
        if ls.pane_shadow != "none":
            panel["shadow"] = ls.pane_shadow
        else:
            panel.pop("shadow", None)

    return doc


def theme_to_herdr_app_dict(theme: HerdrTheme) -> dict[str, Any]:
    """Convert a HerdrTheme into a high-contrast Herdr Desktop `themes/<name>.json` payload."""
    t = theme.tokens
    bg = t["sidebar_bg"] if t["panel_bg"] == "reset" else t["panel_bg"]
    chrome = t["sidebar_bg"]
    accent = ensure_contrast(t["accent"], bg, 4.5)
    accent_fg = readable_fg_for(accent)

    # Guarantee readable terminal ANSI 0..15 colors against `bg`:
    # - In dark themes, ANSI 0 ("black") must still be legible (like Herdr's atom-one-dark #454c59)
    #   and ANSI 8 ("bright black" / dim text / comments) must meet >= 4.5:1 contrast.
    # - In light themes, ANSI 0..6 & 8 are deep saturated ink (>= 4.5:1 against light bg),
    #   and ANSI 7/15 are readable slate/ink rather than invisible white-on-white.
    ansi_black = (
        ensure_contrast(t["overlay0"], bg, 2.8)
        if theme.mode == "dark"
        else ensure_contrast(t["text"], bg, 7.0)
    )
    ansi_bright_black = ensure_contrast(t["overlay1"], bg, 4.5)
    ansi_red = ensure_contrast(t["red"], bg, 4.5)
    ansi_green = ensure_contrast(t["green"], bg, 4.5)
    ansi_yellow = ensure_contrast(t["yellow"], bg, 4.5)
    ansi_blue = ensure_contrast(t["blue"], bg, 4.5)
    ansi_magenta = ensure_contrast(t["mauve"], bg, 4.5)
    ansi_cyan = ensure_contrast(t["teal"], bg, 4.5)
    ansi_white = ensure_contrast(t["subtext0"], bg, 5.0)
    ansi_bright_white = ensure_contrast(t["text"], bg, 7.0)

    ansi = [
        ansi_black,
        ansi_red,
        ansi_green,
        ansi_yellow,
        ansi_blue,
        ansi_magenta,
        ansi_cyan,
        ansi_white,
        ansi_bright_black,
        ansi_red,
        ansi_green,
        ansi_yellow,
        ansi_blue,
        ansi_magenta,
        ansi_cyan,
        ansi_bright_white,
    ]

    ui_fg = ensure_contrast(t["text"], chrome, 7.0)
    ui_muted = ensure_contrast(t["subtext0"], chrome, 5.0)
    ui_dim = ensure_contrast(t["overlay1"], chrome, 4.5)
    ui_working = ensure_contrast(t["yellow"], chrome, 4.5)
    ui_blocked = ensure_contrast(t["red"], chrome, 4.5)
    ui_done = ensure_contrast(t["green"], chrome, 4.5)

    return {
        "background": bg,
        "foreground": ansi_bright_white,
        "selection": t["selection_bg"],
        "cursor": accent,
        "ansi": ansi,
        "colors": {
            "background": bg,
            "canvas": t["surface_dim"],
            "chrome": chrome,
            "surface": chrome,
            "popover": t["surface0"],
            "raised": t["surface0"],
            "hover": t["surface1"],
            "selected": t["active_row_bg"],
            "border": t["overlay0"],
            "input": ui_dim,
            "foreground": ui_fg,
            "muted": ui_muted,
            "dim": ui_dim,
            "accent": accent,
            "accent_foreground": accent_fg,
            "solid": accent,
            "solid_foreground": accent_fg,
            "selection": t["selection_bg"],
            "ring": accent,
            "working": ui_working,
            "blocked": ui_blocked,
            "done": ui_done,
            "idle": ui_dim,
            "unknown": ui_dim,
        },
    }


def capture_original_snapshot(
    config_path: Path | None = None,
    app_home: Path | None = None,
) -> OriginalThemeSnapshot:
    """Capture pre-vibe theme & layout settings for Herdr TUI and Herdr Desktop."""
    snap = OriginalThemeSnapshot()

    tui_path = get_herdr_config_path(config_path)
    if tui_path.exists():
        snap.had_config = True
        try:
            doc = _load_toml_doc(tui_path)
            if "theme" in doc:
                snap.had_theme_section = True
                raw_theme = doc["theme"]
                unwrapped = (
                    raw_theme.unwrap()
                    if hasattr(raw_theme, "unwrap")
                    else dict(raw_theme)
                )
                if isinstance(unwrapped, dict):
                    snap.theme_data = unwrapped
        except Exception:
            pass

    if config_path is None or app_home is not None:
        desktop_home = get_herdr_app_home(app_home)
        settings_path = desktop_home / "settings.json"
        if settings_path.exists():
            snap.had_app_settings = True
            try:
                settings = _load_json_dict(settings_path)
                if "theme" in settings:
                    snap.had_app_theme = True
                    snap.app_theme = settings["theme"]
                if "appearance" in settings:
                    snap.had_app_appearance = True
                    snap.app_appearance = settings["appearance"]
                if "minimum_contrast" in settings:
                    snap.had_app_min_contrast = True
                    snap.app_min_contrast = settings["minimum_contrast"]
            except Exception:
                pass
        shared_path = desktop_home / "shared.json"
        if shared_path.exists():
            try:
                shared = _load_json_dict(shared_path)
                orig_layout = shared.get("layout")
                if isinstance(orig_layout, str) and orig_layout and orig_layout != VIBE_LAYOUT_NAME:
                    snap.app_layout = orig_layout
            except Exception:
                pass

    return snap


def write_theme_to_config(
    theme: HerdrTheme, config_path: Path | None = None
) -> Path:
    """Patch `[theme]` and `[theme.custom]` in Herdr TUI's config.toml preserving comments."""
    path = get_herdr_config_path(config_path)
    doc = _load_toml_doc(path)

    if "theme" not in doc:
        doc["theme"] = tomlkit.table()

    theme_tbl = doc["theme"]
    theme_tbl["name"] = theme.base_theme
    theme_tbl["auto_switch"] = False

    if "custom" not in theme_tbl:
        theme_tbl["custom"] = tomlkit.table()
    custom_tbl = theme_tbl["custom"]

    for k in list(custom_tbl.keys()):
        if k not in THEME_TOKENS:
            del custom_tbl[k]

    for key in THEME_TOKENS:
        custom_tbl[key] = theme.tokens[key]

    _atomic_write_text(path, tomlkit.dumps(doc))
    return path


def write_theme_to_herdr_app(
    theme: HerdrTheme,
    app_home: Path | None = None,
    *,
    write_layout: bool = True,
    render_background: bool = True,
) -> tuple[Path, Path | None, str]:
    """Write theme JSON, `layouts/vibe.json`, and `settings.json` for Herdr Desktop.

    With `render_background=False` only already-cached artwork is used; if it is missing the
    layout gets a gradient placeholder so the caller can render and re-apply afterwards.
    """
    home = get_herdr_app_home(app_home)
    slug = herdr_app_theme_slug(theme)
    theme_file = home / "themes" / f"{slug}.json"
    _atomic_write_text(
        theme_file, json.dumps(theme_to_herdr_app_dict(theme), indent=2) + "\n"
    )

    layout_file: Path | None = None
    if write_layout:
        bg_image_rel: str | None = None
        wants_art = theme.layout.bg_pattern != "none"
        if wants_art:
            img_path = (
                ensure_background_image(theme, home / "backgrounds")
                if render_background
                else cached_background_image(theme, home / "backgrounds")
            )
            if img_path is not None:
                bg_image_rel = f"backgrounds/{img_path.name}"
        if theme.layout.focus_style != "line":
            ensure_vibe_pane_mod(home)
        if theme.layout.scene == "hive":
            ensure_vibe_hive_mod(home)
        main_layout_path = home / "layouts" / "main.json"
        base_layout = _load_json_dict(main_layout_path) if main_layout_path.exists() else None
        vibe_layout = build_herdr_app_layout_dict(
            theme,
            base_layout=base_layout,
            bg_image_rel=bg_image_rel,
            bg_placeholder=wants_art and bg_image_rel is None,
        )
        layout_file = home / "layouts" / f"{VIBE_LAYOUT_NAME}.json"
        _atomic_write_text(layout_file, json.dumps(vibe_layout, indent=2) + "\n")
        remove_retired_mods(home)  # nothing references them once the layout above is written

    settings_path = home / "settings.json"
    settings = _load_json_dict(settings_path)
    settings["theme"] = slug
    settings["appearance"] = theme.mode
    # Guarantee terminal apps (incl. truecolor scrollback & TUIs) stay legible across dark/light themes
    cur_mc = settings.get("minimum_contrast")
    try:
        mc_val = float(cur_mc) if cur_mc is not None else 1.0
    except (TypeError, ValueError):
        mc_val = 1.0
    if mc_val < 4.5:
        settings["minimum_contrast"] = 4.5
    _atomic_write_text(settings_path, json.dumps(settings, indent=2) + "\n")
    return (theme_file, layout_file, slug)


def restore_snapshot_to_config(
    snapshot: OriginalThemeSnapshot,
    config_path: Path | None = None,
    app_home: Path | None = None,
) -> Path:
    """Restore previously captured theme settings to Herdr TUI and Herdr Desktop."""
    path = get_herdr_config_path(config_path)
    if path.exists() or snapshot.had_config:
        doc = _load_toml_doc(path)
        if not snapshot.had_theme_section:
            if "theme" in doc:
                del doc["theme"]
        else:
            theme_tbl = tomlkit.table()
            for k, v in snapshot.theme_data.items():
                if k == "custom" and isinstance(v, dict):
                    custom_tbl = tomlkit.table()
                    for ck, cv in v.items():
                        custom_tbl[ck] = cv
                    theme_tbl["custom"] = custom_tbl
                else:
                    theme_tbl[k] = v
            doc["theme"] = theme_tbl
        _atomic_write_text(path, tomlkit.dumps(doc))

    if config_path is None or app_home is not None:
        home = get_herdr_app_home(app_home)
        settings_path = home / "settings.json"
        if settings_path.exists():
            settings = _load_json_dict(settings_path)
            if snapshot.had_app_theme:
                settings["theme"] = snapshot.app_theme
            else:
                settings.pop("theme", None)
            if snapshot.had_app_appearance:
                settings["appearance"] = snapshot.app_appearance
            else:
                settings.pop("appearance", None)
            if snapshot.had_app_min_contrast:
                settings["minimum_contrast"] = snapshot.app_min_contrast
            else:
                settings.pop("minimum_contrast", None)
            _atomic_write_text(settings_path, json.dumps(settings, indent=2) + "\n")

    return path


def _reload_env(config_path: Path | None, app_home: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    if config_path is not None:
        env["HERDR_CONFIG_PATH"] = str(Path(config_path).expanduser())
    if app_home is not None:
        env["HERDR_APP_HOME"] = str(Path(app_home).expanduser())
    return env


def _herdr_app_do_sync(
    command: str, args: list[str], app_home: Path | None = None
) -> tuple[bool, str]:
    bin_path = shutil.which("herdr-app")
    if not bin_path:
        return (False, "herdr-app binary not found")
    try:
        proc = subprocess.run(
            [bin_path, "do", command, *args],
            capture_output=True,
            text=True,
            timeout=4,
            env=_reload_env(None, app_home),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (False, str(exc))
    if proc.returncode == 0:
        return (True, "ok")
    detail = (proc.stderr or proc.stdout or "").strip().splitlines()
    return (False, detail[0] if detail else f"exit {proc.returncode}")


async def _herdr_app_do_async(
    command: str, args: list[str], app_home: Path | None = None
) -> tuple[bool, str]:
    bin_path = shutil.which("herdr-app")
    if not bin_path:
        return (False, "herdr-app binary not found")
    try:
        proc = await asyncio.create_subprocess_exec(
            bin_path,
            "do",
            command,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_reload_env(None, app_home),
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=4.0)
    except (OSError, asyncio.TimeoutError) as exc:
        return (False, str(exc))
    if proc.returncode == 0:
        return (True, "ok")
    raw = (stderr or stdout or b"").decode("utf-8", errors="replace").strip()
    return (False, raw.splitlines()[0] if raw else f"exit {proc.returncode}")


def reload_herdr_sync(config_path: Path | None = None) -> ReloadResult:
    """Run `herdr server reload-config` synchronously."""
    herdr_bin = shutil.which("herdr")
    if not herdr_bin:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=False,
            message="Saved config.toml (`herdr` binary not found in PATH)",
        )
    try:
        proc = subprocess.run(
            [herdr_bin, "server", "reload-config"],
            capture_output=True,
            text=True,
            timeout=4,
            env=_reload_env(config_path),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=False,
            message="Saved config.toml (herdr reload timed out)",
        )
    except OSError as exc:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=False,
            message=f"Saved config.toml (reload error: {exc})",
        )

    if proc.returncode == 0:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=True,
            message="Applied & reloaded live in Herdr TUI",
        )
    detail = (proc.stderr or proc.stdout or "").strip().splitlines()
    short = detail[0] if detail else f"exit {proc.returncode}"
    return ReloadResult(
        applied_to_file=True,
        reloaded_live=False,
        message=f"Saved config.toml (Herdr TUI server not active: {short})",
    )


async def reload_herdr_async(config_path: Path | None = None) -> ReloadResult:
    """Run `herdr server reload-config` without blocking the Textual event loop."""
    herdr_bin = shutil.which("herdr")
    if not herdr_bin:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=False,
            message="Saved config.toml (`herdr` binary not found in PATH)",
        )
    try:
        proc = await asyncio.create_subprocess_exec(
            herdr_bin,
            "server",
            "reload-config",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_reload_env(config_path),
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=4.0)
    except asyncio.TimeoutError:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=False,
            message="Saved config.toml (herdr reload timed out)",
        )
    except OSError as exc:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=False,
            message=f"Saved config.toml (reload error: {exc})",
        )

    if proc.returncode == 0:
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=True,
            message="Applied & reloaded live in Herdr TUI",
        )
    raw = (stderr or stdout or b"").decode("utf-8", errors="replace").strip()
    short = raw.splitlines()[0] if raw else f"exit {proc.returncode}"
    return ReloadResult(
        applied_to_file=True,
        reloaded_live=False,
        message=f"Saved config.toml (Herdr TUI server not active: {short})",
    )


def background_pending(theme: HerdrTheme, app_home: Path | None = None) -> bool:
    """True when the theme's artwork still has to be rendered before it can be shown."""
    if theme.layout.bg_pattern == "none":
        return False
    backgrounds = get_herdr_app_home(app_home) / "backgrounds"
    return cached_background_image(theme, backgrounds) is None


async def apply_theme_live(
    theme: HerdrTheme,
    config_path: Path | None = None,
    app_home: Path | None = None,
) -> ReloadResult:
    """Apply theme + layout live to Herdr Desktop (`herdr-app`) and/or Herdr TUI (`herdr`)."""
    desktop_reloaded = False
    desktop_written = False
    use_desktop = (config_path is None or app_home is not None) and has_herdr_app(
        app_home
    )

    art_pending = False
    if use_desktop:
        try:
            art_pending = background_pending(theme, app_home)
            # Colours, panels and (if cached) artwork go live at once; artwork that still has
            # to render is swapped in below so scrolling through themes never waits on it.
            _theme_file, _layout_file, slug = write_theme_to_herdr_app(
                theme, app_home=app_home, write_layout=True, render_background=False
            )
            desktop_written = True
            # Switch to the `vibe` layout (live-reloads panels & backgrounds) and apply theme
            ok_layout, _ = await _herdr_app_do_async(
                "layout.switch", ["--name", VIBE_LAYOUT_NAME], app_home=app_home
            )
            ok_theme, _ = await _herdr_app_do_async(
                "app.theme", ["--name", slug], app_home=app_home
            )
            desktop_reloaded = ok_layout or ok_theme
        except OSError:
            desktop_written = False

    write_theme_to_config(theme, config_path=config_path)
    tui_result = await reload_herdr_async(config_path=config_path)

    if desktop_written and art_pending:
        cancel = threading.Event()
        try:
            image = await asyncio.to_thread(
                ensure_background_image,
                theme,
                get_herdr_app_home(app_home) / "backgrounds",
                cancel=cancel,
            )
        except asyncio.CancelledError:
            cancel.set()  # a newer theme was selected; stop the browser
            raise
        except OSError:
            image = None
        if image is not None:
            try:
                write_theme_to_herdr_app(
                    theme, app_home=app_home, write_layout=True, render_background=False
                )
                ok_layout, _ = await _herdr_app_do_async(
                    "layout.switch", ["--name", VIBE_LAYOUT_NAME], app_home=app_home
                )
                desktop_reloaded = desktop_reloaded or ok_layout
            except OSError:
                pass

    if desktop_reloaded and tui_result.reloaded_live:
        return ReloadResult(
            True, True, "Applied theme + layout live to Herdr Desktop & TUI"
        )
    if desktop_reloaded:
        return ReloadResult(
            True,
            True,
            f"Applied live to Herdr Desktop ({theme.layout.summary()})",
        )
    if desktop_written:
        return ReloadResult(
            True,
            True,
            f"Updated Herdr Desktop theme & layout ({theme.layout.summary()})",
        )
    return tui_result


def apply_theme_sync(
    theme: HerdrTheme,
    config_path: Path | None = None,
    app_home: Path | None = None,
) -> ReloadResult:
    """Synchronous apply for CLI commands."""
    desktop_reloaded = False
    desktop_written = False
    use_desktop = (config_path is None or app_home is not None) and has_herdr_app(
        app_home
    )

    if use_desktop:
        try:
            _theme_file, _layout_file, slug = write_theme_to_herdr_app(
                theme, app_home=app_home, write_layout=True
            )
            desktop_written = True
            ok_layout, _ = _herdr_app_do_sync(
                "layout.switch", ["--name", VIBE_LAYOUT_NAME], app_home=app_home
            )
            ok_theme, _ = _herdr_app_do_sync(
                "app.theme", ["--name", slug], app_home=app_home
            )
            desktop_reloaded = ok_layout or ok_theme
        except OSError:
            desktop_written = False

    write_theme_to_config(theme, config_path=config_path)
    tui_result = reload_herdr_sync(config_path=config_path)

    if desktop_reloaded and tui_result.reloaded_live:
        return ReloadResult(
            True, True, "Applied theme + layout live to Herdr Desktop & TUI"
        )
    if desktop_reloaded:
        return ReloadResult(
            True,
            True,
            f"Applied live to Herdr Desktop ({theme.layout.summary()})",
        )
    if desktop_written:
        return ReloadResult(
            True,
            True,
            f"Updated Herdr Desktop theme & layout ({theme.layout.summary()})",
        )
    return tui_result


async def restore_snapshot_live(
    snapshot: OriginalThemeSnapshot,
    config_path: Path | None = None,
    app_home: Path | None = None,
) -> ReloadResult:
    """Restore pre-vibe snapshot & original layout to Herdr Desktop and Herdr TUI."""
    restore_snapshot_to_config(snapshot, config_path=config_path, app_home=app_home)

    desktop_ok = False
    if (config_path is None or app_home is not None) and has_herdr_app(app_home):
        orig_layout = snapshot.app_layout or "main"
        ok_layout, _ = await _herdr_app_do_async(
            "layout.switch", ["--name", orig_layout], app_home=app_home
        )
        orig = snapshot.app_theme if snapshot.had_app_theme else "graphite"
        if isinstance(orig, dict):
            orig = orig.get("dark") or orig.get("light") or "graphite"
        ok_theme = False
        if isinstance(orig, str) and orig:
            ok_theme, _ = await _herdr_app_do_async(
                "app.theme", ["--name", orig], app_home=app_home
            )
        desktop_ok = ok_layout or ok_theme

    tui_res = await reload_herdr_async(config_path=config_path)
    if desktop_ok:
        return ReloadResult(
            True,
            True,
            f"Restored original Herdr Desktop theme & layout ({snapshot.app_layout})",
        )
    return tui_res


def check_herdr_config(config_path: Path | None = None) -> tuple[bool, str]:
    """Validate config.toml using `herdr config check`."""
    herdr_bin = shutil.which("herdr")
    if not herdr_bin:
        return (False, "herdr binary not found in PATH")
    proc = subprocess.run(
        [herdr_bin, "config", "check"],
        capture_output=True,
        text=True,
        timeout=5,
        env=_reload_env(config_path),
        check=False,
    )
    output = (proc.stdout + proc.stderr).strip()
    ok = proc.returncode == 0 and "issues found" not in output.lower()
    return (ok, output or "config: ok")


def format_theme_toml(theme: HerdrTheme) -> str:
    """Export a HerdrTheme as a standalone paste-ready Herdr TUI config.toml snippet."""
    lines = [
        f"# Herdr theme: {theme.name}",
    ]
    if theme.description:
        lines.append(f"# Mood: {theme.description}")
    if theme.prompt:
        lines.append(f"# Prompt: {theme.prompt}")
    lines.extend(
        [
            f"# Mode: {theme.mode} | Generated by vibe-herdr-themes",
            "",
            "[theme]",
            f'name = "{theme.base_theme}"',
            "auto_switch = false",
            "",
            "[theme.custom]",
        ]
    )
    for key in THEME_TOKENS:
        lines.append(f'{key:<14} = "{theme.tokens[key]}"')
    lines.append("")
    return "\n".join(lines)


def format_theme_herdr_app_json(theme: HerdrTheme) -> str:
    """Export a HerdrTheme in native Herdr Desktop `themes/<name>.json` format."""
    return json.dumps(theme_to_herdr_app_dict(theme), indent=2) + "\n"


def format_theme_json(theme: HerdrTheme) -> str:
    """Export a HerdrTheme as portable JSON (re-importable with full metadata + layout)."""
    payload = {
        "schema": "vibe-herdr-theme/v1",
        **theme.to_dict(),
    }
    return json.dumps(payload, indent=2) + "\n"


def parse_theme_from_file(path: Path) -> HerdrTheme:
    """Import a theme from portable JSON, native Herdr Desktop JSON, or Herdr TUI TOML."""
    raw = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()

    if suffix == ".json" or raw.lstrip().startswith("{"):
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON theme file must contain an object")

        if "tokens" not in data and "background" in data and "foreground" in data:
            ansi = data.get("ansi") or []
            colors = data.get("colors") or {}
            bg = str(data["background"])
            fg = str(data["foreground"])
            sel = str(
                data.get("selection")
                or colors.get("selection")
                or DEFAULT_PALETTE["selection_bg"]
            )
            tokens = dict(DEFAULT_PALETTE)
            tokens["panel_bg"] = bg
            tokens["sidebar_bg"] = str(
                colors.get("chrome") or colors.get("surface") or bg
            )
            tokens["surface_dim"] = str(colors.get("canvas") or bg)
            tokens["surface0"] = str(
                colors.get("raised") or colors.get("popover") or sel
            )
            tokens["surface1"] = str(colors.get("hover") or sel)
            tokens["active_row_bg"] = str(colors.get("selected") or sel)
            tokens["selection_bg"] = sel
            tokens["overlay0"] = str(
                colors.get("border")
                or (ansi[8] if len(ansi) > 8 else DEFAULT_PALETTE["overlay0"])
            )
            tokens["overlay1"] = str(
                colors.get("dim")
                or (ansi[8] if len(ansi) > 8 else DEFAULT_PALETTE["overlay1"])
            )
            tokens["text"] = fg
            tokens["subtext0"] = str(
                colors.get("muted") or (ansi[7] if len(ansi) > 7 else fg)
            )
            tokens["accent"] = str(
                colors.get("accent")
                or data.get("cursor")
                or (ansi[4] if len(ansi) > 4 else DEFAULT_PALETTE["accent"])
            )
            if len(ansi) >= 7:
                tokens["red"] = str(ansi[1])
                tokens["green"] = str(ansi[2])
                tokens["yellow"] = str(ansi[3])
                tokens["blue"] = str(ansi[4])
                tokens["mauve"] = str(ansi[5])
                tokens["teal"] = str(ansi[6])
                tokens["peach"] = str(ansi[3])
            name = (
                path.stem.replace("vibe-", "", 1)
                .replace("-", " ")
                .replace("_", " ")
                .title()
            )
            return HerdrTheme(name=name, tokens=tokens)

        return HerdrTheme.from_dict(data)

    doc = tomlkit.parse(raw)
    theme_section = doc.get("theme")
    if not isinstance(theme_section, dict):
        raise ValueError("TOML file does not contain a [theme] section")

    base = str(theme_section.get("name", "catppuccin"))
    if base not in HERDR_BASE_THEMES:
        base = "catppuccin"

    custom = theme_section.get("custom", {})
    tokens = dict(DEFAULT_PALETTE)
    if isinstance(custom, dict):
        for k, v in custom.items():
            if k in THEME_TOKENS:
                norm = normalize_color(str(v), allow_reset=(k == "panel_bg"))
                if norm:
                    tokens[k] = norm

    name = path.stem.replace("-", " ").replace("_", " ").title()
    description = ""
    prompt = ""
    for line in raw.splitlines()[:10]:
        stripped = line.strip()
        if stripped.startswith("# Herdr theme:"):
            name = stripped.split(":", 1)[1].strip() or name
        elif stripped.startswith("# Mood:"):
            description = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("# Prompt:"):
            prompt = stripped.split(":", 1)[1].strip()

    return HerdrTheme(
        name=name,
        prompt=prompt,
        description=description,
        base_theme=base,
        tokens=tokens,
    )
