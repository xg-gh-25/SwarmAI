"""The last step of the signed-in start states: wait until the backend says it sees the key.

A page asks ``/health`` whether the person is signed in, and the backend answers it from a sample
it takes every 10 s (core/readiness_sampler.py). A page that loads before the next one shows the
sign-in banner instead of the chat. The argument is that URL; a backend that does not say so in
time fails the state, with what it said last.
"""
import json
import sys
import time
import urllib.request

until, said = time.monotonic() + 40, None
while said != "valid":
    if time.monotonic() > until:
        sys.exit(f"signed_in: the backend does not say the key is seen; last: {said!r}")
    time.sleep(0.2)
    try:
        with urllib.request.urlopen(sys.argv[1], timeout=5) as answer:
            said = json.load(answer)["auth"]
    except (OSError, ValueError, KeyError) as exc:      # a slow answer is not the last one
        said = f"{type(exc).__name__}: {exc}"
    print(f"{time.time():.1f} {said}")
