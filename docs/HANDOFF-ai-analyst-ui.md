# Handoff: AI Analyst page + drawer UI (Claude), 2026-11-26

## Part 2: drawers across the app (22:05 IST) — DONE 22:20 IST, files released, `web/dist` rebuilt
Result: drawer 440px (`wide` 640px), slides in fully from the right, title and close on one line, 32px close,
thin scrollbar, optional pinned `footer` (`.dialog-footer`, `.dialog-footer-note`). Past calls got column headers
(Candle / Call / Move). AI prompt drawer is wide, formatted by section, with Copy prompt in the footer.
The prompt text fix needs a server restart; prompts already saved (26 Nov) keep their old line breaks.
Edited (exact-string edits only):
- `web/src/components/Dialog.tsx` (whole file): `footer` slot, close button class.
- `web/src/design-system.css`: only the drawer block (`/* Drawer: ...` to `@keyframes cc-drawer-in`).
- `web/src/components/PredictionView.tsx`: only the three `<Dialog drawer ...>` blocks.
- `web/src/components/CallDetails.tsx`: only `Calls` (column header row).
- `web/src/pages/AIAnalyst.tsx` (whole file): prompt drawer.
- `app/ai_analyst.py`: only the prompt's "Rules" text (three lines missing their `\` continuation).
Not touched: `web/src/pages/PredictionData.tsx` and `prediction-data.css` (Codex is working there; its drawers
pick up the shared drawer styling automatically, nothing in them needs to change).

## Part 1: AI Analyst page layout (21:55 IST) — DONE
`web/src/pages/AIAnalyst.tsx`; `web/dist` rebuilt at ~21:52 IST. Frontend only.
- Desktop: one row, prompt + paste on the left (`lg:grid-cols-[1.15fr_1fr]`), today's answers on the right.
- The prompt text opens in a right-side drawer ("View prompt"); a hidden textarea stays for the copy fallback.
- While open: Copy prompt, chat links, one hint line, paste box, AI picker and Save in one row. "Replace answer"
  when that AI already pasted.
- After the deadline: no disabled paste box; an amber note says it is closed and when the next prompt is ready
  (next weekday at `opens_at`, computed in the browser).
- Checked with Playwright headless shell at 1391x619 (mocked /api): both states fit without scrolling to the panels.
