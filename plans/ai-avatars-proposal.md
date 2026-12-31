# Proposal: a small mark for each AI

Status: proposal and mock only. Nothing built.
Mock: `plans/mocks/ai-avatars.html` (also https://claude.ai/artifact/LjS9TFgv9weE526WKCAoD9)

## Why

Group setup cards read "Same as chat · high", "GPT-6.2-Sol · xhigh", "Gemini Neon · high".
You have to read the model name to know which AI a member is, and "Same as chat" names no
model at all.

## No company logos

Proseview is public, and all three companies restrict their logos:

- Claude: using the logo in another product needs Anthropic's written permission.
- OpenAI: only under its brand terms or with permission, and it may not be recolored.
- Google: product icons need approval.

So Proseview draws its own marks. Plain-text names stay as they are.

## The marks

- Shape tells the AI:
  - Claude: a circle with "Cl"
  - Codex: a rounded square with a `>_` prompt
  - Agy: a diamond with an "A"
- Color tells the Group seat. Proseview already gives each seat a color (`is-critic-1/2/3`:
  blue, amber, green), so two members on the same AI still differ, and the name is always
  shown next to the mark.
- In single chats there is no seat, so the mark is gray.
- The marks are inline SVG drawn with `currentColor`: a 16% fill, a 1.5px outline and the glyph.

## Where they go

1. **Group setup cards:** the mark is left of the member name.
2. **"Same as chat" names the model:** "Opus 5.5 · high · same as chat".
3. **Model picker:** the mark sits in the header. The first row reads "Same as individual chat: now Opus 5.5 · high".
4. **Group replies:** the mark replaces the 7px dot before `.chat-message-name`. When one member
   sends several replies in a row, it shows once.
5. **Group History:** each row shows small overlapping marks for the members.
6. **Single chats:** small gray marks on the Codex / Claude / Agy dock tabs, and the mark in
   place of the dot above each reply.

They stay out of buttons like Polish and the Overview.

## Bubbles or open replies

The mock shows both versions:

- A. Open replies with the avatar in the header (recommended). Replies keep the full width and
  no box, as set on Dec 29.
- B. WhatsApp bubbles. The avatar sits in a left gutter and the name is in the seat color
  inside a tinted bubble. This costs about 40px of dock width and brings back the boxes
  around agent replies.

Your own messages keep their right-hand bubble in both versions.

## Code notes

- `69-group-composer.js` `paintChip()` shows "Same as chat" when no model is pinned and the
  catalog has no default.
- Claude's default comes only from `user_model_defaults()`, the `model` field in settings.
  `claude_agent_client._model_rows()` drops the CLI's own "default" row, which says which
  model the default resolves to. Keeping that row would let the chip name the real model.
- Seat colors: `app.css` around `.group-turn-card.is-critic-1`.
- Reply dot: `.chat-message-card .chat-message-name::before`.
- Dock tabs: `#utilityTabCodex`, `#utilityTabClaude`, `#utilityTabAgy` in `index.html.j2`.
