"""Desktop control through the agent-desktop CLI (accessibility tree).

agent-desktop works on Windows, macOS and Linux, so this class is shared.
Subclasses only say where the executable is and how to find app ids.

Modes:
  headless - no focus change, no mouse movement (default, proven for clicks/typing)
  headed   - may take focus and send real key presses (needed for shortcuts, dialogs)
  auto     - use the mode recommended for this action; if refused, try the other once
"""
import json

from agent.stop import run_process
from desktop.base import Desktop, fail, ok

# Recommended first mode per action (headless unless it is known to be refused).
RECOMMENDED_MODE = {"press": "headed"}


class AgentDesktop(Desktop):
    exe = "agent-desktop"

    def __init__(self):
        self.process_names = {}  # friendly name (lowercase) -> process name, e.g. calculator -> CalculatorApp.exe
        self.mode_log = []       # (action, mode that worked) for lessons

    # ---------- running the CLI ----------

    def _run(self, args, timeout=20):
        """Run one agent-desktop command and return its JSON envelope."""
        code, out, err = run_process([self.exe, *args], timeout=timeout)
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            msg = (err or out or "no output").strip()[:300]
            return {"ok": False, "error": {"code": "NO_JSON", "message": msg}}

    def _run_with_mode(self, action, args, mode):
        """Run in the requested mode; in auto mode fall back once to the other mode."""
        first = RECOMMENDED_MODE.get(action, "headless") if mode == "auto" else mode
        env = self._run(args + (["--headed"] if first == "headed" else []))
        if mode == "auto" and _code(env) == "POLICY_DENIED" and first == "headless":
            env = self._run(args + ["--headed"])
            first = "headed"
        if env.get("ok"):
            self.mode_log.append((action, first))
        return env, first

    def _result(self, env, mode=None):
        """Turn an agent-desktop envelope into {ok, result, error, hint}."""
        if env.get("ok"):
            return ok(env.get("data"), mode=mode) if mode else ok(env.get("data"))
        e = env.get("error", {})
        return fail(f"{e.get('code')}: {e.get('message')}", _hint(e))

    # ---------- apps and windows ----------

    def launch_id(self, app):
        """How to launch an app by friendly name. Subclasses map names to ids."""
        return app

    def resolve(self, app):
        """Friendly name -> process name that agent-desktop's --app expects."""
        return self.process_names.get((app or "").lower(), app)

    def launch(self, app, args=None, mode="auto"):
        cmd = ["launch", self.launch_id(app)]
        for a in args or []:
            cmd += ["--arg", a]
        env, used = self._run_with_mode("launch", cmd + ["--timeout", "6000"], mode)
        if not env.get("ok"):
            return self._result(env)
        data = env["data"]
        window = data.get("window") or self._find_window(app) or {}
        # Prefer the window's process name (e.g. Notepad.exe); data.app can be a launch id when attaching.
        process = window.get("app_name") or data.get("app") or app
        self.process_names[app.lower()] = process
        self.process_names[process.lower()] = process
        return ok({"app": process, "window_id": window.get("id"), "title": window.get("title")}, mode=used)

    def _find_window(self, app):
        """When launch attached to a running app without reporting a window, look it up by name."""
        stem = app.lower().replace(".exe", "").split("!")[0].split("_")[0].split(".")[-1].removeprefix("windows")
        env = self._run(["list-windows"])
        for w in env.get("data") or []:
            if stem and stem in (w.get("app_name") or "").lower() and not w.get("minimized"):
                return w
        return None

    def windows(self):
        env = self._run(["list-windows"])
        if not env.get("ok"):
            return self._result(env)
        rows = [{"id": w["id"], "app": w.get("app_name"), "title": w.get("title"), "focused": w.get("is_focused"),
                 "minimized": w.get("minimized"), "bounds": w.get("bounds")} for w in env["data"]]
        return ok(rows)

    # ---------- accessibility tree ----------

    def _scope(self, app, window_id):
        if window_id:
            return ["--window-id", window_id]
        if app:
            return ["--app", self.resolve(app)]
        return []

    def snapshot(self, app=None, window_id=None, interactive=False):
        args = ["snapshot", "--compact", "--include-bounds", *self._scope(app, window_id)]
        if interactive:
            args.append("-i")
        return self._result(self._run(args))

    def find(self, app=None, window_id=None, name=None, role=None, native_id=None, text=None):
        args = ["find", "--limit", "15", *self._scope(app, window_id)]
        for flag, value in [("--name", name), ("--role", role), ("--native-id", native_id), ("--text", text)]:
            if value:
                args += [flag, value]
        return self._result(self._run(args))

    def click(self, ref, mode="auto"):
        env, used = self._run_with_mode("click", ["click", ref], mode)
        return self._result(env, used)

    def states(self, ref):
        """The element's states, e.g. ['focused', 'checked'], or None if it cannot be read."""
        env = self._run(["get", ref, "--property", "states"])
        value = (env.get("data") or {}).get("value")
        return value if isinstance(value, list) else None

    def set_checked(self, ref, on, mode="auto"):
        """Set a switch or checkbox on or off (does nothing if it already is)."""
        env, used = self._run_with_mode("check", ["check" if on else "uncheck", ref], mode)
        return self._result(env, used)

    def type_text(self, ref, text, mode="auto"):
        env, used = self._run_with_mode("type", ["type", ref, text], mode)
        if not env.get("ok") and "Post-action state" in str(env.get("error")):
            # Delivered, but the readback differs, often only in line breaks (\r\n vs \n). Check it ourselves.
            back = self._run(["get", ref, "--property", "value"])
            value = (back.get("data") or {}).get("value") or ""
            if _same_text(text, value) or _same_text(text, value[-len(text) - 50:]):
                return ok({"disposition": {"delivery": "delivered_verified_by_readback"}}, mode=used)
        return self._result(env, used)

    def set_value(self, ref, text, mode="auto"):
        env, used = self._run_with_mode("set-value", ["set-value", ref, text], mode)
        return self._result(env, used)

    def bounds(self, ref):
        """Screen rectangle of an element in physical pixels: {x, y, width, height}, or None."""
        env = self._run(["get", ref, "--property", "bounds"])
        data = env.get("data") or {}
        value = data.get("value") if isinstance(data.get("value"), dict) else data.get("bounds") or data
        return value if isinstance(value, dict) and "width" in value else None

    def read(self, ref, prop="text"):
        return self._result(self._run(["get", ref, "--property", prop]))

    def screenshot(self, window_id, path):
        """PNG of one window (physical pixels). Returns ok({path, width, height, scale_factor})."""
        return self._result(self._run(["screenshot", "--window-id", window_id, path]))

    def click_xy(self, window_id, x, y, bounds, mode="auto"):
        """Click a point inside a window (physical pixels from its top-left corner).
        Headless first; if the point is covered or refused, bring the window forward (headed) and click."""
        if mode != "headed":
            env = self._run(["mouse-click", "--window-id", window_id, "--window-xy", f"{int(x)},{int(y)}"])
            if env.get("ok") or mode == "headless":
                return self._result(env, "headless")
        self._run(["focus-window", "--window-id", window_id, "--headed"])
        sx, sy = int(bounds["x"] + x), int(bounds["y"] + y)
        env = self._run(["mouse-click", f"--xy={sx},{sy}", "--headed"])
        if env.get("ok"):
            self.mode_log.append(("click_xy", "headed"))
        return self._result(env, "headed")

    def press(self, keys, app=None, window_id=None, mode="auto"):
        env, used = self._run_with_mode("press", ["press", keys, *self._scope(app, window_id)], mode)
        return self._result(env, used)


def _same_text(sent, seen):
    """Equal apart from line-break style and surrounding spaces, or sent text found inside the field."""
    norm = lambda t: " ".join(t.replace("\r\n", "\n").replace("\r", "\n").split())
    return bool(norm(sent)) and norm(sent) in norm(seen)


def _code(env):
    return (env.get("error") or {}).get("code")


def _hint(error):
    """Short recovery advice for the model, based on agent-desktop's error code."""
    code = error.get("code")
    if code == "STALE_REF":
        return "The ref is old. Take a new snapshot of the window and use its refs."
    if code == "AMBIGUOUS_TARGET":
        ids = (error.get("details") or {}).get("candidates") or (error.get("details") or {})
        return f"Several windows match; pass window_id. Candidates: {str(ids)[:300]}"
    if code == "APP_NOT_FOUND":
        return "The app is not running or the name is wrong. Use ui launch first (it attaches to a running app)."
    if code == "POLICY_DENIED":
        return "Headless route refused. Retry with mode='headed' (takes focus), or use another route."
    return error.get("suggestion")
