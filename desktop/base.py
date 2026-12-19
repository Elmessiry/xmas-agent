"""What the agent needs from an operating system.

The agent only talks to a Desktop object. To support macOS or Linux later,
write one subclass of Desktop (or of AgentDesktop, which already works there).
"""


def ok(result=None, **extra):
    """A successful tool result."""
    return {"ok": True, "result": result, "error": None, "hint": None, **extra}


def fail(error, hint=None, **extra):
    """A failed tool result. Every failure should say what to try next."""
    return {"ok": False, "result": None, "error": error, "hint": hint, **extra}


class Desktop:
    """Interface. Every method returns ok(...) or fail(...), never raises."""

    # --- apps and windows ---
    def launch(self, app, args=None, mode="auto"):
        raise NotImplementedError

    def windows(self):
        raise NotImplementedError

    # --- accessibility tree ---
    def snapshot(self, app=None, window_id=None, interactive=False):
        """Return ok(tree_data) where tree_data is the raw tree with refs."""
        raise NotImplementedError

    def find(self, app=None, window_id=None, name=None, role=None, native_id=None, text=None):
        raise NotImplementedError

    def click(self, ref, mode="auto"):
        raise NotImplementedError

    def type_text(self, ref, text, mode="auto"):
        raise NotImplementedError

    def set_value(self, ref, text, mode="auto"):
        raise NotImplementedError

    def read(self, ref, prop="text"):
        """Read an element: prop 'text' (what a person reads) or 'value' (a field's content)."""
        raise NotImplementedError

    def press(self, keys, app=None, window_id=None, mode="auto"):
        raise NotImplementedError

    def screenshot(self, window_id, path):
        """Save a PNG of one window; return ok({path, width, height})."""
        raise NotImplementedError

    def click_xy(self, window_id, x, y, bounds, mode="auto"):
        """Click at a point inside a window, in physical pixels from its top-left."""
        raise NotImplementedError

    # --- operating system ---
    def shell(self, command, cwd, timeout):
        """Run a shell command. Return ok({exit_code, stdout, stderr})."""
        raise NotImplementedError

    def esc_down(self):
        """True while the Esc key is held down (used for the double-Esc stop)."""
        raise NotImplementedError

    def app_names_in(self, text):
        """Names of installed apps mentioned in a piece of text (lowercase)."""
        return set()
