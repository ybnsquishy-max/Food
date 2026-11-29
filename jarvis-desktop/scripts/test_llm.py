"""Ask the brain one question and stream the answer (no audio).

    python scripts/test_llm.py "What's a good name for a cat?"
"""
import sys
import threading
import time

import groq

from _common import ROOT, settings
from llm import Brain, LLMError
from models import ModelError, available_models, choose
from personality import Personality

question = " ".join(sys.argv[1:]) or "Introduce yourself in one sentence."
s = settings(need_voice=False)
client = groq.Groq(api_key=s.groq_api_key, base_url=s.groq_base_url, max_retries=1)
try:
    choice = choose(available_models(client), s.stt_model, s.llm_model)
except ModelError as exc:
    print(f"FAILED: {exc}")
    raise SystemExit(1)
for n in choice.notes:
    print(n)
print(f"Model: {choice.llm}\nYou: {question}\nJarvis: ", end="", flush=True)
brain = Brain(client, choice.llm, Personality(s.personality_file))
t0, first = time.perf_counter(), []
try:
    for piece in brain.respond(question, threading.Event(), on_first_token=lambda: first.append(time.perf_counter())):
        print(piece, end="", flush=True)
except LLMError as exc:
    print(f"\nFAILED ({exc.kind}): {exc}")
    raise SystemExit(1)
print(f"\n(first word after {first[0] - t0:.2f}s, done after {time.perf_counter() - t0:.2f}s)" if first else "\n(no reply)")
