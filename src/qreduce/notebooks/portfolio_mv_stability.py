"""Visualize saved portfolio MV stability comparisons without running a solver."""

from qreduce.experiments.portfolio_mv.stability import (
    ABS_TOL,
    AXES,
    MAX_RELATIVE_WORSENING,
    MIN_REDUCTION,
)
from qreduce.status import ClassicalSolverStatus


def _scatter_outcomes(ax, rows, key, x_key):
    groups = (
        ("Criteri superati", "tab:blue", "o", lambda r: r["meets_criteria"]),
        ("Criteri non superati", "tab:orange", "o", lambda r: r["objective_delta"] is not None and not r["meets_criteria"]),
        ("Esito non confrontabile", "tab:red", "x", lambda r: r["objective_delta"] is None),
    )
    for label, color, marker, include in groups:
        measured = [row for row in rows if row[key] is not None and include(row)]
        if measured:
            ax.scatter([row[x_key] for row in measured], [row[key] for row in measured],
                       color=color, marker=marker, label=label, zorder=3)
    unavailable = [row for row in rows if row[key] is None]
    if unavailable:
        ax.scatter([row[x_key] for row in unavailable], [0.97] * len(unavailable),
                   transform=ax.get_xaxis_transform(), color="tab:red", marker="x",
                   label="Valore assente (marker in alto)", zorder=3)
    ax.grid(axis="y", alpha=0.25)


def plot_stability(baseline: dict, rows: list[dict], *, xlabel: str = "Soglia di correlazione assoluta"):
    """Plot measured values and distinguish missing or non-comparable points."""
    import matplotlib.pyplot as plt

    reference = abs(baseline["objective"])
    absolute_only = reference <= ABS_TOL
    objective_key = "objective_delta" if absolute_only else "objective_delta_pct"
    objective_limit = ABS_TOL if absolute_only else 100 * (MAX_RELATIVE_WORSENING + ABS_TOL / reference)
    figure, (size_ax, objective_ax) = plt.subplots(2, 1, sharex=True, figsize=(9, 6), layout="constrained")
    _scatter_outcomes(size_ax, rows, "reduction_pct", "threshold")
    _scatter_outcomes(objective_ax, rows, objective_key, "threshold")
    size_ax.axhline(100 * MIN_REDUCTION, color="0.4", linestyle="--", label="Minimo richiesto")
    size_ax.set_ylabel("Riduzione variabili libere (%)")
    objective_ax.axhline(0, color="0.65", linewidth=1)
    objective_ax.axhline(objective_limit, color="0.4", linestyle="--", label="Massimo peggioramento ammesso")
    objective_ax.set_ylabel("Scostamento da baseline" if absolute_only else "Scostamento da baseline (%)")
    objective_ax.set_xlabel(xlabel)
    objective_ax.set_xticks([row["threshold"] for row in rows], [f"{row['threshold']:.2f}" for row in rows])
    for ax in (size_ax, objective_ax):
        ax.legend(loc="upper left", bbox_to_anchor=(1, 1))
    return figure, (size_ax, objective_ax)


def plot_axis(name: str, rows: list[dict], *, axes_config=AXES):
    """Plot one sweep, separating relative and near-zero absolute comparisons."""
    import matplotlib.pyplot as plt

    modes = {row["comparison_mode"] for row in rows}
    plot_relative = "relative" in modes or "absolute" not in modes
    plot_absolute = "absolute" in modes
    count = 2 + plot_relative + plot_absolute
    figure, axes = plt.subplots(count, 1, sharex=True, figsize=(10, 2.45 * count), layout="constrained")
    domain_ax, size_ax, *objective_axes = axes
    # Keep the domain counts visually distinct from the outcome markers.
    for key, label, marker, face, size in (
        ("mis_assets", "Proposti dal MIS (prima del tetto)", "D", "none", 72),
        ("retained_assets", "Trattenuti nel residuo", "s", "0.25", 24),
    ):
        measured = [row for row in rows if row[key] is not None]
        domain_ax.scatter(
            [row["value"] for row in measured], [row[key] for row in measured],
            marker=marker, facecolors=face, edgecolors="0.25", s=size, label=label,
        )
    domain_ax.set_ylabel("Numero di asset")
    domain_ax.grid(axis="y", alpha=0.25)

    _scatter_outcomes(size_ax, rows, "reduction_pct", "value")
    size_ax.axhline(100 * MIN_REDUCTION, color="0.4", linestyle="--", label="Minimo richiesto")
    size_ax.set_ylabel("Riduzione variabili libere (%)")

    if plot_relative:
        ax = objective_axes.pop(0)
        relative = [row for row in rows if row["comparison_mode"] != "absolute"]
        _scatter_outcomes(ax, relative, "objective_delta_pct", "value")
        ax.axhline(0, color="0.65", linewidth=1)
        ax.axhline(100 * MAX_RELATIVE_WORSENING, color="0.4", linestyle="--", label="Limite nominale (escl. tolleranza)")
        ax.set_ylabel("Scostamento da baseline (%)")
    if plot_absolute:
        ax = objective_axes.pop(0)
        absolute = [row for row in rows if row["comparison_mode"] == "absolute" or not plot_relative]
        _scatter_outcomes(ax, absolute, "objective_delta", "value")
        ax.axhline(0, color="0.65", linewidth=1)
        ax.axhline(ABS_TOL, color="0.4", linestyle="--", label="Tolleranza assoluta")
        ax.set_ylabel("Scostamento da baseline (assoluto)")

    axis = axes_config[name]
    axes[-1].set_xlabel(axis.label)
    axes[-1].set_xticks([row["value"] for row in rows], [f"{row['value']:g}" for row in rows])
    for ax in axes:
        ax.axvline(axis.center, color="0.85", linewidth=1, zorder=0)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="upper left", bbox_to_anchor=(1, 1))
    return figure, axes


def _solver_optimum_label(status: str | None) -> str:
    if status in (None, ClassicalSolverStatus.NOT_RUN, ClassicalSolverStatus.UNAVAILABLE):
        return "—"
    return "Sì" if status == ClassicalSolverStatus.OPTIMAL else "No"


def display_axis(name: str, rows: list[dict], *, axes_config=AXES) -> None:
    """Display status, objective and counts for both sides of each comparison."""
    import matplotlib.pyplot as plt
    import pandas as pd
    from IPython.display import display

    frame = pd.DataFrame(rows).set_index("value")
    optimum = "Ottimo raggiunto"
    frame[optimum] = frame["solver_status"].map(_solver_optimum_label)
    frame[f"baseline_{optimum}"] = frame["baseline_solver_status"].map(_solver_optimum_label)
    fields = ["run_id", "run_status", optimum, "gap", "postcheck", "objective", "diagnostic"]
    distinct_refs = frame.drop_duplicates("baseline_run_id")
    reference = distinct_refs[[f"baseline_{field}" for field in fields]].rename(
        columns={f"baseline_{field}": field for field in fields}
    ).set_index("run_id")
    display(reference.style.set_caption("Baseline classiche").format({"objective": "{:.11f}"}, na_rep="—"))
    display(frame[[*fields, "baseline_run_id"]].style.set_caption("Run ridotti e baseline abbinate").format(
        {"objective": "{:.11f}"}, na_rep="—"))
    overlap = [] if name == "seed" else ["domain_overlap_pct"]
    display(frame[["original_counts", "residual_counts", "graph_edges", "mis_assets", "retained_assets", *overlap,
                   "reduction_pct", "objective_delta", "objective_delta_pct", "meets_criteria"]].style.format(
        {"graph_edges": "{:.0f}", "mis_assets": "{:.0f}", "retained_assets": "{:.0f}", "reduction_pct": "{:.1f}",
         "domain_overlap_pct": "{:.1f}",
         "objective_delta": "{:+.3e}", "objective_delta_pct": "{:+.6f}"}, na_rep="—"))
    plot_axis(name, rows, axes_config=axes_config)
    plt.show()


def display_overview(sweeps: dict[str, list[dict]], *, axes_config=AXES) -> None:
    """Show how many measurements are comparable and how many pass both criteria."""
    import pandas as pd
    from IPython.display import display

    rows = []
    for name, points in sweeps.items():
        comparable = [point for point in points if point["objective_delta"] is not None
                      and point["reduction_pct"] is not None]
        passed = [point for point in comparable if point["meets_criteria"]]
        rows.append({
            "Asse": axes_config[name].label, "Punti": len(points), "Confrontabili": len(comparable),
            "Criteri superati": len(passed),
            "Valori che superano entrambi i criteri": ", ".join(f"{point['value']:g}" for point in passed) or "—",
        })
    display(pd.DataFrame(rows).set_index("Asse"))