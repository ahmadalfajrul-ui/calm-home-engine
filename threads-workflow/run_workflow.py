#!/usr/bin/env python3
"""
One-command runner untuk seluruh workflow video Threads:
  python3 run_workflow.py --step all
  python3 run_workflow.py --step stills   # hemat waktu: cek visual sebelum render MP4
"""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(cmd: list[str]) -> None:
    print(f"\n>>> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run end-to-end Threads video production workflow")
    parser.add_argument("--spec", default="spec.yaml")
    parser.add_argument("--step", choices=["audio", "stills", "test", "final", "qa", "all"], default="all")
    args = parser.parse_args()

    py = sys.executable
    if args.step in ("audio", "all"):
        run([py, "01_audio.py", "--spec", args.spec, "--out", "build"])
    if args.step in ("stills", "all"):
        run([py, "02_render.py", "--timeline", "build/timeline.json", "--mode", "stills", "--out", "output"])
    if args.step in ("test", "all"):
        run([py, "02_render.py", "--timeline", "build/timeline.json", "--mode", "test", "--out", "output"])
    if args.step in ("final", "all"):
        run([py, "02_render.py", "--timeline", "build/timeline.json", "--mode", "final", "--out", "output"])
    if args.step in ("qa", "all"):
        import yaml
        spec = yaml.safe_load((ROOT / args.spec).read_text(encoding="utf-8"))
        mp4 = f"output/{spec['project']['id']}_threads_1080p.mp4"
        run([py, "03_qa.py", "--video", mp4, "--out", "output/qa"])


if __name__ == "__main__":
    main()
