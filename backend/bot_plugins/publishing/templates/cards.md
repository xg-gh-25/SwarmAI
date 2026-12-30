`card_types` gives the types and their fields. A number is the most characters a text may have, counted as
`a_character` says (letters, digits and spaces are half of one); `?` marks a
field you may leave out; `[2, 5, x]` is a list of 2 to 5 entries of x; `[40, 40]` is a row of two
texts. All `paras` of a page have at most 190 characters together. The limits of a page do not all fit at
once: `a_page_holds` says what does beside the longest title. A page that is too full is refused.

- `big`: a claim in large type, for the cover. Break its `lines` where the voice would pause.
- `number`: two numbers against each other, only when the contrast is the argument.
- `compare`: two ways side by side. About 18 characters a cell read well.
- `text`: one step of the argument.
- `list`: things beside each other. `steps`: causes or an order.

Texts are plain: no markup. A `title` may hold one line break (`\n`); a longer one needs it, at a
pause and never inside a word.
