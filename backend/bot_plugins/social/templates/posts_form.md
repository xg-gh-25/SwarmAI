## The post: one text, or a few one after another

- `posts`: 1 to 6 texts, each at most `limits.text_max` long, counted as `counted` says; a program refuses
  a longer one. As few as it takes: one that says it all is better than three.
- The first stands alone: whoever reads only that has the point, and nothing in it announces the rest. Each
  later one adds a thing of its own. No numbering, no "thread".
- Plain text, with line breaks where the eye needs them. No hashtags unless the guide says so.
- `title`: what the person calls it in a list; no reader sees it. At most 60 characters.
- `blocks`: the ids of the blocks you used, all of them.

The post is this object:

```json
{"title": "…", "posts": ["…"], "blocks": ["b1"]}
```
