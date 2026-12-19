"""M0: prove every part of the stack works once. Prints PASS/FAIL per check.

Run: .venv/Scripts/python.exe scripts/m0_check.py
"""
import base64
import io
import json
import os
import platform
import subprocess
import sys
import time

from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AD = os.path.join(ROOT, "node_modules", "agent-desktop", "bin", "agent-desktop-win32-x64.exe")
SANDBOX = r"C:\hackathon\sandbox"
MODEL = "deepseek-flash"
NO_THINKING = {"thinking": {"type": "disabled"}}

results = []


def report(name, ok, detail):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def ad(*args):
    """Run one agent-desktop command and return its JSON envelope."""
    out = subprocess.run([AD, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    return json.loads(out.stdout or out.stderr)


def find_ref(*args):
    data = ad("find", "--first", *args).get("data", {})
    return data.get("match")  # with --first the envelope has "match", not "matches"


def check_python():
    report("windows python", platform.system() == "Windows", f"{sys.executable} {platform.python_version()}")


def client():
    load_dotenv(os.path.join(ROOT, ".env"))
    return OpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url="https://api.deepseek.com", timeout=60)


def check_text(c):
    r = c.chat.completions.create(model=MODEL, extra_body=NO_THINKING,
                                  messages=[{"role": "user", "content": "Reply with exactly: pong"}])
    text = r.choices[0].message.content.strip()
    u = r.usage
    report("deepseek text", "pong" in text.lower(),
           f"{text!r} tokens in/out={u.prompt_tokens}/{u.completion_tokens}")


def check_tool(c):
    tool = {"type": "function", "function": {
        "name": "multiply", "description": "Multiply two integers",
        "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                       "required": ["a", "b"]}}}
    r = c.chat.completions.create(model=MODEL, extra_body=NO_THINKING, tools=[tool],
                                  messages=[{"role": "user", "content": "Use the tool to compute 17 x 23."}])
    calls = r.choices[0].message.tool_calls or []
    args = json.loads(calls[0].function.arguments) if calls else {}
    report("deepseek tool call", bool(calls) and sorted(args.values()) == [17, 23],
           f"{calls[0].function.name}({args})" if calls else "no tool call")


def make_test_image():
    """A generated image, so no private screen content is sent anywhere."""
    img = Image.new("RGB", (400, 120), "white")
    draw = ImageDraw.Draw(img)
    draw.text((20, 30), "CODE 4721", fill="black", font=ImageFont.load_default(size=48))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def check_image(c):
    content = [{"type": "text", "text": "What number is written in the image? Reply with the number only."},
               {"type": "image_url", "image_url": {"url": "data:image/png;base64," + make_test_image()}}]
    r = c.chat.completions.create(model=MODEL, extra_body=NO_THINKING,
                                  messages=[{"role": "user", "content": content}])
    text = r.choices[0].message.content.strip()
    report("deepseek image", "4721" in text, repr(text))


def check_calculator():
    ad("launch", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")
    find_ref("--app", "CalculatorApp.exe", "--name", "Clear", "--exact")  # wait for window
    for name in ["Clear", "One", "Seven", "Multiply by", "Two", "Three", "Equals"]:
        m = find_ref("--app", "CalculatorApp.exe", "--name", name, "--exact")
        if m:
            ad("click", m["ref_id"])
    display = find_ref("--app", "CalculatorApp.exe", "--native-id", "CalculatorResults")
    text = display["name"] if display else "no display found"
    report("calculator 17x23", text.endswith("391"), repr(text))


def notepad_window(title):
    for w in ad("list-windows").get("data", []):
        if w.get("app_name") == "Notepad.exe" and w.get("title", "").lstrip("*").startswith(title):
            return w["id"]
    return None


def check_notepad():
    path = os.path.join(SANDBOX, "m0_notepad.txt")
    os.makedirs(SANDBOX, exist_ok=True)
    open(path, "w").close()
    ad("launch", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App", "--arg", path)
    win = None
    for _ in range(20):  # wait for the condition, not a fixed sleep
        win = notepad_window("m0_notepad.txt")
        if win:
            break
        time.sleep(0.25)
    if not win:
        return report("notepad type+read", False, "sandbox tab not found")
    m = find_ref("--window-id", win, "--role", "textfield", "--name", "Text editor")
    if not m or not m["path"][0].replace("*", "").startswith("window:m0_notepad.txt"):
        return report("notepad type+read", False, "editor is not on the sandbox tab, refusing to type")
    ad("clear", m["ref_id"])
    sent = f"M0 check {time.strftime('%H:%M:%S')}"
    ad("type", m["ref_id"], sent)
    got = ad("get", m["ref_id"]).get("data", {}).get("value")
    report("notepad type+read", got == sent, f"typed {sent!r}, read {got!r}")


def check_edge():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=False)
        page = browser.new_page()
        page.goto("https://example.com", wait_until="domcontentloaded")
        title = page.title()
        browser.close()
    report("playwright edge", "Example" in title, repr(title))


def main():
    check_python()
    c = client()
    for check in [lambda: check_text(c), lambda: check_tool(c), lambda: check_image(c),
                  check_calculator, check_notepad, check_edge]:
        try:
            check()
        except Exception as e:  # one broken check must not hide the others
            report(getattr(check, "__name__", "check"), False, f"{type(e).__name__}: {e}")
    print(f"\n{sum(results)}/{len(results)} passed")


if __name__ == "__main__":
    main()
