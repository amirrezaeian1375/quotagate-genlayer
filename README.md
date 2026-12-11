# QuotaGate

`QuotaGate` is a GenLayer Intelligent Contract that verifies whether a planned batch of API requests fits within a provider's published rate-limit documentation before an on-chain workflow, agent job, or escrow releases funds or dispatches work.

Public API providers publish rate limits in human-readable documentation pages rather than on-chain feeds, and the applicable cap depends on both endpoint scope (for example, `Primary REST API` vs `Git LFS API`) and authentication tier (`UNAUTHENTICATED`, `AUTHENTICATED`, `FREE`, or `PAID`). `QuotaGate` uses GenLayer consensus to extract the published numeric cap and time window from the official HTTPS documentation page, grounds that extraction against verbatim source text, and then runs deterministic integer math to record an auditable capacity receipt.

## Why GenLayer

A traditional smart contract cannot read live documentation pages or resolve which paragraph applies to a given API scope and authentication tier. At the same time, delegating the entire decision to a single model prompt is unsafe because models can miscalculate reserve percentages, silently convert hours into minutes when burst rules forbid it, or invent numbers that are not on the page.

`QuotaGate` separates those two responsibilities:

1. **Nondeterministic web retrieval and grounded extraction (`gl.vm.run_nondet`)**: Leader and validator nodes independently fetch the registered HTTPS documentation URL via `gl.nondet.web.get`, strip executable/markup tags (`<script>`, `<style>`, `<noscript>`, HTML comments), extract the published integer `max_requests`, canonical `window` (`SECOND`, `MINUTE`, `HOUR`, `DAY`), and a verbatim `quote`, and deterministically verify that the quote appears in the stripped page text and contains both the exact standalone number and a matching window keyword.
2. **Deterministic capacity gating (outside `run_nondet`)**: Once consensus settles on the extracted policy facts, pure Python integer math applies the caller's safety buffer (`reserve_pct`), checks window compatibility without guessing burst conversions, computes `usable_requests`, `headroom`, and `deficit`, and stores an immutable receipt.

## Consensus and Validator Logic

Inside `_verify_published_limit`, the custom `validator_fn` enforces strict factual equivalence rather than format-only checks:

- **Structured error handling**: If the leader fails with `[LLM_ERROR]` (malformed JSON), the validator returns `False` to force leader rotation. If the leader raises `[TRANSIENT]` (HTTP 429 or 5xx, network failure) or `[EXTERNAL]` (other non-200 HTTP responses), the validator runs its own fetch and agrees only when it hits the same error class.
- **Independent quote grounding on both nodes**: Even before comparing numbers, the validator checks the leader's `quote`, `max_requests`, and `window` against the validator's own freshly fetched and stripped page text. Forged quotes, numbers pulled from `<script>` blocks, substring number mismatches (`30` inside `300`), or mismatched window units fail closed to `UNCLEAR` or are rejected (`False`).
- **Fact equivalence with span tolerance**: Validators run their own extraction and require exact equality on `(applicable, max_requests, window)`. Two honest models may quote slightly different valid sentence spans around the same rule, so exact fact equality is enforced while any grounded supporting quote from the page is accepted.

## Deterministic Verdict Rules

Given consensus facts `(applicable, max_requests, window)` and caller inputs `(planned_requests, window_unit, reserve_pct)`:

- Usable capacity is computed with integer floor division:
  `usable_requests = (max_requests * (100 - reserve_pct)) // 100`
- Verdict outcomes:
  - `UNCLEAR`: No unambiguous numeric limit and time window could be grounded for the requested scope and tier (`usable_requests = 0`).
  - `WINDOW_MISMATCH`: A valid limit was found, but its published window differs from `window_unit` (for example, `HOUR` vs `MINUTE`). `QuotaGate` refuses silent unit conversion because hourly quotas rarely permit full-rate per-minute bursts.
  - `FITS`: `window == window_unit` and `planned_requests <= usable_requests` (`headroom = usable_requests - planned_requests`, `deficit = 0`).
  - `EXCEEDS`: `window == window_unit` and `planned_requests > usable_requests` (`headroom = 0`, `deficit = planned_requests - usable_requests`).
- `fits_quota(receipt_id)` returns `True` if and only if the stored receipt verdict is `FITS`.

## Contract Interface

Source file: [`contracts/quotagate.py`](contracts/quotagate.py) (`# v0.4.0`)

### Write Methods

- `register_service(service_id: str, provider: str, docs_url: str) -> str`
  Registers an immutable service slug (`[a-z0-9][a-z0-9_-]{1,39}`) mapped to a provider label and a public `https://` documentation URL (blocks localhost, private/loopback literals, custom ports, credentials, and URL fragments).
- `check_quota(service_id: str, scope: str, auth_tier: str, planned_requests: int, window_unit: str, reserve_pct: int) -> int`
  Fetches the registered `docs_url`, reaches validator consensus on the published limit for `(scope, auth_tier)`, computes deterministic capacity against `planned_requests` (`1..100,000,000`) and `reserve_pct` (`0..90`), stores the receipt, and returns the integer `receipt_id`.
  - Supported `auth_tier` values: `UNAUTHENTICATED`, `AUTHENTICATED`, `FREE`, `PAID` (with common aliases `PUBLIC`/`ANONYMOUS` -> `UNAUTHENTICATED`, `AUTH`/`TOKEN` -> `AUTHENTICATED`, `PRO` -> `PAID`).
  - Supported `window_unit` values: `SECOND`, `MINUTE`, `HOUR`, `DAY` (accepts `PER_HOUR`, `HOURLY`, `HR`, etc.).

### View Methods

- `get_service(service_id: str) -> str`: Returns the JSON service record or `""` if unknown.
- `get_service_count() -> int`: Total registered services.
- `get_receipt(receipt_id: int) -> str`: Returns the full JSON receipt or `""` if out of range.
- `get_receipt_count() -> int`: Total stored receipts.
- `fits_quota(receipt_id: int) -> bool`: Boolean gate (`True` only when `verdict == "FITS"`).
- `rules() -> str`: Returns the JSON specification of verdicts, supported tiers/windows, reserve formula, and parameter bounds.

## Repository Layout

```text
contracts/quotagate.py            # GenVM v0.4.0 Intelligent Contract
tests/direct/test_quotagate.py    # 20 Direct Mode unit and consensus tests
evidence/studio_deployment.json   # Verified live GenLayer Studio (Studionet) evidence
requirements.txt                  # Pinned test, lint, and typecheck dependencies
```

## Local Verification (Simulated / Direct Mode)

All local checks below run offline using `genvm-linter` and `genlayer-test` Direct Mode mocks (separate from the live Studio deployment in the next section):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. GenVM v0.4 AST + SDK lint and Pyright typecheck
genvm-lint check contracts/quotagate.py
genvm-lint typecheck contracts/quotagate.py

# 2. Run all 20 Direct Mode tests
GENVM_VERSION=v0.6.0-rc19 pytest tests/direct -v
```

Local test coverage (`20 passed`) includes:

- `FITS` and `EXCEEDS` receipts with `reserve_pct` integer math and comma-formatted limits (`5,000`).
- `WINDOW_MISMATCH` when published and requested windows differ.
- Validator acceptance when leader and validator extract the same `(applicable, max_requests, window)` with different valid supporting sentence spans.
- Validator rejection when the validator extracts a different limit or when a leader supplies an ungrounded quote.
- Anti-hallucination fail-closed checks: fabricated quotes, substring number collisions (`30` vs `300`), mismatched window labels, and `<script>` tag text injection all resolve to `UNCLEAR`.
- Empty client-rendered HTML shells (`UNCLEAR` without calling the LLM), long-page keyword excerpt selection, HTTP `503` (`[TRANSIENT]`) and HTTP `404` (`[EXTERNAL]`) reverts without writing state, `[LLM_ERROR]` leader rotation, service immutability, URL hygiene, and input bounds.

## Live GenLayer Studio Evidence (Studionet)

`QuotaGate` was deployed and exercised live on **GenLayer Studio (`Studionet`, Chain ID `61999`)** against GitHub's live REST API rate-limit documentation (`https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api`). Full machine-readable outputs are recorded in [`evidence/studio_deployment.json`](evidence/studio_deployment.json).

- **Contract Address**: `0x827B4560ca078e36F68fF412fce098Fae35fBAf6`
- **Deployer**: `0x1C95Ba0bC5EccCe362eaEb8aD5aD5F60B9604d4f`

| Step | Call | Transaction Hash | Status / Consensus |
| :--- | :--- | :--- | :--- |
| 1. Deploy | Deploy `QuotaGate` | [`0x449b44bc...735d3ef`](https://explorer-studio.genlayer.com/tx/0x449b44bcea6f60775da6f5e5a44cd6d62146d28ba373fe57e4a7563d0735d3ef) | `FINALIZED` / `MAJORITY_AGREE` |
| 2. Register | `register_service("github-rest", "GitHub REST API", "https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api")` | [`0x658d8542...ab33c04c`](https://explorer-studio.genlayer.com/tx/0x658d8542b35b3a4d8ac80699d68807741842c008e450067c8c24be03ab33c04c) | `FINALIZED` / `MAJORITY_AGREE` |
| 3. Check #0 (`FITS`) | `check_quota("github-rest", "Primary REST API", "UNAUTHENTICATED", 40, "HOUR", 10)` | [`0x19b21db0...32da58e`](https://explorer-studio.genlayer.com/tx/0x19b21db0a846e8fb7cec21c75845817f0c1767e47ca554114f159dd9032da58e) | `FINALIZED` / `MAJORITY_AGREE` |
| 4. Check #1 (`EXCEEDS`) | `check_quota("github-rest", "Primary REST API", "AUTHENTICATED", 4800, "HOUR", 10)` | [`0x2daea6f4...bcfebd`](https://explorer-studio.genlayer.com/tx/0x2daea6f4c62168f295850799cf4488ae7f880bf8448887c85bda9a7bffbcfebd) | `FINALIZED` / `MAJORITY_AGREE` |

Summary of live on-chain receipts read back from `0x827B4560ca078e36F68fF412fce098Fae35fBAf6`:

- **Receipt `0`**: `verdict = "FITS"`, `published_limit = 60 / HOUR`, `usable_requests = 54` (after 10% reserve), `planned_requests = 40`, `headroom = 14`, `fits_quota(0) == True`.
- **Receipt `1`**: `verdict = "EXCEEDS"`, `published_limit = 5000 / HOUR`, `usable_requests = 4500` (after 10% reserve), `planned_requests = 4800`, `deficit = 300`, `fits_quota(1) == False`.

## Known Limitations

- **Static HTML retrieval only**: `QuotaGate` fetches pages with `gl.nondet.web.get`. Documentation sites that require client-side JavaScript rendering or block automated GET requests behind challenge pages will either revert as HTTP errors or resolve to `UNCLEAR`.
- **Published policy vs runtime account state**: A `FITS` receipt confirms that a planned batch fits within the provider's published tier quota at the time of inspection; it does not inspect private API keys or live `X-RateLimit-Remaining` headers.
- **No automatic time-unit conversion**: If a provider publishes an hourly quota and a caller asks for a per-minute window, `QuotaGate` records `WINDOW_MISMATCH` rather than dividing by 60, because providers frequently enforce stricter secondary burst caps.
- **Single-span quote grounding**: To prevent composite hallucinations across unrelated tables, the supporting quote (`<= 320` chars) must appear verbatim in the stripped page text and contain both the limit integer and the window keyword; policies split across distant headings fail closed to `UNCLEAR`.

## License

MIT
