"""Графики прогона и сравнения без графического интерфейса."""

from io import BytesIO
from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

BLUE = "#2455a6"
TEAL = "#00786d"
RUST = "#b34824"


def chart(ylabel: str, minutes: bool = True):
    fig = Figure(figsize=(9, 3.8), layout="constrained", facecolor="#fbfcfe")
    ax = fig.subplots()
    ax.set_facecolor("#fbfcfe")
    ax.set_ylabel(ylabel)
    if minutes:
        ax.set_xlabel("Модельная минута")
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#d9e2ec")
    ax.spines[["top", "right"]].set_visible(False)
    return fig, ax


def finish(fig: Figure, ax, output: Path | BytesIO) -> None:
    ax.set_ylim(bottom=0)
    ax.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.01),
        frameon=False,
        ncol=2 if len(ax.lines) <= 4 else 1,
        fontsize=9,
    )
    fig.savefig(output, format="png", dpi=135, bbox_inches="tight")


def plot_run(directory: Path, metrics: dict, series: dict, latencies: list[float]) -> None:
    folder = directory / "plots"
    folder.mkdir(exist_ok=True)
    x = [i + 0.5 for i in range(len(series["target"]))]
    fig, ax = chart("Запросы/с")
    ax.plot(x, series["target"], "--", color=BLUE, label="План")
    ax.plot(x, series["actual"], "o-", color=TEAL, label="Факт")
    right = ax.twinx()
    right.set_ylabel("Экземпляры", color=RUST)
    right.yaxis.set_major_locator(MaxNLocator(integer=True))
    line = right.step(*zip(*series["instances"]), where="post", color=RUST)[0]
    right.set_ylim(0, max(line.get_ydata()) + 1)
    ax.plot([], [], color=RUST, label="Экземпляры")
    if series["warmup"]:
        ax.axvspan(0, min(series["warmup"], len(x)), color=BLUE, alpha=0.07, label="Прогрев")
    finish(fig, ax, folder / "load_vs_time.png")
    fig, ax = chart("Время отклика, мс")
    ax.plot(x, series["p95"], "o-", color=BLUE, label="p95")
    ax.axhline(metrics["slo_ms"], color=RUST, linestyle="--", label="SLO")
    ax.set_xlim(0, len(x))
    if series["warmup"]:
        ax.axvspan(0, min(series["warmup"], len(x)), color=BLUE, alpha=0.07, label="Прогрев")
    finish(fig, ax, folder / "latency_vs_time.png")
    fig, ax = chart("Число ответов", False)
    ax.set_xlabel("Время отклика, мс")
    ax.hist(latencies, bins=40, color=TEAL, edgecolor="white", label="Ответы HTTP 200")
    ax.axvline(metrics["slo_ms"], color=RUST, linestyle="--", label="SLO")
    finish(fig, ax, folder / "latency_hist.png")


def comparison_plot(runs: list[dict], latency: bool) -> bytes:
    fig, ax = chart("Время отклика, мс" if latency else "Экземпляры")
    for run in runs:
        series = run["series"]
        label = run["metrics"]["run_id"]
        if latency:
            ax.plot([i + 0.5 for i in range(len(series["p95"]))], series["p95"], "o-", label=label)
        else:
            ax.step(*zip(*series["instances"]), where="post", label=label)
            ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    if latency:
        for slo in sorted({run["metrics"]["slo_ms"] for run in runs}):
            ax.axhline(slo, linestyle="--", color=RUST, label=f"SLO {slo} мс")
    buffer = BytesIO()
    finish(fig, ax, buffer)
    return buffer.getvalue()
