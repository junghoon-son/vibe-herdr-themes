// Simulated Herdr window for theme preview sheets: draws sidebar, tab strip and three panes
// from the values the tool actually writes (theme colours + `layouts/vibe.json` fields), over
// whatever is already on the canvas (the rendered art). All names and terminal text are made up.

const UI = '-apple-system, "SF Pro Text", "Segoe UI", Helvetica, Arial, sans-serif';
const MONO = '"SF Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace';
const GLOW = { glow: 0.36, pulse: 0.44, sweep: 0.24, shimmer: 0.3 };

const alpha = (hex, a) => hex.slice(0, 7) + Math.round(Math.max(0, Math.min(1, a)) * 255).toString(16).padStart(2, '0');

export function drawWindow(ctx, x0, y0, W, H, ui) {
  const WW = 1120, u = W / WW, HH = H / u, c = ui.c, p = ui.pane;  // a 1120pt-wide window
  const rr = (x, y, w, h, r = 0) => { ctx.beginPath(); ctx.roundRect(x * u, y * u, w * u, h * u, Math.max(0, r) * u); };
  const fill = (color) => { ctx.fillStyle = color; ctx.fill(); };
  const box = (x, y, w, h, color, r = 0) => { rr(x, y, w, h, r); fill(color); };
  const dot = (x, y, r, color) => { ctx.beginPath(); ctx.arc(x * u, y * u, r * u, 0, Math.PI * 2); fill(color); };
  const text = (s, x, y, color, size = 12.5, weight = 400, font = UI, align = 'left') => {
    ctx.font = `${weight} ${size * u}px ${font}`; ctx.fillStyle = color; ctx.textAlign = align; ctx.textBaseline = 'middle';
    ctx.fillText(s, x * u, y * u);
  };

  ctx.save();
  ctx.translate(x0, y0);
  ctx.beginPath(); ctx.rect(0, 0, W, H); ctx.clip();

  // Window background when the theme has no art
  const win = ui.window;
  if (win.kind === 'gradient') {
    const a = (win.angle * Math.PI) / 180, dx = Math.sin(a), dy = -Math.cos(a), len = (Math.abs(dx) * W + Math.abs(dy) * H) / 2;
    const g = ctx.createLinearGradient(W / 2 - dx * len, H / 2 - dy * len, W / 2 + dx * len, H / 2 + dy * len);
    g.addColorStop(0, win.from); g.addColorStop(1, win.to);
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  } else if (win.kind === 'solid') {
    ctx.fillStyle = win.color; ctx.fillRect(0, 0, W, H);
  } else if (win.kind === 'glass') {
    // Stand-in for the blurred desktop that frosted glass lets through
    const g = ctx.createLinearGradient(0, 0, W, H);
    g.addColorStop(0, '#5b6b86'); g.addColorStop(0.5, '#8a7f9c'); g.addColorStop(1, '#3e5a6b');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = win.color; ctx.fillRect(0, 0, W, H);
  }

  // ── sidebar
  const sw = ui.sidebar.width, right = ui.sidebar.side === 'right', sx = right ? WW - sw : 0, wx = right ? 0 : sw;
  box(sx, 0, sw, HH, ui.sidebar.fill);
  box(sx + 10, 44, sw - 20, 30, c.raised, 8);
  text('Search or run', sx + 24, 59, c.dim);
  text('⇧⌘P', sx + sw - 22, 59, c.dim, 11, 400, UI, 'right');
  text('Spaces', sx + 18, 96, c.muted, 11.5);
  text('+', sx + sw - 22, 96, c.muted, 15, 400, UI, 'right');
  const spaces = [['vibe-themer', 'main', 2], ['api-service', 'feat/auth', 3], ['payments', 'main', 4], ['docs-site', '', 5], ['infra', 'ops/tf', 6]];
  spaces.forEach(([name, branch, hue], i) => {
    const y = 112 + i * 34;
    if (i === 0) box(sx + 8, y, sw - 16, 30, c.selected, 7);
    dot(sx + 26, y + 15, 4.5, c.ansi[hue]);
    text(name, sx + 44, y + 15, c.foreground, 13, i === 0 ? 500 : 400);
    if (branch) text(branch, sx + sw - 20, y + 15, c.dim, 11, 400, UI, 'right');
  });
  box(sx, 296, sw, 1, alpha(c.border, 0.55));
  text('Agents', sx + 18, 318, c.muted, 11.5);
  text('3', sx + 62, 318, c.dim, 11.5);
  [['vibe-themer', 'done', 5], ['api-service', 'working', 3], ['payments', 'blocked', 1]].forEach(([name, status, hue], i) => {
    const y = 336 + i * 34;
    box(sx + 18, y + 8, 14, 14, c.ansi[hue], 4);
    text(name, sx + 42, y + 15, c.foreground);
    if (status === 'done') dot(sx + sw - 24, y + 15, 3.5, c.done);
    if (status === 'working') {
      ctx.beginPath(); ctx.arc((sx + sw - 24) * u, (y + 15) * u, 5 * u, 0.4, Math.PI * 1.7);
      ctx.strokeStyle = c.working; ctx.lineWidth = 1.6 * u; ctx.stroke();
    }
    if (status === 'blocked') {
      box(sx + sw - 82, y + 6, 64, 18, alpha(c.blocked, 0.16), 5);
      text('Needs you', sx + sw - 50, y + 15, c.blocked, 10.5, 600, UI, 'center');
    }
  });
  box(sx, HH - 38, sw, 1, alpha(c.border, 0.55));
  text('This computer', sx + 40, HH - 19, c.muted, 12);
  rr(sx + 18, HH - 25, 13, 10, 2); ctx.strokeStyle = c.muted; ctx.lineWidth = 1.2 * u; ctx.stroke();

  // ── macOS window buttons, then the tab strip (which leaves them room)
  ['#ff5f57', '#febc2e', '#28c840'].forEach((col, i) => dot(20 + i * 20, 22, 6, col));
  const tx = wx + (right ? 76 : 14);
  box(tx, 9, 218, 30, alpha(c.raised, 0.92), 8);
  box(tx + 12, 18, 12, 12, c.accent, 3);
  text('vibe-themer', tx + 34, 24, c.foreground, 12.5, 500);
  text('×', tx + 200, 24, c.dim, 14, 400, UI, 'center');
  text('+', tx + 240, 24, c.muted, 16, 400, UI, 'center');

  // ── panes: one large focused pane, two stacked beside it
  const X0 = wx + (right ? 8 : 0), X1 = (right ? WW - sw : WW - 8), Y0 = 46, Y1 = HH - 8;
  const gap = p.gap, aw = Math.round((X1 - X0 - gap) * 0.6), bw = X1 - X0 - gap - aw, bh = Math.round((Y1 - Y0 - gap) * 0.5);
  const fg = c.term_fg, dim = c.ansi[8], an = c.ansi;
  const panes = [
    { x: X0, y: Y0, w: aw, h: Y1 - Y0, focused: true, name: 'Claude Code', path: '~/Projects/vibe-themer · main', icon: an[5], lines: [
      [['❯ ', c.accent], ['vibe-herdr apply ', fg], [`"${ui.name}"`, an[3]]],
      [['✓ ', an[2]], ['Applied live to Herdr Desktop', fg]],
      [],
      [['  palette   ', dim], ['19 tokens', fg], [' · ', dim], [`text contrast ${ui.contrast}:1`, an[2]]],
      [['  art       ', dim], [ui.art, an[6]]],
      [['  focus     ', dim], [ui.focus, an[5]]],
      [],
      [['❯ ', c.accent], ['git diff --stat', fg]],
      [[' src/vibe_herdr/presets.py | 12 ', fg], ['++++++', an[2]], ['------', an[1]]],
      [[' README.md                 |  4 ', fg], ['++++', an[2]]],
      [[' 2 files changed, 10 insertions(+), 6 deletions(-)', dim]],
      [],
      [['❯ ', c.accent], ['git diff src/vibe_herdr/presets.py', fg]],
      [['@@ -38,7 +38,7 @@ ', an[6]], ['PRESET_ART', dim]],
      [['     "preset-neon-seoul": "rain",', fg]],
      [['-    "preset-starlight-space": "starfield",', an[1]]],
      [['+    "preset-starlight-space": "warp",', an[2]]],
      [['     "preset-terracotta-kiln": "knot",', fg]],
      [],
      [['● ', an[4]], ['Tests pass. ', fg], ['Ready to commit.', dim]],
      [],
      [['❯ ', c.accent], ['▌', c.accent]],
    ] },
    { x: X0 + aw + gap, y: Y0, w: bw, h: bh, name: 'pytest', path: '~/Projects/vibe-themer', icon: an[2], lines: [
      [['$ ', dim], ['uv run pytest -q', fg]],
      [['................................', fg], ['  [100%]', dim]],
      [['32 passed', an[2]], [' in 7.12s', fg]],
    ] },
    { x: X0 + aw + gap, y: Y0 + bh + gap, w: bw, h: Y1 - Y0 - bh - gap, name: 'zsh', path: '~/Projects/vibe-themer · main', icon: an[4], lines: [
      [['$ ', dim], ['git log --oneline -3', fg]],
      [['a1f3c9e ', an[3]], ['Tune sidebar contrast', fg]],
      [['7be02d4 ', an[3]], ['Add focus glow styles', fg]],
      [['c40d8aa ', an[3]], ['Initial commit', fg]],
      [['$ ', dim], ['▌', dim]],
    ] },
  ];
  const blur = { sm: 8, md: 18, lg: 30 }[p.shadow] || 0;
  for (const q of panes) {
    ctx.save();
    if (blur) { ctx.shadowColor = 'rgba(0,0,0,0.38)'; ctx.shadowBlur = blur * u; ctx.shadowOffsetY = blur * 0.3 * u; }
    box(q.x, q.y, q.w, q.h, p.fill, p.radius);
    ctx.restore();

    ctx.save();
    rr(q.x, q.y, q.w, q.h, p.radius); ctx.clip();
    const top = p.header !== 'bottom', hy = top ? q.y : q.y + q.h - 32;
    if (q.focused && GLOW[ui.focus]) {
      const g = ctx.createLinearGradient(0, (top ? hy : hy + 32) * u, 0, (top ? hy + 32 : hy) * u);
      g.addColorStop(0, alpha(c.accent, GLOW[ui.focus])); g.addColorStop(1, alpha(c.accent, 0));
      ctx.fillStyle = g; ctx.fillRect(q.x * u, hy * u, q.w * u, 32 * u);
      const ry = top ? hy : hy + 30;
      if (ui.focus === 'shimmer') [c.accent, an[4], an[6], an[5], an[3]].forEach((col, i) => box(q.x + (q.w / 5) * i, ry, q.w / 5, 2, col));
      else box(q.x, ry, q.w, 2, c.accent);
    }
    box(q.x + 14, hy + 10, 12, 12, q.icon, 3);
    text(q.name, q.x + 34, hy + 16, q.focused ? c.foreground : c.muted, 12.5, 500);
    ctx.font = `500 ${12.5 * u}px ${UI}`;
    text(q.path, q.x + 44 + ctx.measureText(q.name).width / u, hy + 16, c.dim);
    let ly = (top ? q.y + 32 : q.y) + p.pad[0] + 10;
    for (const line of q.lines) {
      let lx = (q.x + p.pad[1]) * u;
      ctx.font = `400 ${12.5 * u}px ${MONO}`; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      for (const [s, col] of line) { ctx.fillStyle = col; ctx.fillText(s, lx, ly * u); lx += ctx.measureText(s).width; }
      ly += 19;
    }
    if (!q.focused && p.veil > 0) box(q.x, q.y, q.w, q.h, alpha(c.term_bg, p.veil));
    ctx.restore();

    const lw = q.focused ? p.focus : p.border;
    if (lw > 0) {
      rr(q.x + lw / 2, q.y + lw / 2, q.w - lw, q.h - lw, p.radius - lw / 2);
      ctx.strokeStyle = q.focused ? c.accent : c.border; ctx.lineWidth = lw * u; ctx.stroke();
    }
  }
  ctx.restore();
}
