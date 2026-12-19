"""The 'ui' tool: operate desktop apps through the accessibility tree.

The model sees compact text like:   button "Seven" @s3x:e12
Refs belong to the latest snapshot. After every action we return a short
new observation (the visible texts of the window) so the model can verify.
"""
import base64
import io
import math
import os
import re
from agent import stop
import time

from PIL import Image

from desktop.base import fail, ok

NO_WORK_KEYS = re.compile(r"^\s*(ctrl\+(shift\+)?[sw]|ctrl\+(home|end)|alt\+f4|esc(ape)?|tab|enter)\s*$", re.I)
before_click_hook = None  # the bar sets this to outline the element about to be clicked: fn(x, y, w, h)
SHOT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "shots")
MAX_IMAGE_PIXELS = 1300 * 1300  # images are resized to about this many pixels in total

TEXT_ROLES = {"statictext", "textfield", "document", "heading", "text", "label", "edit", "textarea"}
RISKY_CLICK = re.compile(r"\b(delete|remove|send|buy|purchase|pay|order|install|uninstall|erase|format|"
                         r"empty|reset|sign out|don.t save|discard|overwrite|replace)\b", re.I)
RISKY_KEYS = re.compile(r"\b(delete|del)\b", re.I)
SHOWN_STATES = {"focused", "disabled", "checked", "selected", "expanded", "offscreen"}
# Short form fields (file name in a Save dialog, search box, address bar) may be filled freely;
# other text (documents) is protected.
FORM_FIELD = re.compile(r"file ?name|name|search|address|path|find|query|url|dateiname|suche", re.I)


def is_glyph(name):
    """Icon-font characters (private use area) carry no meaning for the model."""
    return bool(name) and all(0xE000 <= ord(c) <= 0xF8FF for c in name)


def render_tree(tree, cap=2800):
    """Turn agent-desktop's JSON tree into short indented lines."""
    lines = []
    _render(tree, 0, None, lines)
    text = "\n".join(lines)
    return text if len(text) <= cap else text[:cap] + f"\n[cut: {len(text) - cap} more chars]"


def _render(node, depth, parent_name, lines):
    name = node.get("name") or ""
    name = "" if is_glyph(name) or name == parent_name else name
    value = node.get("value")
    ref = node.get("ref_id")
    if name or ref or value:
        parts = ["  " * min(depth, 8) + node.get("role", "?")]
        if name:
            parts.append(f'"{name[:80]}"')
        if value and value != name:
            parts.append(f'= "{str(value)[:200]}"')
        states = [s for s in node.get("states", []) if s in SHOWN_STATES]
        if states:
            parts.append("[" + ",".join(states) + "]")
        if ref:
            parts.append(ref)
        lines.append(" ".join(parts))
        depth += 1
    for child in node.get("children", []):
        _render(child, depth, node.get("name"), lines)


TOGGLE_ROLES = {"switch", "checkbox", "togglebutton", "toggleswitch"}  # on/off controls (not radio choices)


def visible_list(tree):
    """Texts a person would read in the window (not button labels), plus on/off of switches and checkboxes."""
    found = []
    _texts(tree, None, found)
    return list(dict.fromkeys(found))


def visible_texts(tree, cap=600):
    text = " | ".join(visible_list(tree))
    return text[:cap] + (" [cut]" if len(text) > cap else "")


def _texts(node, parent_role, found):
    role = node.get("role")
    if role in TOGGLE_ROLES and node.get("name"):
        found.append(f"{node['name'][:80]}: {'on' if 'checked' in (node.get('states') or []) else 'off'}")
    for t in (node.get("name"), node.get("value")):
        if role in TEXT_ROLES and parent_role != "button" and t and not is_glyph(t):
            found.append(str(t)[:200])
    for child in node.get("children", []):
        _texts(child, role, found)


def tree_matches(tree, text, limit=15):
    """Elements whose name or value contains text (our own search; agent-desktop's
    find --text fails on some apps with INVALID_ARGS)."""
    want = " ".join(text.lower().split())
    found = []

    def walk(node):
        for t in (node.get("name"), node.get("value")):
            if t and want in " ".join(str(t).lower().split()):
                found.append(node)
                break
        for child in node.get("children", []):
            walk(child)
    walk(tree)
    return found[:limit]


# A task that asks to change something; its evidence must show a change made by this run.
ACTION_TASK = re.compile(r"\b(save|write|create|make|add|put|append|move|rename|delete|remove|empty|clear|copy|"
                         r"sort|organi[sz]e|tidy|replace|change|update|edit|fill|download|insert|"
                         r"switch|enable|disable|activate|deactivate)\b"
                         r"|\b(turn|switch|put|set)\b[^.,;!?]{0,40}?\b(on|off|up|down)\b",  # "turn power saving on"
                         re.I)


EDITOR_APPS = {"notepad", "wordpad", "word", "excel", "paint", "powerpoint"}  # apps whose job is making content


class UiTool:
    def __init__(self, desktop, task, approve, default_mode="auto"):
        self.desktop = desktop
        self.approve = approve  # shared approval gate: one "no" covers the whole run
        self.default_mode = default_mode
        self.allowed = set(desktop.app_names_in(task))  # apps the task mentions
        self.task_apps = {a for a in self.allowed if re.search(  # "in Notepad", "open the calculator": work there
            rf"\b(in|with|using|use|open|launch|start)\s+(the\s+)?{re.escape(a)}\b", task.lower())
            and (a != "word" or re.search(r"\bWord\b", task))}  # "use the word x" is not Microsoft Word
        self.scope_check = lambda path: None  # set by Tools: None if a path may be used
        self.prewritten = set()  # files whose content write_file wrote this run (shared with Tools)
        self.changes_something = bool(ACTION_TASK.search(task))
        self.worked_in_app = False          # set after a successful click/type/press in an app
        self.window_apps = {}   # window id -> app, for windows we may touch
        self.ref_names = {}     # ref -> element name, from snapshots/finds we showed
        self.toggles = set()    # refs that are switches or checkboxes
        self.ref_bounds = {}    # ref -> screen rectangle, to click by position when a ref is ambiguous
        self.last_seen = {}     # window -> texts shown after the last action (only changes are shown next time)
        self.scope = (None, None)  # last (app, window_id) used
        self.shot = None           # last screenshot: window, bounds and scale, for click_xy
        self.written = set()       # texts this run put into fields (those may be changed freely)
        self.own_files = set()     # file names this run opened or saved in an app (only their tabs may be closed)

    # ---------- privacy: only apps the task mentions or we launched ----------

    def _is_allowed(self, app=None, window_id=None):
        if window_id:
            return window_id in self.window_apps
        names = {(app or "").lower(), self.desktop.resolve(app).lower()}
        return bool(names & self.allowed) or any(a in (app or "").lower() for a in self.allowed)

    def _allow(self, *names):
        self.allowed.update(n.lower() for n in names if n)

    def _check_scope(self, args):
        app, window_id = args.get("app"), args.get("window_id")
        if app and re.fullmatch(r"w-\d+", str(app)):  # a window id given as app
            app, window_id = None, window_id or app
        if app and not window_id and self._window_of(app):  # prefer the exact window we know for this app
            window_id = self._window_of(app)
        if not app and not window_id:
            app, window_id = self.scope
        if not app and not window_id:
            return None, fail("Say which app or window_id.", "Use ui launch first; it returns the window_id.")
        if not self._is_allowed(app, window_id):
            return None, fail(f"'{app or window_id}' is not part of this task.",
                              "Only apps named in the task or launched by you can be used. Launch it first.")
        self.scope = (app, window_id)
        return (app, window_id), None

    # ---------- the tool ----------

    def run(self, args):
        if args.get("ref") and not str(args["ref"]).startswith("@"):
            args["ref"] = "@" + str(args["ref"])  # models often drop the @
        action = args.get("action")
        handler = getattr(self, "do_" + str(action), None)
        if not handler:
            return fail(f"Unknown ui action '{action}'.", "Use one of: launch, windows, snapshot, find, click, "
                        "click_names, type, set_value, read, press, click_xy, close_tab, set_switch.")
        res = handler(args)
        if res.get("ok") and action == "launch" and not self.changes_something:
            self.worked_in_app = True  # "open X in Notepad": opening it is the whole job
        if res.get("ok") and (action in ("click", "click_names", "type", "set_value", "click_xy", "set_switch")
                              or action == "press" and not NO_WORK_KEYS.match(str(args.get("keys") or ""))):
            self.worked_in_app = True
        return res

    def _mode(self, args):
        return args.get("mode") or self.default_mode

    def do_launch(self, args):
        app = args.get("app")
        if not app:
            return fail("launch needs 'app'.", "For example app='Calculator'.")
        for a in args.get("args") or []:
            if re.match(r"^[a-z]:[\\/]|^\.\.|^~", str(a), re.I):  # a file path given to the app
                reason = self.scope_check(os.path.expanduser(str(a)))
                if reason:
                    return fail(reason + ".", "Open only files in the working folder or folders the task names.")
        editors = self.task_apps & EDITOR_APPS
        filled = [a for a in args.get("args") or [] if os.path.abspath(a).lower() in self.prewritten]
        if editors and filled:
            return fail(f"{filled[0]} was already filled with write_file, but the task says to write it in "
                        f"{', '.join(sorted(editors))}.", "Overwrite it with empty content (write_file mode="
                        "overwrite, content ''), open it in the app, type the text there and save with ctrl+s.")
        before = self._window_ids()
        res = self.desktop.launch(app, args.get("args"), self._mode(args))
        if not res["ok"]:
            return res
        self.own_files.update(os.path.basename(a).lower() for a in args.get("args") or [] if "." in a)
        info = res["result"]
        new = self._new_windows(before, wait=not info.get("window_id"))
        if not new and not info.get("window_id"):  # the app was already open: Windows brought its window forward
            new = [w for w in (self.desktop.windows().get("result") or []) if w.get("focused")][:1]
        for w in new:  # windows that appeared because of our launch (Settings, Control Panel, helpers) are ours
            self.window_apps[w["id"]] = w["app"]
            self._allow(w["app"], (w["app"] or "").rsplit(".", 1)[0])
        if not info.get("window_id") and new:
            info.update(app=new[0]["app"], window_id=new[0]["id"], title=new[0]["title"])
        if not info.get("window_id"):
            return fail(f"{app} was started, but no new window appeared.", "Check ui windows, or try another way.")
        info.pop("opened_by_windows", None)
        self._allow(app, info["app"], info["app"].rsplit(".", 1)[0])
        self.window_apps[info["window_id"]] = info["app"]
        self.scope = (info["app"], info["window_id"])  # the exact window: avoids "several windows match"
        snap = self.desktop.snapshot(app=info["app"], interactive=True)
        if snap["ok"]:
            info["controls"] = self._remember(render_tree(snap["result"]["tree"]), snap["result"]["tree"])
        return ok(info, mode=res.get("mode"))

    def _window_ids(self):
        res = self.desktop.windows()
        return {w["id"] for w in res["result"]} if res["ok"] else set()

    def _new_windows(self, before, wait=False):
        """Windows that were not there before the launch. Waits up to 6 s when the launch reported none."""
        deadline = time.time() + (6 if wait else 0)
        while True:
            res = self.desktop.windows()
            new = [w for w in (res["result"] if res["ok"] else []) if w["id"] not in before and not w.get("minimized")]
            if new or time.time() >= deadline:
                return new
            stop.sleep(0.4)

    def do_windows(self, args):
        res = self.desktop.windows()
        if not res["ok"]:
            return res
        rows = []
        for w in res["result"]:
            app = w["app"] or ""
            if self._is_allowed(app):
                self.window_apps[w["id"]] = app
                rows.append(w)
            else:
                rows.append({"app": app, "title": "(hidden: not part of this task)"})
        return ok(rows)

    def do_snapshot(self, args):
        scope, error = self._check_scope(args)
        if error:
            return error
        snap = self.desktop.snapshot(*scope, interactive=args.get("interactive", True))
        if not snap["ok"]:
            return snap
        tree = snap["result"]["tree"]
        return ok(self._remember(render_tree(tree), tree))

    def do_find(self, args):
        scope, error = self._check_scope(args)
        if error:
            return error
        if args.get("text"):
            snap = self.desktop.snapshot(*scope)
            if not snap["ok"]:
                return snap
            matches = tree_matches(snap["result"]["tree"], args["text"])
        else:
            res = self.desktop.find(*scope, name=args.get("name"), role=args.get("role"),
                                    native_id=args.get("native_id"))
            if not res["ok"]:
                return res
            matches = res["result"].get("matches", [])
        rows = []
        for m in matches:
            self.ref_names[m.get("ref_id")] = m.get("name") or ""
            if m.get("ref_id") and m.get("role") in TOGGLE_ROLES:
                self.toggles.add(m["ref_id"])
            rows.append(f'{m.get("role")} "{m.get("name")}"' + (f' = "{m["value"]}"' if m.get("value") else "")
                        + (f' {m["ref_id"]}' if m.get("ref_id") else ""))
        return ok("\n".join(rows) or "no matches")

    def do_click(self, args):
        ref = args.get("ref")
        if not ref and args.get("name"):
            ref, error = self._ref_by_name(args)
            if error:
                return error
        if not ref:
            return fail("click needs 'ref' or 'name'.", "Get refs from ui snapshot or find.")
        if ref in self.toggles:  # clicking flips blindly; set_switch sets the wanted state and checks it
            return fail("This is a switch.", f"Use set_switch with ref='{ref}' and on=true or on=false.")
        if not self._approve_click(ref):
            return self._refused()
        self._show_target(ref)
        res = self.desktop.click(ref, self._mode(args))
        if not res["ok"] and "AMBIGUOUS_TARGET" in str(res.get("error")) and ref in self.ref_bounds:
            res = self._click_position(ref)  # identical elements: click the one we saw, by its position
        return self._with_observation(res)

    def do_set_switch(self, args):
        """Turn a switch or checkbox on or off, and check that it really changed."""
        ref = args.get("ref")
        if not ref and args.get("name"):
            ref, error = self._ref_by_name(args)
            if error:
                return error
        if not ref or "on" not in args:
            return fail("set_switch needs 'ref' or 'name', and on=true/false.", "Example: name='Wi-Fi', on=false.")
        on = bool(args["on"])
        if not self._approve_click(ref):
            return self._refused()
        if self._is_on(ref) == on:
            return ok({"switch": self.ref_names.get(ref, ref), "now": "on" if on else "off", "note": "already so"})
        self._show_target(ref)
        if ref in self.ref_bounds:
            self._click_position(ref)  # a real mouse click first: proven to work on switches (e.g. Windows Settings)
        if self._is_on(ref) != on:
            self.desktop.set_checked(ref, on, self._mode(args))  # fallback: the invisible accessibility way
        state = self._is_on(ref)
        res = ok({"switch": self.ref_names.get(ref, ref), "now": {True: "on", False: "off"}.get(state, "unknown")})
        if state is not None and state != on:
            res = fail(f"The switch is still {'on' if state else 'off'}.", "It may be locked by another setting; "
                       "read the page text around it.")
        return self._with_observation(res)

    def _known_switch(self, target):
        """The label of a switch seen in the accessibility tree that this click target names, or None."""
        low = " ".join(target.lower().split())
        names = sorted({self.ref_names.get(r) or "" for r in self.toggles}, key=len, reverse=True)
        return next((n for n in names if len(n) > 2 and n.lower() in low), None)

    def _is_on(self, ref):
        states = self.desktop.states(ref)
        return None if states is None else "checked" in states

    def _ref_by_name(self, args):
        """The ref of the element whose name matches (exact name first), from a fresh snapshot."""
        scope, error = self._check_scope(args)
        if error:
            return None, error
        snap = self.desktop.snapshot(*scope, interactive=True)
        if not snap["ok"]:
            return None, snap
        self._remember("", snap["result"]["tree"])
        want = " ".join(str(args["name"]).lower().split())
        nodes = [n for n in tree_matches(snap["result"]["tree"], args["name"], limit=50) if n.get("ref_id")]
        exact = [n for n in nodes if " ".join(str(n.get("name", "")).lower().split()) == want]
        pick = (exact or nodes)[:1]
        if not pick:
            return None, fail(f"No element named {args['name']!r}.", "Use ui find or snapshot to see the names.")
        return pick[0]["ref_id"], None

    def _click_position(self, ref):
        b = self.ref_bounds[ref]
        window_id = self.scope[1] or self._window_of(self.scope[0])
        win = next((w for w in (self.desktop.windows().get("result") or []) if w["id"] == window_id), None)
        if not win:
            return fail("Several identical elements, and the window position is unknown.", "Use click_xy.")
        x = b["x"] + b["width"] / 2 - win["bounds"]["x"]
        y = b["y"] + b["height"] / 2 - win["bounds"]["y"]
        return self.desktop.click_xy(window_id, x, y, win["bounds"], "headed")

    def _window_of(self, app):
        """A window id we know for this app name (window ids always work, app names not always)."""
        low = (app or "").lower()
        for wid, wapp in self.window_apps.items():
            if low and low in (wapp or "").lower():
                return wid
        return None

    def do_click_names(self, args):
        """Press several buttons by name with one snapshot (e.g. Calculator keys)."""
        scope, error = self._check_scope(args)
        if error:
            return error
        names = args.get("names") or []
        refs = self._refs_by_name(scope)
        for name in names:
            ref = refs.get(name.lower())
            if not ref:
                refs = self._refs_by_name(scope)  # UI may have changed: look again once
                ref = refs.get(name.lower())
            if not ref:
                close = [n for n in refs if name.lower()[:3] in n][:8]
                return fail(f"No button named '{name}'.", f"Similar names: {close}. Use ui snapshot to see all names.")
            if ref in self.toggles:
                return fail(f"'{name}' is a switch.", f"Use set_switch with name='{name}' and on=true or on=false.")
            if not self._approve_click(ref):
                return self._refused()
            self._show_target(ref)
            res = self.desktop.click(ref, self._mode(args))
            if not res["ok"] and "STALE_REF" in (res["error"] or ""):
                refs = self._refs_by_name(scope)
                res = self.desktop.click(refs.get(name.lower(), ref), self._mode(args))
            if not res["ok"]:
                return fail(f"Clicking '{name}' failed: {res['error']}", res["hint"])
        return self._with_observation(ok(f"clicked {len(names)} buttons"))

    def do_type(self, args):
        return self._write("type", args)

    def do_set_value(self, args):
        return self._write("set_value", args)

    def do_read(self, args):
        if args.get("ref"):
            return self.desktop.read(args["ref"])
        res = self.do_find(args)
        return res

    def do_press(self, args):
        keys = args.get("keys")
        if not keys:
            return fail("press needs 'keys'.", "For example keys='ctrl+s'.")
        scope, error = self._check_scope(args)
        if error:
            return error
        if RISKY_KEYS.search(keys) and not self.approve(f"Press '{keys}' in {scope[0] or scope[1]}?"):
            return self._refused()
        res = self.desktop.press(keys, *scope, mode=self._mode(args))
        return self._with_observation(res)

    def do_close_tab(self, args):
        """Close the tab/document this run opened (so the app does not reopen it next time).
        Refused for tabs the agent did not open, and for unsaved tabs."""
        scope, error = self._check_scope(args)
        if error:
            return error
        window = self._window_for(*scope)
        if not window:
            return fail("No such window.", "Use ui windows to see window ids.")
        title = window.get("title") or ""
        if title.startswith("*"):
            return fail("The tab has unsaved changes.", "Save it first (ctrl+s), then close it.")
        name = title.split(" - ")[0].strip().lower()
        if name not in self.own_files:
            return fail(f"'{title}' was not opened by this task; it stays open.",
                        "Only tabs of files you opened or saved in this run can be closed.")
        res = self.desktop.press("ctrl+w", window_id=window["id"], mode="headed")
        if res["ok"]:
            res["result"] = f"closed tab '{name}'"
        return res

    def do_screenshot(self, args):
        """Picture of one window only (never the whole screen: privacy)."""
        scope, error = self._check_scope(args)
        if error:
            return error
        window = self._window_for(*scope)
        if not window:
            return fail("No visible window for that app.", "Launch the app first.")
        os.makedirs(SHOT_DIR, exist_ok=True)
        path = os.path.join(SHOT_DIR, time.strftime("shot-%H%M%S.png"))
        res = self.desktop.screenshot(window["id"], path)
        if not res["ok"]:
            return res
        image = Image.open(path)
        scale = min(1.0, math.sqrt(MAX_IMAGE_PIXELS / (image.width * image.height)))
        small = image.resize((round(image.width * scale), round(image.height * scale)))
        buf = io.BytesIO()
        small.convert("RGB").save(buf, format="JPEG", quality=80)
        # Windows 11 windows have invisible side borders: the picture is narrower than the frame.
        offset_x = max(0.0, (window["bounds"]["width"] - image.width) / 2)
        self.shot = {"window_id": window["id"], "bounds": window["bounds"], "scale": scale, "offset_x": offset_x}
        return ok({"image": f"{small.width}x{small.height}, attached below",
                   "how_to_click": "ui click_xy with x, y in this image and target = what you click"},
                  image_b64=base64.b64encode(buf.getvalue()).decode())

    def do_click_xy(self, args):
        """Click at a point of the last screenshot; scaled back to real window pixels."""
        if not self.shot:
            return fail("No screenshot yet.", "Take a ui screenshot first; x, y are in that image.")
        x, y, target = args.get("x"), args.get("y"), args.get("target") or ""
        switch = self._known_switch(target)
        if switch:  # a switch we have seen in the tree: set it on/off instead of flipping it blindly
            return fail(f"'{switch}' is a switch.", f"Use set_switch with name='{switch}' and on=true or on=false; "
                        "it clicks it for real and reads back the state.")
        if x is None or y is None:
            return fail("click_xy needs x and y.", "Use coordinates from the last screenshot.")
        if (not target or RISKY_CLICK.search(target)) and not self.approve(
                f"Click '{target or 'unknown element'}' at ({x}, {y}) in the screenshot?"):
            return self._refused()
        s = self.shot
        wx, wy = x / s["scale"] + s["offset_x"], y / s["scale"]
        if before_click_hook:
            before_click_hook(s["bounds"]["x"] + wx - 20, s["bounds"]["y"] + wy - 20, 40, 40)
        res = self.desktop.click_xy(s["window_id"], wx, wy, s["bounds"], self._mode(args))
        return self._with_observation(res)

    # ---------- helpers ----------

    def _window_for(self, app, window_id):
        res = self.desktop.windows()
        if not res["ok"]:
            return None
        process = (self.desktop.resolve(app) or "").lower()
        for w in res["result"]:
            if w["minimized"]:
                continue
            if (window_id and w["id"] == window_id) or (not window_id and (w["app"] or "").lower() == process):
                return w
        return None

    def _write(self, kind, args):
        ref, text = args.get("ref"), args.get("text")
        if not ref or text is None:
            return fail(f"{kind} needs 'ref' and 'text'.", "Find the text field's ref with ui snapshot or find.")
        before = self.desktop.read(ref, "value")
        current = ((before.get("result") or {}).get("value") or "") if before["ok"] else ""
        is_form_field = FORM_FIELD.search(self.ref_names.get(ref, "")) and "\n" not in current
        if current.strip() and current.strip() not in self.written and not is_form_field and not self.approve(
                f"The field already contains text the agent did not write ({len(current)} chars, "
                f"starting '{current[:40]}'). Change it?"):
            return fail("The user did not approve changing existing text.",
                        "Use an empty field or a new file instead (e.g. create the file with write_file, "
                        "then ui launch the app with args=[path]).")
        if is_form_field and "." in text:  # e.g. a file name typed into a Save dialog
            self.own_files.add(os.path.basename(text).lower())
        fn = self.desktop.type_text if kind == "type" else self.desktop.set_value
        res = fn(ref, text, self._mode(args))
        if res["ok"]:
            back = self.desktop.read(ref, "value")
            if back["ok"]:
                self.written.add(((back.get("result") or {}).get("value") or "").strip())
            res["result"] = {"delivered": (res["result"] or {}).get("disposition", {}).get("delivery"),
                             "field_now": (back.get("result") or {}).get("value") if back["ok"] else None}
        return res

    def _refs_by_name(self, scope):
        snap = self.desktop.snapshot(*scope, interactive=True)
        refs = {}
        if snap["ok"]:
            self._collect_refs(snap["result"]["tree"], refs)
        return refs

    def _collect_refs(self, node, refs):
        if node.get("ref_id") and node.get("role") in TOGGLE_ROLES:
            self.toggles.add(node["ref_id"])
        if node.get("ref_id") and node.get("bounds"):
            self.ref_bounds[node["ref_id"]] = node["bounds"]
        if node.get("ref_id") and node.get("name"):
            refs.setdefault(node["name"].lower(), node["ref_id"])
            self.ref_names[node["ref_id"]] = node["name"]
        for child in node.get("children", []):
            self._collect_refs(child, refs)

    def _remember(self, text, tree):
        self._collect_refs(tree, {})
        return text

    def _approve_click(self, ref):
        name = self.ref_names.get(ref)
        if name is None:
            return self.approve(f"Click an element the agent has not seen ({ref})?")
        if RISKY_CLICK.search(name):
            return self.approve(f"Click '{name}'?")
        return True

    def _show_target(self, ref):
        """Let the bar draw an outline where we are about to click (only when the bar is running)."""
        if before_click_hook:
            b = self.desktop.bounds(ref)
            if b:
                before_click_hook(b["x"], b["y"], b["width"], b["height"])

    def _refused(self):
        return fail("The user did not approve this action.",
                    "Respect the answer: do not try another way to do the same thing. "
                    "Finish with success=false and explain, or ask_user.")

    def _with_observation(self, res):
        """After an action, show what the window says now."""
        if not res["ok"] or not any(self.scope):
            return res
        snap = self.desktop.snapshot(*self.scope)
        if snap["ok"]:
            now = visible_list(snap["result"]["tree"])
            before = self.last_seen.get(self.scope)
            self.last_seen[self.scope] = now
            if before is None:
                res["observation"] = visible_texts(snap["result"]["tree"])
            else:  # only what changed: the rest of the window is the same as after the last action
                new = [t for t in now if t not in before]
                text = " | ".join(new)[:600] or "no visible change"
                res["observation"] = "changed: " + text if new else text
        return res
