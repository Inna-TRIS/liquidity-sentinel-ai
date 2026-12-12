# Long Tail Builder Kit integration

Liquidity Sentinel AI is a request-driven Solana research agent in the AI Agents track.
It uses Python standard library clients and direct CoinGecko Pro REST, not MCP.
No global skills, MCP servers or extra runtime dependencies are required.

## Implemented

- Six registered production tools: token price, token info, trending pools,
  exact-address pool liquidity, rule-based daily price change, illustrative reserve shocks.
- Official exact pool endpoint: `GET /onchain/networks/solana/pools/{address}`.
  Reference: https://docs.coingecko.com/reference/pool-address
- OpenRouter-compatible tool conversation: at most three model requests and six tools.
- Evidence IDs and scalar JSON-pointer references. Values are copied from tool results.
- Strict local validation of the model's JSON report; unsupported/unstructured output fails.
- Unverified model interpretation is separate from source data. No prewritten analysis fallback.
- Provider metadata and tool sequence returned on success and expected failures.
- Persistent API-attempt counters, bounded HTTP responses/context, deadline and admission control.

## Verification boundary

Automated offline tests use explicitly synthetic market/model fixtures.
They do not establish current CoinGecko availability or real model research quality.
A live end-to-end run after these changes has NOT been performed.
See README for the separately authorized live procedure and deployment settings.
No quota was spent to inspect the official documentation.

## Official references

- https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data/
- https://faint-thicket-5vqq.here.now/
- https://faint-thicket-5vqq.here.now/recipes/market-agent/
- https://docs.coingecko.com/
- https://openrouter.ai/openrouter/free

Market data attribution: Powered by CoinGecko API.
