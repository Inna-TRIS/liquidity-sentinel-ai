# Liquidity Sentinel AI

Solana Market Intelligence and Risk Research.

## Project Overview

Liquidity Sentinel AI is an evidence-backed market research
agent designed for the Long Tail hackathon.

Track: AI Agents.

The application combines real CoinGecko market data,
deterministic analytics, liquidity stress testing and
an AI tool-calling architecture.

## Features

- Live Solana market scanning
- Token price and metadata analysis
- Liquidity pool analytics
- Volume-to-reserve ratio calculations
- Interactive market charts and sorting
- Custom liquidity stress scenarios
- English and Russian user interface
- AI analysis with recorded market evidence
- Local dashboard without external hosting

## Agent Tools

1. get_solana_token_price
2. get_solana_token_info
3. get_trending_pools
4. analyze_pool_liquidity
5. analyze_token_price
6. stress_test_pool

All six tools have been tested against real CoinGecko data.

## Technology

- Python standard library
- HTML, CSS and JavaScript
- CoinGecko Pro REST API
- Solana onchain market data
- OpenRouter-compatible AI integration

Tested with Python 3.14.7.

## Quick Start

Python must be installed.

Windows:

    START.cmd

For AI-enabled mode:

    START_AI.cmd

Alternatively:

    python launch_dashboard.py

With AI enabled:

    python launch_dashboard.py --enable-ai

Open the dashboard in Microsoft Edge:

    http://127.0.0.1:8765/

The launcher requests missing API keys using hidden input.
Never commit or publish API credentials.

## Command Line

    python main.py --help
    python main.py market-scan --limit 10
    python main.py market-analyze --prompt "Analyze Solana liquidity"

AI analysis requires a working OpenRouter API key
and available model quota.

## How CoinGecko API is used

CoinGecko Pro REST API powers the market research tools:

- Solana onchain token prices and 24-hour changes
- Token metadata and risk indicators
- Trending liquidity pools
- USD reserves and trading volumes

These data drive deterministic analytics, turnover
calculations and illustrative liquidity stress scenarios.

The AI agent is designed to request market data through
six restricted tools and record their results as evidence.

[Powered by CoinGecko API](https://www.coingecko.com/en/api)

## How Solana is used

The application researches the Solana blockchain using
CoinGecko onchain endpoints with the network ID "solana".

Tokens are identified by their Base58 mint addresses.
Liquidity analysis uses Solana pool addresses.

The application does not require a wallet, sign transactions
or execute trades.

## Development

Built during the Long Tail hackathon in December 2026
as a standalone market research application.

## Testing

    python -m unittest discover -s tests -v

Latest offline test results:

- Total tests: 103
- Passed: 99
- Skipped external API tests: 4
- Failures: 0

The complete AI orchestration pipeline has passed
offline integration tests using simulated model responses.

Live AI model verification is pending.

## Security

- Localhost-only HTTP server
- Session token validation
- Host and origin validation
- Restricted tool registry
- Request size validation
- API credentials kept server-side
- AI mode disabled by default

The dashboard is intended for local demonstration,
not public production deployment.

## Limitations

Pool analysis currently covers trending Solana pools.
Stress scenarios are illustrative, not market forecasts.

A high volume-to-reserve ratio alone does not establish
fraud or future risk.

AI conclusions must be checked against recorded evidence.

The application does not execute financial transactions.

## Screenshots

### Live Solana market data

![Market overview](docs/screenshots/02_market_table.png)

### Token intelligence and liquidity stress testing

![Token analysis and stress testing](docs/screenshots/03_token_stress.png)

## Attribution

Market data provided by CoinGecko API.

Built for research and educational purposes.
