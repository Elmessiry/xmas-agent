"""Command line: .venv/Scripts/python.exe -m agent "your task in one sentence"

Press Esc twice to stop at once."""
import argparse
import json
import sys

from agent.loop import Config, run_task
from agent.stop import start_watcher
from desktop import get_desktop


def main():
    parser = argparse.ArgumentParser(description="desk-agent: one sentence in, one checked task out")
    parser.add_argument("task", nargs="+")
    parser.add_argument("--max-steps", type=int, default=Config.max_steps)
    parser.add_argument("--max-seconds", type=int, default=Config.max_seconds)
    parser.add_argument("--mode", choices=["auto", "headless", "headed"], default=Config.ui_mode)
    parser.add_argument("--workdir", default=Config.workdir)
    a = parser.parse_args()
    config = Config(max_steps=a.max_steps, max_seconds=a.max_seconds, ui_mode=a.mode, workdir=a.workdir)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    desktop = get_desktop()
    start_watcher(desktop.esc_down)
    print("desk-agent running. Press Esc twice to stop.\n")
    report = run_task(" ".join(a.task), config, desktop)
    print("\n" + json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit(0 if report["success"] else 1)


if __name__ == "__main__":
    main()
