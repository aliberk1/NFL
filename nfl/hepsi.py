"""Run every NFL analysis task in sequence."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time

from .veri import OUT

ROOT = Path(__file__).resolve().parents[1]
TASKS = (
    ("gorev_a", "nfl.gorev_a"),
    ("ileri_tahmin", "nfl.ileri_tahmin"),
    ("gorev_a2", "nfl.gorev_a2"),
    ("gorev_b1", "nfl.gorev_b1"),
    ("gorev_c1", "nfl.gorev_c1"),
)


def _write_summary(path, summary):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description="NFL görev hattının tamamını sırayla çalıştır.")
    parser.add_argument("--quick", action="store_true",
                        help="Az tekrarlı ve kısa CNN eğitimli duman çalıştırması yap.")
    args = parser.parse_args(argv)

    summary_path = OUT / "calisma_ozeti.json"
    summary = {
        "status": "running",
        "success": False,
        "quick": args.quick,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "tasks": [],
    }
    _write_summary(summary_path, summary)

    for index, (name, module) in enumerate(TASKS, start=1):
        command = [sys.executable, "-m", module]
        if args.quick:
            command.append("--quick")
            if name == "gorev_a":
                command.extend(["--cnn-epochs", "2"])

        print(f"== [{index}/{len(TASKS)}] {name} ==", flush=True)
        started = time.perf_counter()
        try:
            result = subprocess.run(command, cwd=ROOT, check=False)
        except OSError as exc:
            summary["tasks"].append({
                "name": name,
                "module": module,
                "success": False,
                "seconds": round(time.perf_counter() - started, 2),
                "error": str(exc),
            })
            summary["status"] = "failed"
            summary["finished_at"] = datetime.now(timezone.utc).isoformat()
            _write_summary(summary_path, summary)
            print(f"HATA: {name} adımı başlatılamadı: {exc}", file=sys.stderr, flush=True)
            return 1

        task_result = {
            "name": name,
            "module": module,
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "seconds": round(time.perf_counter() - started, 2),
        }
        summary["tasks"].append(task_result)
        if result.returncode != 0:
            summary["status"] = "failed"
            summary["finished_at"] = datetime.now(timezone.utc).isoformat()
            _write_summary(summary_path, summary)
            print(f"HATA: {name} adımı başarısız oldu (çıkış kodu {result.returncode}).",
                  file=sys.stderr, flush=True)
            return 1

        _write_summary(summary_path, summary)
        print(f"Tamamlandı: {name} ({task_result['seconds']:.2f} sn)", flush=True)

    summary["status"] = "success"
    summary["success"] = True
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    _write_summary(summary_path, summary)
    print(f"Tüm görevler tamamlandı. Özet: {summary_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
