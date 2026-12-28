#!/usr/bin/env python3
"""Draw the stats panels in assets/ from public GitHub data.

Usage:  GH_TOKEN=<token> python3 tools/build_stats.py [login]

Without GH_TOKEN or GITHUB_TOKEN it asks the `gh` CLI for a token.
Writes assets/stats.svg (wide) and assets/stats-mobile.svg (narrow).
"""
import datetime as dt
import json
import math
import os
import pathlib
import subprocess
import sys
import urllib.request

LOGIN = sys.argv[1] if len(sys.argv) > 1 else "saty-a"
OUT = pathlib.Path(__file__).resolve().parent.parent / "assets"

QUERY = """
query($login: String!, $merged: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes { stargazerCount primaryLanguage { name } languages(first: 20) { nodes { name } } }
    }
  }
  merged: search(query: $merged, type: ISSUE) { issueCount }
}
"""

# A repo with any Dart code counts as Flutter. Every other repo goes by its main language.
STACKS = {
    "Java": "Java", "Kotlin": "Kotlin", "Shell": "Shell", "PowerShell": "Shell",
    "JavaScript": "Web", "TypeScript": "Web", "CSS": "Web", "HTML": "Web",
    "C": "C / C++", "C++": "C / C++",
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

BG, EDGE, CARD, BASE = "#0b1a29", "#1d3348", "#0f2335", "#34506b"
BAR = "#2e9be6"


def fetch():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    body = json.dumps({
        "query": QUERY,
        "variables": {"login": LOGIN, "merged": f"type:pr author:{LOGIN} is:public is:merged"},
    }).encode()
    request = urllib.request.Request(
        "https://api.github.com/graphql", body, {"Authorization": f"bearer {token}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        reply = json.load(response)
    if reply.get("errors"):
        sys.exit(f"GitHub API error: {reply['errors']}")
    return reply["data"]


def summarise(data):
    calendar = data["user"]["contributionsCollection"]["contributionCalendar"]
    weeks = [
        [(dt.date.fromisoformat(d["date"]), d["contributionCount"]) for d in w["contributionDays"]]
        for w in calendar["weeks"]
    ]
    weeks = [w for w in weeks if w]
    days = [day for week in weeks for day in week]
    weekly = [sum(n for _, n in week) for week in weeks]
    full = [sum(n for _, n in week) for week in weeks if len(week) == 7]
    by_weekday = [0] * 7
    for date, n in days:
        by_weekday[date.weekday()] += n

    repos = data["user"]["repositories"]["nodes"]
    stacks = {}
    for repo in repos:
        names = {node["name"] for node in repo["languages"]["nodes"]}
        main = (repo["primaryLanguage"] or {}).get("name")
        stack = "Flutter" if "Dart" in names else STACKS.get(main, "Other")
        stacks[stack] = stacks.get(stack, 0) + 1
    rows = sorted(stacks.items(), key=lambda row: (row[0] == "Other", -row[1], row[0]))

    return {
        "total": calendar["totalContributions"],
        "days": len(days),
        "active": sum(1 for _, n in days if n),
        "starts": [week[0][0] for week in weeks],
        "weekly": weekly,
        "partial": len(weeks[-1]) < 7,
        "average": sum(full) / len(full) if full else 0,
        "weekday": by_weekday,
        "repos": data["user"]["repositories"]["totalCount"],
        "stacks": rows,
        "stars": sum(repo["stargazerCount"] for repo in repos),
        "merged": data["merged"]["issueCount"],
        "updated": days[-1][0],
    }


def day(date):
    return f"{date.day} {date:%b %Y}"


def axis(top):
    """Round tick values from zero to just past `top`, four at most."""
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000):
        if top / step <= 3:
            return [i * step for i in range(math.ceil(top / step) + 1)]
    return [0, top]


def column(x, width, base, height):
    """A column with a rounded top and a square foot."""
    if height <= 0:
        return ""
    r = min(4, width / 2, height)
    top = base - height
    return (
        f"M{x:.1f} {base:.1f}V{top + r:.1f}Q{x:.1f} {top:.1f} {x + r:.1f} {top:.1f}"
        f"H{x + width - r:.1f}Q{x + width:.1f} {top:.1f} {x + width:.1f} {top + r:.1f}V{base:.1f}Z"
    )


def columns(values, left, right, top, height, fs, labels, centred, pulse_last=False, reference=None):
    ticks = axis(max(values) or 1)
    base = top + height

    def y(value):
        return base - value / ticks[-1] * height

    out = []
    for tick in ticks:
        out.append(
            f'<path d="M{left} {y(tick):.1f}H{right}" stroke="{BASE if tick == 0 else EDGE}"/>'
            f'<text class="m n" x="{left - 8}" y="{y(tick) + fs * 0.35:.1f}" text-anchor="end">{tick:,}</text>'
        )

    slot = (right - left) / len(values)
    width = min(24, slot - max(2, slot * 0.3))
    xs = [left + i * slot + (slot - width) / 2 for i in range(len(values))]
    paths = [column(x, width, base, base - y(v)) for x, v in zip(xs, values)]
    last = paths.pop() if pulse_last else ""
    out.append(f'<path class="d" d="{"".join(paths)}"/>')
    if last:
        out.append(f'<path class="d now" d="{last}"/>')

    if reference is not None:
        out.append(
            f'<path class="ref" d="M{left} {y(reference):.1f}H{right}"/>'
            f'<text class="m" x="{right + 8}" y="{y(reference) + fs * 0.35:.1f}">avg {reference:.0f}</text>'
        )

    peak = max(range(len(values)), key=values.__getitem__)
    out.append(
        f'<text class="t n" x="{xs[peak] + width / 2:.1f}" y="{y(values[peak]) - 7:.1f}" '
        f'text-anchor="middle">{values[peak]:,}</text>'
    )
    for i, label in labels:
        x = xs[i] + width / 2 if centred else xs[i]
        anchor = ' text-anchor="middle"' if centred else ""
        out.append(f'<text class="m" x="{x:.1f}" y="{base + fs + 8:.1f}"{anchor}>{label}</text>')
    return "".join(out)


def month_labels(starts, every):
    changes = [i for i in range(1, len(starts)) if starts[i].month != starts[i - 1].month]
    if not changes or changes[0] >= 3:
        changes.insert(0, 0)
    return [(i, f"{starts[i]:%b}") for i in changes if (starts[i].month - 1) % every == 0]


def draw(s, L):
    W, pad, fs, ft = L["W"], L["pad"], L["fs"], L["ft"]
    out = []
    peak = max(range(len(s["weekly"])), key=s["weekly"].__getitem__)
    busiest = max(range(7), key=s["weekday"].__getitem__)

    # Tab bar, like the editor in the header image.
    tab = L["tab"]
    out.append(
        f'<text class="mono" x="{pad}" y="{tab * 0.64:.0f}" style="font-size:{fs + 1}px" fill="#6fd3ff">Performance</text>'
        f'<text class="m" x="{W - pad}" y="{tab * 0.64:.0f}" text-anchor="end">updated {day(s["updated"])}</text>'
        f'<path d="M2 {tab}H{W - 2}" stroke="{EDGE}" stroke-width="2"/>'
        f'<path d="M2 {tab}H{pad + (fs + 1) * 7.4:.0f}" stroke="#54c5f8" stroke-width="3"/>'
    )
    y = tab + pad * 0.8

    # Stat tiles.
    tiles = [
        ("Contributions", s["total"], "in the past year"),
        ("Active days", s["active"], f"of the past {s['days']}"),
        ("Merged PRs", s["merged"], "public, all time"),
        ("Stars", s["stars"], "on my own repos"),
    ]
    per_row, gap, fv = L["tiles"], 14, L["fv"]
    tile_w = (W - 2 * pad - gap * (per_row - 1)) / per_row
    tile_h = fs * 2 + fv + 50
    for i, (label, value, note) in enumerate(tiles):
        x = pad + (i % per_row) * (tile_w + gap)
        top = y + (i // per_row) * (tile_h + gap)
        out.append(
            f'<rect x="{x:.1f}" y="{top:.1f}" width="{tile_w:.1f}" height="{tile_h:.1f}" rx="10" '
            f'fill="{CARD}" stroke="{EDGE}"/>'
            f'<text class="m" x="{x + 16:.1f}" y="{top + 14 + fs:.1f}">{label}</text>'
            f'<text class="t h" x="{x + 16:.1f}" y="{top + 25 + fs + fv * 0.86:.1f}" style="font-size:{fv}px">{value:,}</text>'
            f'<text class="m" x="{x + 16:.1f}" y="{top + tile_h - 14:.1f}">{note}</text>'
        )
    rows = math.ceil(len(tiles) / per_row)
    y += rows * tile_h + (rows - 1) * gap + pad

    # Contributions per week.
    out.append(f'<text class="t h" x="{pad}" y="{y + ft:.1f}" style="font-size:{ft}px">Contributions per week</text>')
    note = "The last bar is this week, still in progress." if s["partial"] else ""
    if L["stack_notes"]:
        y += ft + 8
        out.append(f'<text class="m" x="{pad}" y="{y + fs:.1f}">{note}</text>')
        y += fs
    else:
        out.append(f'<text class="m" x="{W - pad}" y="{y + ft:.1f}" text-anchor="end">{note}</text>')
        y += ft
    y += fs + 22
    left, right = pad + L["gutter"], W - pad - L["gutter"] - 22
    out.append(columns(
        s["weekly"], left, right, y, L["plot"], fs, month_labels(s["starts"], L["months"]),
        centred=False, pulse_last=s["partial"], reference=s["average"],
    ))
    y += L["plot"] + fs + 8 + pad

    # Repos by stack, then contributions by weekday. Side by side when there is room.
    two = L["two_columns"]
    half = (W - 2 * pad - 40) / 2 if two else W - 2 * pad
    out.append(
        f'<text class="t h" x="{pad}" y="{y + ft:.1f}" style="font-size:{ft}px">My {s["repos"]} public repos by stack</text>'
    )
    row_y = y + ft + 18
    label_w, thick, row_h = L["label"], L["thick"], L["row"]
    longest = half - label_w - fs * 2.4
    most = max(count for _, count in s["stacks"])
    for i, (name, count) in enumerate(s["stacks"]):
        top = row_y + i * row_h
        length = max(2, count / most * longest)
        r = min(4, thick / 2, length)
        x0, x1 = pad + label_w, pad + label_w + length
        out.append(
            f'<text class="t" x="{pad}" y="{top + thick / 2 + fs * 0.35:.1f}">{name}</text>'
            f'<path class="d" d="M{x0} {top:.1f}H{x1 - r:.1f}Q{x1:.1f} {top:.1f} {x1:.1f} {top + r:.1f}'
            f'V{top + thick - r:.1f}Q{x1:.1f} {top + thick:.1f} {x1 - r:.1f} {top + thick:.1f}H{x0}Z"/>'
            f'<text class="t n" x="{x1 + 8:.1f}" y="{top + thick / 2 + fs * 0.35:.1f}">{count}</text>'
        )
    stacks_end = row_y + len(s["stacks"]) * row_h

    if two:
        wx, wy = pad + half + 40, y
    else:
        wx, wy = pad, stacks_end + pad
    out.append(f'<text class="t h" x="{wx:.1f}" y="{wy + ft:.1f}" style="font-size:{ft}px">Contributions by weekday</text>')
    plot_top = wy + ft + fs + 22
    plot_h = (stacks_end - row_h + thick - fs - 8 - plot_top) if two else L["plot"]
    out.append(columns(
        s["weekday"], wx + L["gutter"], wx + half, plot_top, plot_h, fs,
        list(enumerate(WEEKDAYS)), centred=True,
    ))
    H = round(max(stacks_end, plot_top + plot_h + fs + 8) + pad)

    stacks = ", ".join(f"{name} {count}" for name, count in s["stacks"])
    desc = (
        f'{s["total"]:,} contributions in the past year, on {s["active"]} of {s["days"]} days. '
        f'Busiest week: {s["weekly"][peak]} contributions, the week of {day(s["starts"][peak])}. '
        f'Average: {s["average"]:.0f} a week. {s["merged"]} merged public pull requests. '
        f'{s["stars"]} stars across {s["repos"]} public repos. Repos by stack: {stacks}. '
        f'Busiest weekday: {WEEKDAYS[busiest]}, with {s["weekday"][busiest]} contributions.'
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">
  <title id="t">{LOGIN} on GitHub: activity over the past year</title>
  <desc id="d">{desc}</desc>
  <style>
    text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; font-size: {fs}px; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; }}
    .t {{ fill: #e6eef5 }}
    .m {{ fill: #9fb4c7 }}
    .h {{ font-weight: 600 }}
    .n {{ font-variant-numeric: tabular-nums }}
    .d {{ fill: {BAR} }}
    .ref {{ stroke: #9fb4c7; stroke-width: 1.5; stroke-dasharray: 6 4; fill: none }}
    @keyframes now {{ 50% {{ opacity: .35 }} }}
    .now {{ animation: now 1.8s ease-in-out infinite }}
    @media (prefers-reduced-motion: reduce) {{ .now {{ animation: none }} }}
  </style>
  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="14" fill="{BG}" stroke="{EDGE}" stroke-width="2"/>
  {"".join(out)}
</svg>
"""


WIDE = dict(W=960, pad=28, fs=14, ft=16, fv=32, tab=44, tiles=4, gutter=36, plot=150, months=1,
            stack_notes=False, two_columns=True, label=76, thick=16, row=30)
NARROW = dict(W=480, pad=20, fs=18, ft=21, fv=40, tab=56, tiles=2, gutter=40, plot=180, months=2,
              stack_notes=True, two_columns=False, label=92, thick=20, row=38)

if __name__ == "__main__":
    summary = summarise(fetch())
    OUT.mkdir(exist_ok=True)
    (OUT / "stats.svg").write_text(draw(summary, WIDE))
    (OUT / "stats-mobile.svg").write_text(draw(summary, NARROW))
    print(json.dumps({k: v for k, v in summary.items() if k not in ("starts", "weekly")}, default=str))
