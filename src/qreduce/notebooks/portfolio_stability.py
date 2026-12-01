"""Present the saved correlation sweeps for the selected portfolio cases."""

from qreduce.experiments.portfolio_stability import SWEEPS, load_correlation_sweep
from qreduce.notebooks.portfolio_mv_stability import plot_stability


def display_correlation_sweep(outputs, name: str) -> None:
    """Display one baseline, its point table, and both requested plots."""
    import matplotlib.pyplot as plt
    import pandas as pd
    from IPython.display import display

    reference, rows = load_correlation_sweep(outputs, name)
    certification = "ottimo secondo il solutore sul modello completo" if reference["solver_certified"] else "riferimento empirico"
    print(f"Baseline {reference['run_id']} — {certification}; run {reference['run_status']}; "
          f"solutore {reference['solver_status']}; gap {reference['gap']}; "
          f"postcheck {reference['postcheck']}; obiettivo {reference['objective']:.11g}")
    columns = {
        "threshold": "Soglia", "run_status": "Run", "solver_status": "Solutore", "gap": "Gap",
        "postcheck": "Ammissibile", "objective": "Obiettivo", "original_counts": "Originali (B/I/C)",
        "residual_counts": "Residue (B/I/C)", "reduction_pct": "Riduzione %", "objective_delta": "Delta obiettivo",
        "objective_delta_pct": "Delta %", "meets_criteria": "Criteri superati", "diagnostic": "Note",
    }
    table = pd.DataFrame(rows)[list(columns)].rename(columns=columns).set_index("Soglia")
    display(table.style.format({"Obiettivo": "{:.11g}", "Riduzione %": "{:.2f}",
                                "Delta obiettivo": "{:+.3e}", "Delta %": "{:+.6f}"}, na_rep="—"))
    plot_stability(reference, rows, xlabel=SWEEPS[name].label)
    plt.show()