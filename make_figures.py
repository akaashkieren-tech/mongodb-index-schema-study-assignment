import json, matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
R = json.load(open("results.json"))
plt.rcParams.update({"font.family": "serif", "font.size": 8})
def save(n): plt.tight_layout(); plt.savefig(n, dpi=300); plt.close()
fig, ax = plt.subplots(figsize=(3.4, 4.2)); ax.axis("off"); ax.set_xlim(0, 1); ax.set_ylim(0, 7)
steps = ["1. Define problem and objectives", "2. Review 20 studies (2021–2026)",
 "3. Generate seeded order data\n(10k, 100k, 500k documents)", "4. Configure MongoDB 8.0\n(indexes, schemas, validator, roles)",
 "5. Run experiments E1–E5\n(latency, throughput, storage, access)", "6. Validate (repeat trials, explain())", "7. Analyse and recommend"]
for i, s in enumerate(steps):
    y = 6.5 - i
    ax.add_patch(FancyBboxPatch((.07, y - .32), .86, .64, boxstyle="round,pad=0.02", fc="#eef2f7", ec="black", lw=.8))
    ax.text(.5, y, s, ha="center", va="center")
    if i < 6: ax.annotate("", (.5, y - .66), (.5, y - .34), arrowprops=dict(arrowstyle="->"))
save("fig_flow.png")
fig, axs = plt.subplots(2, 1, figsize=(3.4, 3.9), sharex=True)
for ax, q in zip(axs, ("Q1", "Q2")):
    for name, m in (("none", "o"), ("single", "s"), ("compound", "^")):
        p = [r for r in R["index"] if r["q"] == q and r["index"] == name]
        ax.plot([r["n"] for r in p], [r["median"] for r in p], marker=m, label=name)
    ax.set_xscale("log"); ax.set_yscale("log"); ax.set_title(q); ax.set_ylabel("Median latency (ms)"); ax.grid(alpha=.3)
axs[0].legend(); axs[1].set_xlabel("Documents in collection"); save("fig_latency.png")
fig, ax = plt.subplots(figsize=(3.4, 2.2)); w = R["write"]
ax.bar(list(w), [v["mean"] / 1000 for v in w.values()], yerr=[v["sd"] / 1000 for v in w.values()], capsize=4, color="#4a6fa5")
ax.set_ylabel("Inserts per second (thousands)"); ax.set_xlabel("Index strategy"); save("fig_write.png")
