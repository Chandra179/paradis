"""Exercise the built CLI on CPU without model downloads."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    book = root / "fixture.pdf"
    subprocess.run(
        [sys.executable, Path(__file__).with_name("fixture.py"), book], check=True
    )

    def run(out, *options, success=True):
        result = subprocess.run(
            ["target/debug/paradis", "extract", book, "--output", out, *options],
            check=False,
        )
        assert (result.returncode == 0) == success

    run(root / "bad-route", "--routing", "content", success=False)
    run(
        root / "bad-ocr",
        "--mode",
        "adaptive",
        "--ocr",
        "tesseract",
        "--routing",
        "content",
        success=False,
    )
    run(
        root / "missing-route",
        "--mode",
        "adaptive",
        "--ocr",
        "paddle",
        "--routing",
        "content",
        "--models",
        root / "empty",
        success=False,
    )
    out = root / "native"
    run(out)
    assert book.read_bytes() == (out / "source.pdf").read_bytes()
    assert (
        read(next((out / "tables").glob("*.json")))["block"]["content"][2][2] == "($8M)"
    )
    assert read(out / "pages/00002.json")["warnings"]
    manifest = out / "document.json"
    doc = read(manifest)
    assert doc["complete"] and len(doc["pages"]) == 4
    # Simulate an interruption just after the second atomic page commit.
    doc.update(complete=False, pages=doc["pages"][:2])
    manifest.write_text(json.dumps(doc))
    (out / "pages/00002.json").unlink()
    run(out)
    assert read(out / "benchmark.json")["reused_pages"] == 2
    assert read(manifest)["pages"][:2] == doc["pages"]
    assert read(manifest)["complete"]
    (out / "pages/00000.json").write_text("{}")
    run(out, success=False)
    assert "checkpoint" in read(out / "failure.json")["error"]
    run(root / "missing", "--mode", "paddle", "--models", root / "empty", success=False)
    assert "missing local model" in read(root / "missing/failure.json")["error"]
    if (
        shutil.which("tesseract")
        and "eng"
        in subprocess.check_output(
            ["tesseract", "--list-langs"], text=True
        ).splitlines()
    ):
        adaptive = root / "adaptive"
        run(adaptive, "--mode", "adaptive")
        original = read(adaptive / "reconciliation.json")
        assert original["pages"] == 4
        subprocess.run(["target/debug/paradis", "reconcile", adaptive], check=True)
        assert read(adaptive / "reconciliation.json") == original
        scan = read(adaptive / "pages/00002.json")
        assert any("Inventory" in b["content"] and b["review"] for b in scan["blocks"])
        run(adaptive, "--mode", "adaptive")
        assert read(adaptive / "benchmark.json")["reused_pages"] == 4
    book.write_bytes(b"invalid PDF")
    run(out, success=False)
    run(root / "invalid", success=False)
    assert not (root / "invalid/document.json").exists()
