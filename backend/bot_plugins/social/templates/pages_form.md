## The post: a text and picture pages

The limits are in `limits`, in characters, where a letter is a whole one; a program refuses what is
outside them.

- `title`: honest without the text. `title_form` says what it is: `claim`, `question` or `contrast`.
- `body`: short paragraphs with an empty line between them; it stands without the pages.
- `tags`: 4 to 7 that a reader would search for, no `#`, no spaces.
- `cards`: as many pages as the template needs, never more than `page_max`. One line of thought; each
  page is clear alone.
- `blocks`: the ids of the blocks you used, all of them.

{{cards}}

The post is this object:

```json
{"title": "…", "title_form": "claim", "body": "…", "tags": ["…"], "blocks": ["b1"],
 "cards": [{"type": "big", "tag": "…", "lines": ["…"], "note": "…"}, {"type": "text", "title": "…", "paras": ["…"]}]}
```
