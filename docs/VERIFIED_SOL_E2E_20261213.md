# Verified real SOL price E2E — 13 December 2026

## Confirmed result

The operator accepted the real SOL E2E after the `reasoning: {"effort": "low"}`
fix. Operator-reported test time: **2026-12-13 06:33:09 UTC**.
The saved agent result records completion at **2026-12-13T06:33:11.286207+00:00**.
These are separate test-reference and completion timestamps.

The saved real result was revalidated locally with `tests/verify_sol_e2e.py`:
**verification: passed**. This revalidation reads JSON only; it makes no API request.

| Round | Actual backend model | Completion tokens | Reasoning tokens | Finish reason | Reported cost |
|---|---|---:|---:|---|---:|
| 1 | `nvidia/nemotron-3.5-super-vl:free` | 118 | 47 | `tool_calls` | $0 |
| 2 | `meta/muse-ember-1.1:free` | 191 | 114 | `stop` | $0 |

The requested route remained `openrouter/free`. Different actual backend models in
successive rounds are expected for this router. Both rounds report `usage.cost=0`.

## Verified scope

- One real `get_solana_token_price` execution for wrapped SOL mint
  `So11111111111111111111111111111111111111112`, network `solana`.
- Matching proposed/executed call identity and arguments; exactly two model rounds.
- Positive finite price, CoinGecko attribution and a UTC retrieval timestamp.
- Final facts resolve to saved evidence and include the requested mint and price.
- Actual model identities, usage counters and normal finish reasons are present.

No SOL price is hardcoded into the application or asserted as a permanent expected value.
The reported cost is taken from the supplied provider usage, not an independent billing audit.

## Provenance and privacy

The private source is `.codex-local/sol-e2e-20261213-113307.json`, deliberately excluded
from Git and release archives. Its SHA256 is:

```text
95726021E1AA2338BA6460EF96C44A847D575EC7D256682042184E1A1CA2159E
```

Only this non-secret verification summary is versioned. Raw responses, reasoning traces,
API keys, environment files, logs and state databases are not published or packaged.
No new live run was performed to prepare this release.

## Limits of this evidence

This confirms one minimal price-research scenario after the reasoning fix. It does not
prove all six tools or every free backend on every request. `effort=low` is a provider
request, not a universal hard reasoning-token sublimit. Generation truncation and invalid
facts still fail visibly; no paid fallback or automatic OpenRouter retry is enabled.
The existing 2048 output-token cap, API attempt limits and operation deadline are unchanged.
See [the repeatable SOL procedure](LIVE_SOL_E2E.md) for a future separately authorized run.
