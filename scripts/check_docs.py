"""Check document links, coverage and consistency from the repository root."""

import re
from pathlib import Path

docs = {
    name: Path("docs", name + ".md").read_text()
    for name in (
        "vision",
        "mvp",
        "architecture",
        "roadmap",
        "evaluation",
        "document-engines",
    )
}
for path in [
    Path("README.md"),
    Path("TODOS.md"),
    *(Path("docs", n + ".md") for n in docs),
]:
    text = path.read_text()
    assert all(line == line.rstrip() for line in text.splitlines()), path
    for ref in re.findall(r"\]\(([^)]+)\)", text):
        if "://" in ref:
            continue
        name, _, fragment = ref.partition("#")
        target = path.parent / name if name else path
        assert target.is_file(), (path, ref)
        if fragment:
            headings = re.findall(r"^#+ (.+)$", target.read_text(), re.M)
            assert fragment in {
                re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings
            }, (path, ref)
ids = re.findall(r"^\| ([A-Z]+-\d{3}) ", docs["mvp"], re.M)
assert ids and len(ids) == len(set(ids))
assert set(ids) == set(re.findall(r"\b[A-Z]+-\d{3}\b", docs["roadmap"]))
assert re.findall(r"^\| D(\d+) ", docs["mvp"], re.M) == list("123456789")
for doc in ("roadmap", "evaluation"):
    stages = re.findall(r"^\| (M1[a-d]|M2) ", docs[doc], re.M)
    assert stages == ["M1a", "M1b", "M1c", "M1d", "M2"], doc
groups = {"M5b": "245", "M5c": "1368", "M5d": "79"}
assert re.findall(r"^\| Prototype D(\d+) ", docs["mvp"], re.M) == list(groups["M5b"])
for stage, expected in groups.items():
    assert "| " + stage + " ·" in docs["roadmap"]
    assert re.findall(
        r"^\| " + stage + r" \| D(\d+) ", docs["evaluation"], re.M
    ) == list(expected)
print("Checked eight documents,", len(ids), "requirements and nine discovery types")
