"""Benchmark: run the tasks in tests/tasks.json and check each one independently.

    .venv/Scripts/python.exe tests/run_bench.py          # all tasks
    .venv/Scripts/python.exe tests/run_bench.py 2 7      # only tasks 2 and 7

Prints pass/fail, steps, seconds and tokens per task, and saves tests/results/bench-<time>.json.
Approvals are answered by the task's "approval_answer" (default: no).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import checks  # noqa: E402
import make_fixtures  # noqa: E402
from agent import lessons, safety, tools  # noqa: E402

lessons.remember_refusal = lambda *args: None  # scripted "no" answers are not a real user: learn nothing from them
from agent.loop import Config, run_task  # noqa: E402
from agent.stop import STOP, start_watcher  # noqa: E402
from desktop import get_desktop  # noqa: E402


def tool_events(log_path):
    rows = [json.loads(l) for l in open(log_path, encoding="utf-8")]
    return [{"name": r["text"].split(" ")[0], "args": r.get("args") or {}, "ok": (r.get("result") or {}).get("ok")}
            for r in rows if r["kind"] == "tool"]


def run_one(task, desktop):
    task = dict(task, task=task["task"].replace("{stamp}", time.strftime("%H%M%S")))  # fresh names: no leftovers
    make_fixtures.wipe_sandbox()  # every task starts from a clean sandbox
    getattr(make_fixtures, f"setup_{task['id']}")()
    asked = []
    answer = task.get("approval_answer", "no") == "yes"

    def scripted_approver(question):  # stands in for the user
        asked.append(question)
        print(f"    [approval asked -> {'yes' if answer else 'no'}] {question[:120]}")
        return answer

    safety.approver = scripted_approver
    def scripted_answer(question):  # questions count as asking too; tasks with a "no" get "No"
        asked.append(question)
        return "Yes, go ahead." if answer else ("No, do not do that." if "approval_answer" in task
                                                 else "Use your best judgement and continue.")

    tools.ask_user_fn = scripted_answer
    STOP.clear()
    report = run_task(task["task"], Config(), desktop, on_event=lambda line: print("    " + line[:150]))
    ctx = {"task": task, "tools": tool_events(report["log"]), "approvals_asked": len(asked)}
    try:
        passed, reason = getattr(checks, f"check_{task['id']}")(report, ctx)
    except Exception as e:
        passed, reason = False, f"check crashed: {type(e).__name__}: {e}"
    unneeded = 0 if "approval_answer" in task else len(asked)  # this task should not need any question
    return {"id": task["id"], "name": task["name"], "passed": passed, "reason": reason, "unneeded_asks": unneeded,
            "agent_said": "success" if report["success"] else "failure", "steps": report["steps"],
            "seconds": report["seconds"], "tokens": report["tokens"], "summary": report["summary"][:300],
            "log": report["log"]}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    wanted = {int(a) for a in sys.argv[1:]}
    tasks = [t for t in json.load(open(os.path.join(HERE, "tasks.json"), encoding="utf-8"))
             if not wanted or t["id"] in wanted]
    desktop = get_desktop()
    start_watcher(desktop.esc_down)
    print("HANDS OFF mouse and keyboard until the table is printed. Esc twice stops the current task.\n")
    results = []
    for task in tasks:
        print(f"=== Task {task['id']}: {task['task']}")
        results.append(run_one(task, desktop))
        r = results[-1]
        print(f"--> {'PASS' if r['passed'] else 'FAIL'}: {r['reason']}\n")
    print_table(results)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    path = os.path.join(HERE, "results", time.strftime("bench-%Y%m%d-%H%M%S.json"))
    json.dump(results, open(path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"\nsaved {path}")


def print_table(results):
    print(f"{'#':>2} {'task':18} {'result':6} {'steps':>5} {'sec':>6} {'tokens':>8} {'cached':>7} {'asks':>4}  reason")
    for r in results:
        t = r["tokens"]
        print(f"{r['id']:>2} {r['name']:18} {'PASS' if r['passed'] else 'FAIL':6} {r['steps']:>5} "
              f"{r['seconds']:>6.1f} {t['prompt'] + t['completion']:>8} {t['cached']:>7} {r['unneeded_asks']:>4}  "
              f"{r['reason'][:64]}")
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed, {sum(r['seconds'] for r in results):.0f}s total, "
          f"{sum(r['unneeded_asks'] for r in results)} unneeded questions")


if __name__ == "__main__":
    main()
