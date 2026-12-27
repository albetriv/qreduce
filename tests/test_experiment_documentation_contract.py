"""Editorial and CLI documentation contract; no solver execution required."""

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "docs" / "experiments"
EXECUTABLE = {
    "portfolio-mv": "qreduce.experiments.portfolio_mv",
    "portfolio-sr": "qreduce.experiments.portfolio_sr",
    "facility-location": "qreduce.experiments.facility_location",
    "pianificazione-audit-interni": "qreduce.experiments.internal_audit",
}
PROPOSALS = (
    "asset-liability-management", "cessione-crediti-deteriorati",
    "riassicurazione-passiva",
)
NAMES = (*EXECUTABLE, *PROPOSALS)
FLAG = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")


@pytest.mark.parametrize(("name", "url"), [
    ("portfolio-mv", "https://arxiv.org/abs/2607.01037"),
    ("portfolio-sr", "https://doi.org/10.3390/quantum6020018"),
])
def test_required_paper_reference_in_source(name, url):
    assert url in section(source(name), "Riferimenti")


def source(name):
    return (GUIDES / f"{name}.md").read_text(encoding="utf-8")


def section(text, number):
    heading = rf"{number}\. [^\n]+" if isinstance(number, int) else rf"\d+\. {re.escape(number)}"
    match = re.search(rf"(?ms)^## {heading}\n(.*?)(?=^## |\Z)", text)
    assert match, f"missing section {number}"
    return match.group(1)


def validate_math_delimiters(text, name, *, require_block=False):
    """Check the guides' math delimiters without interpreting LaTeX."""
    in_fence = False
    block_start = None
    block_content = False
    blocks = 0
    for line_number, line in enumerate(text.splitlines(), 1):
        location = f"{name}:{line_number}"
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        # Ignore ordinary inline code, but not GitHub's $`math`$ form.
        clean = re.sub(r"\$`([^`]+)`\$", lambda match: f"${match.group(1)}$", line)
        clean = re.sub(r"(`+)(?!`)(.*?)(?<!`)\1(?!`)", "", clean)
        assert not re.search(r"\\[()\[\]]", clean), f"{location}: obsolete delimiter"
        if clean.strip() == "$$":
            if block_start is None:
                block_start = line_number
                block_content = False
            else:
                assert block_content, f"{location}: empty block from line {block_start}"
                blocks += 1
                block_start = None
            continue
        if block_start is not None:
            block_content |= bool(clean.strip())
            continue
        # A backslash escapes a literal dollar; paired backslashes do not.
        dollars = re.findall(r"(?<!\\)(?:\\\\)*\$", clean)
        assert len(dollars) % 2 == 0, f"{location}: unpaired inline dollar"
        assert "$$" not in clean, f"{location}: block delimiter must occupy its own line"
    assert block_start is None, f"{name}:{block_start}: unclosed block"
    if require_block:
        assert blocks, f"{name}: missing math block"


@pytest.mark.parametrize(("text", "error"), [
    ("inline $x$ and $`y`$; literal \\$5; code `\\(x\\)`", None),
    ("$$\n\\begin{aligned}\nx &= 1\n\\end{aligned}\n$$", None),
    ("$$\nx", "unclosed block"),
    ("$$\n\n$$", "empty block"),
    (r"old \(x\)", "obsolete delimiter"),
    ("orphan $x", "unpaired inline dollar"),
])
def test_math_delimiter_validation(text, error):
    if error:
        with pytest.raises(AssertionError, match=error):
            validate_math_delimiters(text, "example")
    else:
        validate_math_delimiters(text, "example")


@pytest.mark.parametrize("name", NAMES)
def test_section_structure_and_formulation(name):
    text = source(name)
    assert len(re.findall(r"(?m)^# .+", text)) == 1
    headings = re.findall(r"(?m)^## (.+)$", text)
    expected = ["Descrizione del problema", "Formulazione matematica"]
    if name in EXECUTABLE:
        expected.append("Costruzione del grafo di riduzione")
    expected.extend(("CLI unificata", "Parametri", "Directory degli artifact"))
    assert [int(heading.split(". ", 1)[0]) for heading in headings] == list(range(1, len(headings) + 1))
    headings = [heading.split(". ", 1)[1] for heading in headings]
    assert headings[:len(expected)] == expected
    assert headings[len(expected):] in (["Riferimenti"], ["Note specifiche", "Riferimenti"])
    math = section(text, 2)
    validate_math_delimiters(text, name)
    validate_math_delimiters(math, name, require_block=True)
    assert not re.search(r"(?m)^```", math.split("\n### ", 1)[0])
    subsections = re.findall(r"(?m)^### (\d+)\.(\d+)\b", section(text, "Parametri"))
    assert all(int(major) == headings.index("Parametri") + 1 and int(minor) == i
               for i, (major, minor) in enumerate(subsections, 1))


@pytest.mark.parametrize("name", NAMES)
def test_cli_and_artifact_contract(name):
    text = source(name)
    cli = section(text, "CLI unificata").strip()
    artifacts = section(text, "Directory degli artifact")
    if name in EXECUTABLE:
        assert cli.startswith(f"```bash\npoetry run python -m {EXECUTABLE[name]} --action run --help\n")
        # Additional examples are allowed after the canonical help command.
        assert text.count("```") >= 2 and text.count("```") % 2 == 0
        assert "--output-root" in artifacts
        root = {"portfolio-mv": "portfolio_mv", "portfolio-sr": "portfolio_sr",
                "facility-location": "facility_location", "pianificazione-audit-interni": "internal_audit"}[name]
        assert f"outputs/{root}" in artifacts
    else:
        assert cli == "Non disponibile: l’esperimento non è ancora eseguibile."
        assert "Non applicabile: l’esperimento non produce ancora artifact." in artifacts
        assert not FLAG.search(text)
        assert "```" not in text
        assert re.search(r"non (?:è |sono )?ancora eseguibil", section(text, 1), re.IGNORECASE)


@pytest.mark.parametrize("name,module", EXECUTABLE.items())
def test_documented_options_match_executed_help(name, module):
    result = subprocess.run(
        [sys.executable, "-m", module, "--action", "run", "--help"], cwd=ROOT,
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
    help_flags = set(FLAG.findall(result.stdout))
    # Table names, not prose mentions: the latter cannot hide omissions.
    guide = source(name)
    tables = section(guide, "Parametri") + section(guide, "CLI unificata")
    names = re.findall(r"(?m)^\|\s*([^|]+)\|", tables)
    documented = set(FLAG.findall("\n".join(names)))
    assert help_flags == documented, (
        f"{name}: missing from guide: {sorted(help_flags - documented)}; "
        f"not in help: {sorted(documented - help_flags)}"
    )
    if name in {"facility-location", "pianificazione-audit-interni"}:
        assert "--instance" in help_flags & documented


@pytest.mark.parametrize("name", NAMES)
def test_pragmatic_editorial_exclusions(name):
    text = source(name)
    # Experiment guides may link notebooks and include commands for specific tasks.
    forbidden = [r"\bpip install\b", r"\bpoetry install\b"]
    for pattern in forbidden:
        assert not re.search(pattern, text, re.IGNORECASE), (name, pattern)
    assert not re.search(r"(?m)^\s*[├└│]", section(text, "Directory degli artifact"))


@pytest.mark.parametrize("name", NAMES)
def test_local_markdown_links_and_anchors(name):
    text = source(name)
    for target in re.findall(r"(?<!!)\[[^\]]+\]\(([^\s)]+)(?:\s+[^)]*)?\)", text):
        url = urlsplit(target)
        if url.scheme or url.netloc or target.startswith("//"):
            continue
        path = (GUIDES / unquote(url.path)).resolve() if url.path else GUIDES / f"{name}.md"
        assert path.is_file(), f"{name}: missing {target}"
        if url.fragment and path.suffix == ".md":
            headings = re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", path.read_text(encoding="utf-8"))
            slugs = [re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings]
            assert unquote(url.fragment) in slugs, f"{name}: missing anchor {target}"
