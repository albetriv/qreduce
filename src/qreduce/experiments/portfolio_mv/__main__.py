"""Command-line entry point for the mean-variance portfolio experiment."""

from qreduce.experiments import cli


def main(argv: list[str] | None = None) -> int:
    """Run the shared CLI with the Portfolio MV capabilities."""
    return cli.main("portfolio_mv", argv=argv)


if __name__ == "__main__":
    raise SystemExit(main())
