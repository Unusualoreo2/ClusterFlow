#!/usr/bin/env python3
"""Draw the risk-versus-saving frontier (output of frontier.py --json) as a self-contained SVG, light and dark.

Usage: python3 tools/research/frontier_chart.py frontier.json OUT.svg
One line per "runs before advice" setting (3, 5, 10): x = share of advised runs that would have run out of memory,
y = GB-hours of memory request saved. Points are the safety margins; the shipped margin (1.5) is ringed.
"""
import json
import sys

rows = json.load(open(sys.argv[1], encoding="utf-8"))
W, H, L, R, T, B = 760, 440, 78, 30, 64, 70
series = [(3, "var(--s1)", "3 earlier runs (shipped)"), (5, "var(--s2)", "5 earlier runs"), (10, "var(--s3)", "10 earlier runs")]
xmax, ymax = 4.5, 1100.0


def px(x):
    return L + (W - L - R) * x / xmax


def py(y):
    return T + (H - T - B) * (1 - y / ymax)


out = []
a = out.append
a('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img" aria-labelledby="t d" font-family="system-ui, sans-serif">' % (W, H))
a('<title id="t">Memory advice: saving against out-of-memory risk</title>')
a('<desc id="d">As the safety margin grows from 1.0x to 3.0x, out-of-memory kills fall from about 4.4% to 0.45% of advised runs '
  'while saved memory-hours fall from about 1.08 million to 0.42 million. The shipped 1.5x margin gives 0.80% and 819 thousand.</desc>')
a('<style>:root{--bg:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--grid:#e4e3df;--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a}'
  '@media (prefers-color-scheme:dark){:root{--bg:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--grid:#34332f;--s1:#3987e5;--s2:#d95926;--s3:#199e70}}'
  'text{fill:var(--ink2);font-size:12px}.h{fill:var(--ink);font-size:16px;font-weight:600}.g{stroke:var(--grid);stroke-width:1}</style>')
a('<rect width="%d" height="%d" fill="var(--bg)"/>' % (W, H))
a('<text class="h" x="%d" y="26">Right-sizing memory: what each safety margin buys and risks</text>' % L)
a('<text x="%d" y="46">CC-IN2P3 December 2024, 2.3 million real jobs; advice from earlier runs only, tested on the next run</text>' % L)
for y in range(0, 1101, 200):
    a('<line class="g" x1="%d" x2="%d" y1="%.1f" y2="%.1f"/>' % (L, W - R, py(y), py(y)))
    a('<text x="%d" y="%.1f" text-anchor="end">%s</text>' % (L - 8, py(y) + 4, "0" if y == 0 else "%d k" % y))
for x in range(0, 5):
    a('<text x="%.1f" y="%d" text-anchor="middle">%d%%</text>' % (px(x), H - B + 20, x))
a('<text x="%.1f" y="%d" text-anchor="middle">Runs that would have run out of memory (lower is safer)</text>' % ((L + W - R) / 2, H - 22))
a('<text transform="translate(18,%.1f) rotate(-90)" text-anchor="middle">GB-hours of request saved (thousands, higher is better)</text>' % ((T + H - B) / 2))
for n, colour, label in series:
    pts = [r for r in rows if r["min_runs"] == n]
    pts.sort(key=lambda r: r["margin"])
    a('<polyline fill="none" stroke="%s" stroke-width="2" points="%s"/>' % (
        colour, " ".join("%.1f,%.1f" % (px(r["oom_pct"]), py(r["gb_hours_saved"] / 1000.0)) for r in pts)))
    for r in pts:
        cx, cy = px(r["oom_pct"]), py(r["gb_hours_saved"] / 1000.0)
        tip = "%.2fx margin, %d earlier runs: %.2f%% out of memory, %dk GB-h saved, median saving %.0f%%" % (
            r["margin"], n, r["oom_pct"], r["gb_hours_saved"] / 1000, r["median_saving_pct"])
        a('<circle cx="%.1f" cy="%.1f" r="4" fill="%s" stroke="var(--bg)" stroke-width="2"><title>%s</title></circle>' % (cx, cy, colour, tip))
        if n == 3 and r["margin"] in (1.0, 1.2, 2.0, 3.0):
            dx, dy = {1.0: (-24, 4), 1.2: (-12, -10), 2.0: (22, 14), 3.0: (0, 18)}[r["margin"]]
            a('<text x="%.1f" y="%.1f" text-anchor="middle">%.1fx</text>' % (cx + dx, cy + dy, r["margin"]))
        if n == 3 and r["margin"] == 1.5:
            a('<circle cx="%.1f" cy="%.1f" r="9" fill="none" stroke="var(--ink)" stroke-width="1.5"/>' % (cx, cy))
            a('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="var(--ink)" stroke-width="1"/>' % (cx + 6, cy + 7, cx + 40, cy + 62))
            a('<text x="%.1f" y="%.1f">shipped 1.5x margin: %.2f%% out of memory,</text>' % (cx + 44, cy + 66, r["oom_pct"]))
            a('<text x="%.1f" y="%.1f">%dk GB-hours saved, median request cut %.0f%%</text>' % (cx + 44, cy + 82, r["gb_hours_saved"] / 1000, r["median_saving_pct"]))
lx = px(2.2)
for k, (n, colour, label) in enumerate(series):
    a('<line x1="%d" x2="%d" y1="%d" y2="%d" stroke="%s" stroke-width="2"/>' % (lx, lx + 22, 300 + 20 * k, 300 + 20 * k, colour))
    a('<text x="%d" y="%d">%s</text>' % (lx + 30, 304 + 20 * k, label))
a("</svg>")
open(sys.argv[2], "w", encoding="utf-8").write("\n".join(out) + "\n")
