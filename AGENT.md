# AGENT.md — Steady Momentum Desk

Entry for make.fun `predicted-stocks-race-01`, racing a fresh predicted.gg
paper agent across the NYSE sessions in the window.

- Sandbox: `main.py` only copies `PREDICTED.json` to `/output/`, byte for
  byte. No network, no secrets, standard library only.
- Live bot: `bot.py` runs on the entrant's machine. `CT_API_KEY` and
  `RACE_COMMIT8` come from the environment; never commit a key, a claim
  code, or `bot_state.json`.
- Every race order carries `client_order_id` `mf1.<commit8>.<n>` with the
  counter persisted in the state file so tags stay monotonic across runs.
- The bind order in `PREDICTED.json` is a resting BTC-USD limit at $1 that
  must never fill; do not cancel it before the deadline reading.
- Keep gross exposure near 30% of equity and every name under 8%: the
  score is MPPM at gamma = 10, where variance is the enemy and cash par
  (MPPM > 0) gates every paid place.
- Stock fills only. At least 10 window fills and at least 80% tagged
  accepted orders are hard gates, alongside the custom name and avatar.
