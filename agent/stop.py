"""Double-Esc stop. Everything slow (model calls, commands, sleeps) checks STOP,
so the run ends at once, even in the middle of a model call."""
import subprocess
import threading
import time

STOP = threading.Event()
DOUBLE_PRESS_SECONDS = 0.6


class Stopped(Exception):
    """Raised when the user pressed Esc twice."""


def start_watcher(key_down):
    """Watch a key in the background; two presses within 0.6 s set STOP."""
    def watch():
        last_press, was_down = 0.0, False
        while True:
            down = key_down()
            if down and not was_down:
                now = time.time()
                if now - last_press < DOUBLE_PRESS_SECONDS:
                    STOP.set()
                last_press = now
            was_down = down
            time.sleep(0.03)
    threading.Thread(target=watch, daemon=True).start()


def check():
    if STOP.is_set():
        raise Stopped()


def sleep(seconds):
    """A sleep that ends early on Stop."""
    end = time.time() + seconds
    while time.time() < end:
        check()
        time.sleep(0.05)


def call_with_stop(fn):
    """Run fn() in a worker thread; give up on it the moment STOP is set."""
    box = {}

    def work():
        try:
            box["value"] = fn()
        except BaseException as e:  # passed back to the caller below
            box["error"] = e

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    while worker.is_alive():
        check()
        worker.join(0.05)
    if "error" in box:
        raise box["error"]
    return box["value"]


def run_process(cmd, timeout, cwd=None):
    """Run a command. Kill it on timeout or Stop. Returns (exit_code, stdout, stderr)."""
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    try:
        out, err = call_with_stop(lambda: proc.communicate(timeout=timeout))
        return proc.returncode, out, err
    except subprocess.TimeoutExpired:
        proc.kill()
        return None, "", f"timed out after {timeout}s"
    except Stopped:
        proc.kill()
        raise
