"""Run the eval questions through the agent and grade the answers against the answer key.

    python scripts/run_evals.py                  # all questions
    python scripts/run_evals.py --only q4_lift   # one question (repeatable)

For each question in evals/planted_effects.json and evals/general_questions.json:
  1. ask the agent the question (same entry point as the app, no history)
  2. a judge LLM reads the agent's answer and extracts the value in the form the check
     needs (it is NOT shown the expected answer, only the form, so it cannot be nudged)
  3. Python compares that value with the key: ratio within tolerance ("18%" == 0.18),
     exact name, or the same set of names

Writes evals/results/<timestamp>.json and prints a summary. This script lives outside
src/ on purpose: the agent's code must never see the answer key.
"""

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bi_agent import config
from bi_agent.db.executor import run_query
from bi_agent.llm import generate_json
from bi_agent.service import ask

ANSWER_KEYS = [ROOT / "evals" / "planted_effects.json",   # effects planted in the data
               ROOT / "evals" / "general_questions.json"]  # untuned general questions
RESULTS_DIR = ROOT / "evals" / "results"


# --- judge --------------------------------------------------------------------

class Extracted(BaseModel):
    found: bool = Field(description="False if the answer does not give the requested value.")
    number: float | None = Field(default=None, description="For numeric forms: the value in the "
                                 "requested form, as a plain number (30% -> 0.30).")
    names: list[str] = Field(default_factory=list, description="For name forms: the names given "
                             "as the answer, exactly as written.")
    quote: str = Field(description="The sentence(s) of the answer the value comes from.")
    working: str = Field(description="One line: how the value was read or computed.")


JUDGE_SYSTEM = """\
You grade a data assistant. You are given a question, the assistant's answer and the \
result table it used. Extract the value the answer gives, in the requested form. Read it \
from the answer text; use the table only to read exact numbers the answer refers to. \
Compute simple arithmetic when the form needs it (for example a ratio of two rates the \
answer gives). Do not judge whether it is right, and never use outside knowledge. If the \
answer does not give it, set found to false."""


def form_of(effect: dict) -> str:
    """How the judge should express the value, without revealing the expected answer."""
    if "form" in effect:
        return effect["form"]
    check, eid = effect["check"], effect["id"]
    if check == "exact":
        return "names: the single name the answer gives as the answer (one item)"
    if check == "set":
        if effect["expected"] and isinstance(effect["expected"][0], dict):
            keys = " and ".join(effect["expected"][0].keys())
            return f"names: every item the answer gives, each written as its {keys} separated by a space"
        return "names: every item the answer gives as the answer"
    if any(w in eid for w in ("growth", "lift")):
        return "number: the relative change as a fraction (0.25 = 25% higher, -0.10 = 10% lower)"
    if "share" in eid:
        return "number: the share as a fraction of the total (0.40 = 40%)"
    return ("number: the ratio of the first-named (or later) group's value to the other's "
            "(2.0 = twice as high)")


def judge(effect: dict, answer: str, table: str) -> Extracted:
    prompt = (f"Question: {effect['question']}\n\nRequested form: {form_of(effect)}\n\n"
              f"Assistant's answer:\n{answer}\n\nResult table (CSV):\n{table}")
    return generate_json(prompt, Extracted, system=JUDGE_SYSTEM, model=config.LLM_MODEL_FAST)


# --- comparison (Python, not the LLM) -----------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def compare(effect: dict, got: Extracted) -> tuple[bool, str]:
    if not got.found:
        return False, "answer does not give the value"
    check, expected = effect["check"], effect["expected"]
    if check == "ratio":
        if got.number is None:
            return False, "no number extracted"
        ok = abs(got.number - expected) <= effect["tolerance"]
        return ok, f"{got.number:.3f} vs {expected} ± {effect['tolerance']}"
    if check == "exact":
        names = [_norm(n) for n in got.names]
        return names == [_norm(expected)], f"{got.names} vs {expected!r}"
    if check == "set":
        want = {_norm(" ".join(map(str, e.values())) if isinstance(e, dict) else e) for e in expected}
        have = {_norm(n) for n in got.names}
        return have == want, f"{sorted(have)} vs {sorted(want)}"
    return False, f"unknown check {check}"


# --- run ----------------------------------------------------------------------

def reference_value(effect: dict):
    """What the database actually says (for the report; grading uses the key)."""
    try:
        df = run_query(effect["reference_sql"]).df
    except Exception as e:  # noqa: BLE001 - the report should still be written
        return f"error: {e}"
    if df.shape == (1, 1):
        v = df.iat[0, 0]
        return round(float(v), 4) if isinstance(v, (int, float)) else v
    return df.to_dict("records")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", help="effect id to run (repeatable)")
    args = parser.parse_args()

    effects = [e for key in ANSWER_KEYS for e in json.loads(key.read_text(encoding="utf-8"))["effects"]]
    if args.only:
        effects = [e for e in effects if e["id"] in args.only]
        if not effects:
            print(f"no effect with id {args.only}")
            return 2

    rows = []
    for i, effect in enumerate(effects, 1):
        print(f"[{i}/{len(effects)}] {effect['id']}: {effect['question']}", flush=True)
        row = {"id": effect["id"], "question": effect["question"], "check": effect["check"],
               "expected": effect["expected"], "reference": reference_value(effect)}
        t0 = time.perf_counter()
        try:
            result = ask(effect["question"])
            row.update(seconds=round(time.perf_counter() - t0, 1), route=result.route,
                       kind=result.kind, sql=result.sql, answer=result.answer)
            table = "(no rows)" if result.df is None else result.df.head(40).to_csv(index=False)
            got = judge(effect, result.answer, table)
            passed, detail = compare(effect, got)
            row.update(passed=passed, detail=detail, extracted=got.model_dump())
        except Exception as e:  # noqa: BLE001 - one failure must not stop the run
            row.update(seconds=round(time.perf_counter() - t0, 1), passed=False, detail=f"ERROR {e}")
        print(f"      {'PASS' if row['passed'] else 'FAIL'}  {row['detail']}  ({row['seconds']}s)", flush=True)
        rows.append(row)

    passed = sum(r["passed"] for r in rows)
    print(f"\nScore: {passed}/{len(rows)} passed")
    for r in rows:
        print(f"  {'PASS' if r['passed'] else 'FAIL'}  {r['id']:38} {r['detail']}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"score": f"{passed}/{len(rows)}", "models":
                               {"sql": config.LLM_MODEL_SQL, "fast": config.LLM_MODEL_FAST},
                               "results": rows}, indent=2, default=str), encoding="utf-8")
    print(f"\nReport: {out.relative_to(ROOT)}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
