"""Print results.json as a plain table (Markdown)."""
import json
import sys
from pathlib import Path

doc = json.loads((Path(__file__).parent / "results.json").read_text())


def line(name, m):
    cells = []
    for s in ("2025", "2026"):
        b = m["seasons"].get(s) or {}
        if b.get("status") != "scored":
            cells.append("unavailable | | | ")
            continue
        g = b.get("brierGain90", ["", ""])
        cells.append(f"{b['n']} | {b['brier']:.5f} vs {b['brierAnchor']:.5f} | {b['logLoss']:.5f} vs {b['logLossAnchor']:.5f} | {b.get('brierGain', 0):+.5f} [{g[0]:+.5f},{g[1]:+.5f}] {'WIN' if b.get('beatsAnchor') else ''}")
    return f"| {name} | " + " | ".join(cells) + f" | {'YES' if m.get('winsBothSeasons') else 'no'} |"


head = "| method | 2025 n | 2025 Brier (vs anchor) | 2025 log loss | 2025 Brier gain [90%] | 2026 n | 2026 Brier | 2026 log loss | 2026 Brier gain [90%] | both? |\n|---|---|---|---|---|---|---|---|---|---|"
out = []
for market, block in doc["markets"].items():
    out.append(f"\n### {market} (anchor: Pinnacle latest pre-kickoff where saved, else nflverse consensus close)\n")
    out.append(head)
    for name, m in block.items():
        out.append(line(name, m))
for market in ("cover", "win", "total"):
    out.append(f"\n### timing: {market} (ESPN same-provider open and close)\n")
    out.append(head)
    for name, m in doc["timing"][market].items():
        out.append(line(name, m))
out.append("\n### props\n")
for s, b in doc["props"]["seasons"].items():
    out.append(f"{s}: {json.dumps(b)}")
text = "\n".join(out)
print(text)
if len(sys.argv) > 1:
    Path(sys.argv[1]).write_text(text + "\n")
