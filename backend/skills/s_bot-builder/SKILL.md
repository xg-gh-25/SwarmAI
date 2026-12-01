---
name: bot-builder
description: "Build a new Bot with the person in chat, one question at a time, and leave it as a draft they enable on the Bots page. TRIGGER: \"build a Bot\", \"make me a Bot that\", \"建个 Bot\", \"帮我建一个 Bot\". NOT FOR: changing a running Bot."
input_type: text
output_type: text
tier: lazy
---
# Bot builder

> This skill loads full instructions on activation. Read INSTRUCTIONS.md before proceeding.

A Bot answers for one result the person names (its goal), reads the inputs this product
already has, wakes on new input or at a time of day, and does only the actions this
product already has, each automatic or the person's. This skill only puts existing parts
together: what needs a new input or a new action is code to write first, never a Bot.

It writes `Bots/<id>/bot.yaml`, `SOP.md` and `scripts/<measure>.py` in the workspace, then
asks the daemon for the draft. It never writes a policy, a goal or an acceptance: the
person does that on the Bots page when they enable the draft.
