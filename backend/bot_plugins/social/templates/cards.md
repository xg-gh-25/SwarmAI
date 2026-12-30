`card_types` gives the types and their fields. A number is the most characters a text may have, counted as
`a_character` says (letters, digits and spaces are half of one); `?` marks a
field you may leave out; `[2, 5, x]` is a list of 2 to 5 entries of x; `[40, 40]` is a row of two
texts. All `paras` of a page have at most 190 characters together. The limits of a page do not all fit at
once: `a_page_holds` says what does beside the longest title. A page that is too full is refused.

- `big`: a claim in large type, for the cover. `tag`, `lines` and `note` together say what thing this is about
  and what happened to it, to somebody who knows nothing of the topic and has not seen the title: "all passed"
  needs what passed, and in what. Break its `lines` where the voice would pause.
- `number`: two numbers against each other, only when the contrast is the argument.
- `compare`: two ways side by side. About 18 characters a cell read well.
- `text`: one step of the argument.
- `list`: things beside each other. `steps`: causes or an order.

**A page is worth the swipe.** The steps of a template are an order, not a page each: one that comes to two short
sentences goes on the page beside it. What one page said, no other says again, the cover's case included. A
page's `title` says its point, it does not announce it: the titles alone tell the story.

Texts are plain: no markup. A line of a page's `title` holds about 8 characters: a longer one has one line
break (`\n`), at a pause and never inside a word. The post's own `title` has none.
