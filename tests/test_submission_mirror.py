"""Automated compliance tests for the NFL Big Data Bowl 2027 flagship submission package."""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUBMISSION = ROOT / "submission_mirror"
WRITEUP = SUBMISSION / "writeup_en.md"
NOTEBOOK = SUBMISSION / "mirror_phase_validation.ipynb"
EXPLORER = SUBMISSION / "mirror_explorer.html"
MANIFEST = SUBMISSION / "manifest.json"


def test_writeup_respects_kaggle_word_and_visual_limits():
    text = WRITEUP.read_text(encoding="utf-8")
    whitespace_words = len(text.split())
    stripped = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    stripped = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", stripped)
    strict_words = len(re.findall(r"\b[A-Za-z0-9]+\b", stripped))
    assert whitespace_words < 2000, f"Whitespace word count {whitespace_words} >= 2000"
    assert strict_words < 2000, f"Strict regex word count {strict_words} >= 2000"

    image_links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    table_separators = re.findall(r"^\|(?:\s*:?-+:?\s*\|)+$", text, re.M)
    assert len(image_links) >= 4
    assert len(image_links) + len(table_separators) < 10
    for rel_path in image_links:
        assert (SUBMISSION / rel_path).is_file(), f"Missing embedded image: {rel_path}"


def test_writeup_has_no_unattached_placeholders_or_external_companion_refs():
    text = WRITEUP.read_text(encoding="utf-8")
    assert "TODO" not in text
    assert "companion study" not in text.lower()
    assert "mirror_explorer.html" in text


def test_kaggle_notebook_syntax_and_reproducibility_assets():
    nb = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    code_cells = ["".join(cell["source"]) for cell in nb["cells"] if cell["cell_type"] == "code"]
    assert len(code_cells) >= 10
    for idx, src in enumerate(code_cells):
        ast.parse(src, filename=f"cell_{idx}.py")

    combined = "\n".join(code_cells)
    assert "/kaggle/input" in combined
    for asset in (
        "mirror_phase_story.png",
        "mirror_ranking_shift.png",
        "mirror_model_comparison.png",
        "movement_bridge_results.png",
        "mirror_phase_animation_en.gif",
        "mirror_explorer.html",
    ):
        assert asset in combined, f"Notebook does not produce required asset: {asset}"


def test_interactive_explorer_defaults_to_english_for_judges():
    html = EXPLORER.read_text(encoding="utf-8")
    assert '<html lang="en">' in html
    assert "let lang='en';" in html
    assert "const rawData=" in html


def test_submission_manifest_lists_existing_files_and_passed_verification():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["verification"]["status"] == "passed"
    assert manifest["verification"]["notebook_errors"] == 0
    assert len(manifest["files"]) > 0
    for entry in manifest["files"]:
        assert len(entry["sha256"]) == 64
        assert (ROOT / entry["path"]).is_file(), f"Missing manifest file: {entry['path']}"
