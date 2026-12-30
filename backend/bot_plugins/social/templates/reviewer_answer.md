## What to hand back

This block, once, and nothing after it, with the whole corrected post as `note`, also when the score is
low:

```review-json
{"score": 8, "reason": "…", "changes": [{"what": "…", "why": "…"}], "note": {…the post as above…}}
```

- `score`: a whole number.
- `reason`: one or two sentences for the person, why it has this score.
- `changes`: what you changed and why, the most important first; empty when nothing.
- `reason` and `changes` are in the language `answer_in` names.

Write the word `review-json` behind three backticks only there.
