# Liquidity Sentinel AI

**Evidence-backed Solana market research, powered by CoinGecko API and a tool-calling AI agent.**

Built for **Long Tail — CoinGecko API × Superteam Solana Hackathon 2026**, **AI Agents** track.
Competition application version: `38edc60b4ad80f1f096ea62732f65a4ca1a98d72`.

[Open the live demo](https://liquidity.83-141-96-87.sslip.io/) ·
[Source code](https://github.com/Inna-TRIS/liquidity-sentinel-ai) ·
[Verified SOL E2E](docs/VERIFIED_SOL_E2E_20261213.md)

If the hosted demo requests authentication, judge access is provided separately. No access
credentials are included in this repository.

## What it does

Liquidity Sentinel AI helps researchers inspect Solana tokens and liquidity pools, compare
market activity, explore reserve-reduction scenarios and request a concise, evidence-backed
AI report. It combines live CoinGecko data with deterministic analytics rather than asking
a language model to invent market numbers.

- Scan trending Solana pools and compare liquidity, daily volume and volume/reserve ratios.
- Inspect token price, daily change, metadata and available security indicators.
- Analyze a pool by its exact Solana address, independently of its trending status.
- Apply illustrative liquidity shocks, including a user-selected percentage reduction.
- Let a model select from six restricted tools and reference the data used in its answer.
- Inspect the original tool evidence and available provider metadata in the dashboard.

The interface supports English and Russian. This is an on-demand research application:
it does not run unattended monitoring, connect wallets, sign transactions or execute trades.

## Demo Video

[Watch the hackathon demo on X](https://x.com/ivannova0114/status/2132124286530007295)

**Duration:** 1 minute 57 seconds. **Audio:** English. **Subtitles:** English.

## Competition screenshots

The three supplied competition images are included unchanged. Market values are historical
snapshots captured in the screenshots, not a promise of current prices or liquidity.

### Market overview

![Solana market overview with sample liquidity, daily volume and turnover comparisons](docs/screenshots/01_market_overview.png)

*Ten sampled Solana pools, known liquidity and 24-hour volume, and a comparison of
volume-to-reserve ratios. Sample totals do not represent the entire Solana market.*

### Pool comparison table

![Trending Solana pool table with liquidity, daily volume and volume-to-reserve ratios](docs/screenshots/02_token_and_stress.png)

*Compare liquidity, 24-hour trading volume and turnover ratios across the sampled pools.
The values reflect the captured market snapshot.*

### Evidence-backed AI analysis

![Completed wrapped-SOL AI price analysis with references to CoinGecko tool evidence](docs/screenshots/03_ai_market_analyst.png)

*A completed wrapped-SOL price request with verified facts and links to the corresponding
tool evidence. The token-intelligence and liquidity-stress controls are also visible.*

Market data in these screenshots: [Powered by CoinGecko API](https://www.coingecko.com/en/api).

## Architecture

The application uses a Python standard-library backend and an HTML/CSS/JavaScript dashboard.
No third-party Python runtime packages are required.

```mermaid
flowchart LR
    UI[Dashboard or CLI] --> Agent[Bounded tool-calling agent]
    Agent <--> LLM[OpenRouter free models]
    Agent --> Tools[Allowlisted tool registry]
    UI -->|Manual analysis| Tools
    Tools <--> CG[CoinGecko Pro: Solana data]
    Tools --> Evidence[Tool evidence and deterministic analytics]
    Evidence --> Agent
    Agent --> Verify[Fact and reference validation]
    Verify --> UI
```

| Component | Responsibility |
|---|---|
| `app/ui/` | Dashboard, localhost HTTP server and CLI |
| `app/agent/agent.py` | Bounded model/tool conversation and tool-call validation |
| `app/agent/market_agent.py` | Evidence recording, structured final-answer checks and report assembly |
| `app/agent/market_tools.py`, `risk_tools.py` | The six market and research tools |
| `app/api/` | CoinGecko/OpenRouter clients, bounded HTTP transport and persistent attempt counters |
| `app/data/`, `analytics/`, `stress/` | Data normalization, daily-change labels and deterministic scenarios |
| `app/runtime.py` | Shared operation deadline and resource limits |
| `tests/` | Offline regression suite and saved-result verification |

The model proposes calls; the application validates and executes them locally. Results
return to the model as tool messages. Final factual values are copied from checked tool
results, while qualitative model interpretations are explicitly marked unverified.

## Six agent tools

| Tool | Purpose |
|---|---|
| `get_solana_token_price` | Fetch the USD price and available 24-hour change for an exact Solana mint |
| `get_solana_token_info` | Retrieve token metadata and available authority, honeypot and GT Score indicators |
| `get_trending_pools` | Fetch a bounded sample of trending Solana liquidity pools |
| `analyze_pool_liquidity` | Retrieve a pool by exact address and calculate its daily volume/reserve ratio |
| `analyze_token_price` | Classify the observed 24-hour change using explicit descriptive thresholds |
| `stress_test_pool` | Calculate remaining reserves under default or custom percentage shocks |

Missing optional data remains unknown. Invalid addresses, malformed responses and unavailable
required data produce explicit errors rather than fabricated results.

## How CoinGecko API is used

CoinGecko Pro REST is the application's market-data source, not an optional decoration.
Its Solana onchain endpoints supply the inputs used by both manual analysis and the AI tools:

- `/onchain/simple/networks/solana/token_price/{address}` — USD price and daily change.
- `/onchain/networks/solana/tokens/{address}/info` — token metadata and available risk indicators.
- `/onchain/networks/solana/trending_pools` — the market-scan sample.
- `/onchain/networks/solana/pools/{address}` — exact-address pool data.

CoinGecko responses drive the turnover calculations and reserve scenarios. Results identify
the source and retrieval time. API keys stay on the server and are not delivered to the browser.

[Powered by CoinGecko API](https://www.coingecko.com/en/api).

## How Solana is used

All research tools target network ID `solana`. Tokens are identified by exact Base58 mint
addresses, and pools by exact pool addresses; accepted addresses must decode to 32 bytes.
The verified minimal scenario researches wrapped SOL mint
`So11111111111111111111111111111111111111112`.

Solana onchain market data is the integration. A wallet, transaction or trading account is
not required to use the application.

## Install and run

Requirements: Python 3.10 or newer; Python **3.14.7** was used for the recorded offline tests.
An internet connection and private CoinGecko Pro/OpenRouter keys are needed for live analysis.
Offline tests require neither keys nor external network access.

```sh
git clone https://github.com/Inna-TRIS/liquidity-sentinel-ai.git
cd liquidity-sentinel-ai
```

### Windows

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe launch_dashboard.py --enable-ai
```

Alternatively, use `START.cmd` for manual research or `START_AI.cmd` for AI-enabled mode.

### Linux or macOS

```sh
python3 -m venv .venv
.venv/bin/python launch_dashboard.py --enable-ai
```

The launcher prompts for missing keys using hidden input. You can instead copy
[`.env.example`](.env.example) to a private `.env` and fill it locally. Existing environment
variables take precedence. Keep `.env` and every credential outside Git.

Open **http://127.0.0.1:8765/**. Omit `--enable-ai` to start without AI analysis.
No `pip install` step is needed: the runtime uses only the Python standard library.

For CLI research, replace `python` below with the same virtual-environment executable
shown above if the environment is not activated:

```sh
python main.py --help
python main.py market-scan --limit 10
python main.py market-analyze --prompt "Analyze trending Solana liquidity pools and explain the limitations."
```

`market-scan` and `market-analyze` make live API requests and consume quota. They are not
offline tests. A reproducible minimal price scenario is documented in
[the SOL E2E procedure](docs/LIVE_SOL_E2E.md); running it again requires separate authorization.

## Evidence and reliable completion

Every successful tool execution receives an evidence ID such as `E1`. The model references
scalar values using JSON pointers; the application resolves those pointers before showing facts.
For example, `E1/price_usd` refers to a field in a recorded tool result, not an invented price.

Contradictory values, unknown references, malformed structured output, duplicate tool-call IDs
and abnormal generation endings are rejected. A truncated answer is never reported as complete.
A failed run retains available evidence and provider metadata, with no automatic OpenRouter retry.
Model identity, usage and finish reasons are recorded only when supplied by the provider.

## Confirmed validation

| Check | Confirmed result |
|---|---|
| Automated suite | **171 tests: 167 passed, 4 external tests skipped; no failures/errors** |
| Real Windows SOL E2E | **Passed** after the reasoning policy fix on 13 December 2026 |
| Hosted VPS web-interface E2E | **Passed**, confirmed by the project owner; completed AI output appears in the third screenshot |
| Saved Windows evidence/provider verification | **Passed**, revalidated offline |

The accepted Windows run used `nvidia/nemotron-3.5-super-vl:free` in round one and
`meta/muse-ember-1.1:free` in round two. The final round reported **191 completion tokens**,
**114 reasoning tokens**, `finish_reason=stop` and **$0 reported cost**.
See [the dated verification record](docs/VERIFIED_SOL_E2E_20261213.md) for scope and provenance.
This confirms the recorded scenarios, not every free backend or every possible research request.

Run the complete offline suite with:

```sh
python -B tests/run_offline.py
```

The runner blocks external DNS/connections, disables the four live API tests and keeps
temporary files inside the project. Synthetic unit-test fixtures are not presented as live results.
No new live calls were made while preparing this competition README.

## Free models and API limits

Only **`openrouter/free`** is allowed, with no paid fallback. It can select a different free
backend in each round. Availability, tool-calling quality and upstream quotas can vary.
`reasoning: {"effort": "low"}` reduces requested reasoning effort but is not a universal hard
reasoning-token cap; providers can map, ignore or reject unsupported controls.

| Resource | Existing application limit |
|---|---|
| Model conversation | At most 3 rounds and 6 executed tools per analysis |
| Model output | 2048 tokens per request, including reasoning where counted by the provider |
| Model context/request payload | 64 KiB of UTF-8 JSON |
| External HTTP response | 1 MiB |
| Overall analysis deadline | Up to 60 seconds |
| OpenRouter local attempt budget | 3 per minute, 20 per day |
| CoinGecko local attempt budget | 10 per minute, 200 per day |
| Admission | One active external operation; busy requests receive HTTP 503 |

The persistent SQLite counter counts failed attempts and GET retries. OpenRouter POST is
not retried automatically; CoinGecko GET can retry once within the same limits. A successful
minimal SOL E2E normally takes two model requests and one CoinGecko GET. Upstream limits
apply independently. Do not reset counters or raise daily ceilings to bypass quota limits.
The default state file is `api_budget.sqlite3`; an explicit private writable path can be set
with `LIQUIDITY_API_BUDGET_DB`. See `.env.example` for the other existing settings.

## Security and deployment

Keys remain server-side. Host, Origin, session-token and request-size checks protect the
local backend; external redirects are disabled and official HTTPS API origins are allowlisted.
The browser token is CSRF protection, not a user login. For a hosted demo, retain HTTPS,
reverse-proxy authentication and a backend bound to `127.0.0.1:8765`.

The existing server entry point is unchanged:

```sh
python -m app.ui.server --enable-ai --public-origin https://your-domain.example
```

Use the actual deployment origin and existing unprivileged service account. Keep keys,
service credentials, private logs and the SQLite state outside the published source. Preserve
existing counters during upgrades. System DNS/TCP establishment can depend on OS timeout
behavior even though established HTTPS connections are protected by a deadline watchdog.

## Research limitations

- This is a research and educational tool, not investment advice or an automated trading system.
- A daily price change is not historical volatility; the agent does not fetch historical price series.
- High turnover alone does not prove manipulation, fraud or future risk.
- Stress scenarios reduce reserves arithmetically. They are not forecasts, AMM price-impact
  models, slippage estimates or calculations of an investor's losses.
- Missing security indicators are unknown, not proof that a token is safe. Token metadata
  and qualitative model interpretations may be incomplete or incorrect.
- Screenshots and recorded E2E data are dated snapshots; current market values may differ.

## Copyright and Usage Rights

Copyright © 2026 Inna Ivanova. All rights reserved.

See [Copyright Notice](COPYRIGHT.md) for the usage rights for the original project code,
including permission for hackathon organizers and judges to install, run and evaluate it
for competition purposes, and the exceptions for applicable law and GitHub's Terms of Service.
Third-party libraries, services, trademarks and data remain subject to their respective
licenses and terms.

## Further documentation

- [Builder Kit integration](docs/BUILDER_KIT.md)
- [Verified SOL E2E record](docs/VERIFIED_SOL_E2E_20261213.md)
- [Repeatable SOL E2E procedure and offline verifier](docs/LIVE_SOL_E2E.md)

Built during the December 2026 hackathon as a standalone market-research application.
Market data attribution: [Powered by CoinGecko API](https://www.coingecko.com/en/api).
