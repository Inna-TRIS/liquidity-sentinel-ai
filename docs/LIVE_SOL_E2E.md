# Minimal real SOL price end-to-end test — verified procedure

This procedure passed in the [recorded real run of 13 December 2026](VERIFIED_SOL_E2E_20261213.md)
after the reasoning fix. The saved result was subsequently revalidated offline.
It is one user request through the real model/tool loop, not a direct price-client smoke
check. Any repeat requires separate API-use authorization and available quota.
No fixed expected SOL price, canned model answer or synthetic success is used.

Expected successful cost: **two OpenRouter requests and one CoinGecko GET**.
OpenRouter POST has no automatic retry. A failed CoinGecko GET may retry once.
The existing minute/day budgets remain enforced; never reset counters to bypass them.
Do not run ping, model-list checks or the four external tests beforehand.

The requested asset is **wrapped SOL** on Solana, mint:
`So11111111111111111111111111111111111111112`.

Use this exact single prompt:

> Call get_solana_token_price exactly once for wrapped SOL mint So11111111111111111111111111111111111111112. Do not call any other tools. Then return only referenced facts for /network, /address, /price_usd, /source and /retrieved_at_utc from its evidence_id; interpretations must be an empty array.

Private API keys must already be available through the existing environment or private
`.env`. Keep `OPENROUTER_MODEL=openrouter/free` and the existing SQLite path. Key values
must never be placed in commands, screenshots or committed output.

## Windows PowerShell

Run the following only when authorized. A timestamped file prevents overwriting an older run.

```powershell
Set-Location D:\Liquidity_Sentinel_AI
$python = (Resolve-Path .venv\Scripts\python.exe).Path
New-Item -ItemType Directory -Force .codex-local | Out-Null
$runId = Get-Date -Format 'yyyyMMdd-HHmmss'
$result = ".codex-local/sol-e2e-$runId.json"
$log = ".codex-local/sol-e2e-$runId.stderr.log"
if ((Test-Path $result) -or (Test-Path $log)) { throw 'Run files already exist' }
$prompt = 'Call get_solana_token_price exactly once for wrapped SOL mint So11111111111111111111111111111111111111112. Do not call any other tools. Then return only referenced facts for /network, /address, /price_usd, /source and /retrieved_at_utc from its evidence_id; interpretations must be an empty array.'
& $python -B -X utf8 main.py market-analyze --prompt $prompt 1> $result 2> $log
if ($LASTEXITCODE -ne 0) { throw "Agent failed; inspect $result and $log. Do not automatically retry." }
& $python -B -X utf8 tests/verify_sol_e2e.py $result
if ($LASTEXITCODE -ne 0) { throw 'Evidence or provider metadata verification failed' }
```

## Linux

Run in the existing service WorkingDirectory, as its unprivileged user with the same
private environment and SQLite path. Do not change the running VPS for this preparation.

```sh
umask 077
mkdir -p .codex-local
run_id=$(date -u +%Y%m%d-%H%M%S)
result=".codex-local/sol-e2e-$run_id.json"
log=".codex-local/sol-e2e-$run_id.stderr.log"
if [ -e "$result" ] || [ -e "$log" ]; then
  printf '%s\n' 'Run files already exist' >&2
  exit 1
fi
prompt='Call get_solana_token_price exactly once for wrapped SOL mint So11111111111111111111111111111111111111112. Do not call any other tools. Then return only referenced facts for /network, /address, /price_usd, /source and /retrieved_at_utc from its evidence_id; interpretations must be an empty array.'
if python3 -B main.py market-analyze --prompt "$prompt" > "$result" 2> "$log"; then
  python3 -B tests/verify_sol_e2e.py "$result"
else
  printf '%s\n' 'Agent failed; retain output and log. Do not automatically retry.' >&2
  exit 1
fi
```

## Offline verification after the run

`tests/verify_sol_e2e.py` only reads saved JSON. It does not load keys or make requests.
It requires:

- Successful status, exactly one executed price tool and matching SOL mint/network.
- Positive finite USD price, CoinGecko attribution and a UTC retrieval timestamp.
- Verified JSON references matching the saved facts; price and address present, no interpretations.
- Two model rounds with actual backend identity, usage counters and normal finish reasons.
- Matching proposed/executed call IDs and arguments, and the saved final model message.

Missing metadata is a verification failure, not a reason to invent it or automatically rerun.
The free router may select a different backend in each round; both identities are reported.
A saved JSON check is not an independent second price source or proof of market accuracy.
Review the actual response and displayed references manually. The linked verification
summary records the accepted real run; private raw output remains excluded from Git and
archives. Release preparation did not perform another real API request.
