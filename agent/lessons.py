"""Lessons: short notes learned from successful runs, reused by similar tasks.

After a run ends in a CHECKED success, the model writes one or two lines about
what worked (method, source, ui mode, pitfall avoided). It sees only our own list
of tool calls, never page or file text, so text on a website cannot plant a lesson.
For a new task, the most similar lessons (word overlap) are added to the task
message as hints.
"""
import json
import os
import re
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "lessons.json")
MAX_LESSONS = 200
STOPWORDS = {"the", "a", "an", "to", "in", "of", "and", "it", "as", "with", "for", "on", "my", "me", "save",
             "into", "from", "by", "then", "each", "all", "this", "that", "is", "at"}

WRITE_PROMPT = """You finished a computer task successfully. Write ONE or TWO short lines (max 220 characters in total)
with a reusable lesson for similar future tasks: which tool, method, data source or ui mode worked, and which
pitfall to avoid. Only describe what actually worked in the calls marked ok; never suggest alternatives that
were not used. Use general wording, no values that only apply to this run (no dates, numbers, file contents).
Reply with the lesson only."""


def words(text):
    return {w for w in re.findall(r"[a-zäöüß]+", text.lower()) if len(w) > 2 and w not in STOPWORDS}


def load():
    try:
        return json.load(open(PATH, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def relevant(task, k=3, min_score=0.2):
    """The k lessons whose task is most similar to this one (Jaccard word overlap)."""
    want = words(task)
    scored = []
    for item in load():
        have = words(item["task"])
        score = len(want & have) / max(1, len(want | have))
        if score >= min_score:
            scored.append((score, item["lesson"]))
    scored.sort(reverse=True)
    return list(dict.fromkeys(lesson for _, lesson in scored))[:k]


def as_hint(task):
    """Text to add to the task message, or '' when there is nothing relevant."""
    found = relevant(task)
    if not found:
        return ""
    return "\n\nHints from earlier successful runs (may be outdated; the task above wins):\n" + \
           "\n".join(f"- {lesson}" for lesson in found)


def remember_refusal(task, kind, question):
    """The user said "no": similar tasks get an 'avoid' hint. Only the user's own answer creates this."""
    reason = question.splitlines()[0][:120]
    lesson = (f"Avoid: the user refused a '{kind}' step here ({reason}). Find a way without it, "
              f"or ask once and accept the answer.")
    items = load()
    if not any(i.get("lesson") == lesson and i.get("task") == task for i in items):
        items.append({"task": task, "lesson": lesson, "avoid": True, "date": time.strftime("%Y-%m-%d %H:%M")})
        json.dump(items[-MAX_LESSONS:], open(PATH, "w", encoding="utf-8"), indent=1, ensure_ascii=False)


def learn(llm, task, calls, modes):
    """Ask the model for a lesson and store it. calls: short 'tool args -> ok/FAIL' lines."""
    summary = f"Task: {task}\nTool calls in order:\n" + "\n".join(calls[-25:])
    if modes:
        summary += "\nUI modes that worked: " + ", ".join(sorted({f"{a}={m}" for a, m in modes}))
    response = llm.chat([{"role": "system", "content": WRITE_PROMPT}, {"role": "user", "content": summary}],
                        tools=None)
    lesson = " ".join((response.choices[0].message.content or "").split())[:240]
    if lesson:
        items = load() + [{"task": task, "lesson": lesson, "date": time.strftime("%Y-%m-%d %H:%M")}]
        json.dump(items[-MAX_LESSONS:], open(PATH, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return lesson, response.usage
