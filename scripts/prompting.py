"""Prompt format shared by training (Stage 4), evaluation (Stage 5) and serving (Stage 7).

The Llama 3.2 chat template writes "Today Date: <date>" into the system header, using the current
date unless date_string is given. It is pinned here so the prompt is byte-identical at train,
eval and serve time (vLLM requests pass the same value via chat_template_kwargs).
"""

from __future__ import annotations

import re

from common import ROOT

DATE_STRING = "26 Jul 2024"
SCHEMA = (ROOT / "data" / "raw" / "prompt_schema.txt").read_text(encoding="utf-8").strip()

SYSTEM_PROMPT = (
    "You translate questions about the MySQL database airportdb into SQL.\n"
    "Reply with exactly one MySQL SELECT statement and nothing else: no explanation, no markdown.\n"
    "Backtick the reserved column names `from` and `to`.\n\n"
    f"Schema:\n{SCHEMA}"
)


def messages(question: str, sql: str | None = None) -> list[dict]:
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
    if sql is not None:
        msgs.append({"role": "assistant", "content": sql})
    return msgs


def render(tokenizer, question: str, sql: str | None = None) -> str:
    """Full training text (with sql) or generation prompt (without)."""
    return tokenizer.apply_chat_template(messages(question, sql), tokenize=False,
                                         add_generation_prompt=sql is None, date_string=DATE_STRING)


def extract_sql(text: str) -> str:
    """Pull one SQL statement out of a model reply (tolerates code fences and trailing prose)."""
    t = text.strip()
    fence = re.search(r"```(?:sql|mysql)?\s*(.*?)```", t, re.S | re.I)
    if fence:
        t = fence.group(1).strip()
    m = re.search(r"\b(SELECT|WITH)\b", t, re.I)
    if m:
        t = t[m.start():]
    t = t.split(";")[0]
    return " ".join(t.split())
