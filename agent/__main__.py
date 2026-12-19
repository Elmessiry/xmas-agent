"""Command line.

    .venv/Scripts/python.exe -m agent "your task in one sentence"   # one task
    .venv/Scripts/python.exe -m agent                               # prompt: type tasks one after another

Press Esc twice to stop the running task at once."""
import argparse
import sys

from agent.loop import Config, run_task
from agent.stop import STOP, start_watcher
from desktop import get_desktop


def main():
    parser = argparse.ArgumentParser(description="desk-agent: one sentence in, one checked task out")
    parser.add_argument("task", nargs="*", help="the task; leave empty for an interactive prompt")
    parser.add_argument("--max-steps", type=int, default=Config.max_steps)
    parser.add_argument("--max-seconds", type=int, default=Config.max_seconds)
    parser.add_argument("--mode", choices=["auto", "headless", "headed"], default=Config.ui_mode)
    parser.add_argument("--workdir", default=Config.workdir)
    a = parser.parse_args()
    config = Config(max_steps=a.max_steps, max_seconds=a.max_seconds, ui_mode=a.mode, workdir=a.workdir)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    desktop = get_desktop()
    start_watcher(desktop.esc_down)
    if a.task:
        report = run_one(" ".join(a.task), config, desktop)
        sys.exit(0 if report["success"] else 1)
    prompt_loop(config, desktop)


def run_one(task, config, desktop):
    STOP.clear()
    print("Running. Press Esc twice to stop.\n")
    report = run_task(task, config, desktop)
    t = report["tokens"]
    print(f"\n{'SUCCESS' if report['success'] else 'FAILED'}: {report['summary']}")
    print(f"{report['steps']} steps | {report['seconds']} s | {t['prompt'] + t['completion']} tokens "
          f"({t['cached']} cached) | log: {report['log']}\n")
    return report


def prompt_loop(config, desktop):
    """Type a task in plain English, press Enter, repeat. 'exit' quits."""
    print("desk-agent. Type a task in plain English and press Enter. 'exit' to quit.\n")
    while True:
        try:
            task = input("desk-agent> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if task.lower() in ("exit", "quit"):
            break
        if task:  # an empty line (a stray Enter) just shows the prompt again
            run_one(task, config, desktop)


if __name__ == "__main__":
    main()
