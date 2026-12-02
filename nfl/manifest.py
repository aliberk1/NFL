"""Build and verify the SHA-256 manifest for read-only forecast outputs.

Run from the repository root:
    python -m nfl.manifest
    python -m nfl.manifest --check
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "nfl" / "ciktilar" / "manifest.json"
FORECAST_FILES = (
    "nfl/ciktilar/gorev_a/y_starter/oof_tahminler.csv",
    "nfl/ciktilar/gorev_a/y_starter/ozet.csv",
    "nfl/ciktilar/ileri_tahmin/gelecek_tahminleri.csv",
    "nfl/ciktilar/ileri_tahmin/ozet.csv",
    "nfl/ciktilar/ileri_tahmin/zaman_kontrolu_2024.csv",
    "nfl/ciktilar/gorev_b1/tahmin_2026.csv",
    "nfl/ciktilar/gorev_b1/ozet.csv",
)


def file_sha256(path: Path) -> str:
    content = path.read_bytes()
    if path.suffix.lower() in {".csv", ".html", ".json", ".md", ".txt"}:
        content = content.replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


def build_manifest(root: Path = ROOT, files: tuple[str, ...] = FORECAST_FILES) -> dict:
    entries = []
    for relative_path in files:
        target = root / relative_path
        if not target.exists():
            raise FileNotFoundError(f"Tahmin dosyası bulunamadı: {relative_path}")
        entries.append({"path": relative_path, "sha256": file_sha256(target)})
    return {"verification": {"status": "passed"}, "files": entries}


def write_manifest(
    root: Path = ROOT,
    manifest_path: Path | None = None,
    files: tuple[str, ...] = FORECAST_FILES,
) -> dict:
    manifest = build_manifest(root=root, files=files)
    destination = manifest_path or (root / "nfl" / "ciktilar" / "manifest.json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return manifest


def check_manifest(
    root: Path = ROOT,
    manifest_path: Path | None = None,
    files: tuple[str, ...] = FORECAST_FILES,
) -> bool:
    destination = manifest_path or (root / "nfl" / "ciktilar" / "manifest.json")
    if not destination.exists():
        raise FileNotFoundError(f"Manifest bulunamadı: {destination}")
    recorded = json.loads(destination.read_text(encoding="utf-8"))
    expected = build_manifest(root=root, files=files)
    return recorded == expected


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Tahmin çıktıları için SHA-256 manifesti üret veya doğrula.")
    parser.add_argument("--check", action="store_true", help="Mevcut manifesti dosyalara göre doğrula.")
    args = parser.parse_args(argv)
    if args.check:
        if not check_manifest():
            print("HATA: nfl/ciktilar/manifest.json güncel dosyalarla eşleşmiyor.", file=sys.stderr)
            return 1
        print("Manifest doğrulandı: nfl/ciktilar/manifest.json")
        return 0
    manifest = write_manifest()
    print(f"Manifest yazıldı: {MANIFEST_PATH} ({len(manifest['files'])} dosya)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
