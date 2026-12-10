# Trivia Faucet — CON-1042

The static GitHub Pages site signs directly with the operator-selected faucet
wallet and calls the Solidity vault. No hosted admin API is required. The vault
atomically enforces admission and submits the funded consensus call. The
intelligent contract emits one external `fundWallet(requestId, user, reward)`
message on finalization. The page displays vault settlement as payment evidence.

## Limits

- Five admitted attempts per wallet in a rolling 24 hours, regardless of outcome.
- Five pending requests per wallet; finalization releases pending capacity only.
- Fifty admissions in a rolling ten minutes and fifty outstanding globally.
- Reaching fifty outstanding starts a thirty-minute cooldown. Settlements continue;
  draining the queue does not end the cooldown. A subsequent refill starts a new one.
- Rejected EVM submissions consume no quota. Accepted requests that later fail still
  count toward the daily/rate limits.

## Deployment and browser signer

`src/networks.json` lists every network the page can target, with its public
addresses and fee policy. The network picker in the header shows them all; a
network without a vault and intelligent contract is listed as not deployed and
cannot be selected. The choice is kept in the browser and in the `?network=`
query parameter, so `…/trivia-faucet/?network=clarke` links straight to a network.
Saved request IDs are kept per network.

| Network          | ConsensusMain                                | Vault                                        |
| ---------------- | -------------------------------------------- | -------------------------------------------- |
| Bradbury Phase 3 | `0x0f4F0e05475723790E4a2ed0598370783C300926` | `0x29c47eF94a3B5951aDcb8832786E1Cf18C331a9D` |
| Clarke           | `0xa44222E0beDaB12329557499ae6E555b1c9D02ee` | `0x8b364D85A73985D5F6eFCC417929604fd189f7BE` |

All of them are on chain 4221 behind `https://rpc.testnet-chain.genlayer.com`, so
the chain ID alone does not select the target; the client checks the vault's own
consensus bindings before submitting. To add a deployed network, fill its `vault`
and `ghost`, set `enabled` to `true` and, when it has one, its `explorerUrl`.
The Bradbury Phase 3 rollout is recorded in
[consensus PR #2131](https://github.com/genlayerlabs/genlayer-consensus/pull/2131).

On Bradbury Phase 3 the vault is
`0x29c47eF94a3B5951aDcb8832786E1Cf18C331a9D`; the finalized intelligent contract is
`0x8EaBd26E999fD1c1B48c53DC28C9c3101247716A`. The vault holds 5,000 GEN and has
authorized this contract. The shared client's preflight, admission read and
submission simulation pass against these addresses; a live answer → finalization
→ payout smoke test has not been run on Phase 3 yet. GitHub Pages publishes from
`main` only.

The Phase 2 vault `0x41604b0d7fA8B4b0F771E94b1cf79384C87cc12f` is retired and empty.
Phase 3 validators reject the runtime the Phase 2 contract used
(`py-genlayer:babwp9…`); the deployed source uses `py-genlayer:kzybg95…` under a
`# v0.4.0` header. `scripts/deploy-bradbury.mjs` is still pinned to the Phase 2
SDK target and source hash and was not used for this deployment. See
[fee measurements](docs/fee-calibration.md) for the Phase 2 calibration.

The browser signer is `0x485E1588cf917a5db01018FA32D0BF0C8C5c1fFf` on every network.
Set the GitHub repository secret `TRIVIA_FAUCET_PRIVATE_KEY`; the Pages workflow
passes it to Vite as `VITE_TRIVIA_FAUCET_PRIVATE_KEY`. This deliberately makes the
signing key available in the downloaded JavaScript, as requested by the operator.
It is a dedicated low-balance submission wallet, not the vault owner. The owner
is `0x913C8cA13923BFF9F6459e1f2630c39A1E15A2EE`; its key is never included in the
site. On-chain quotas apply even when the page is bypassed. Browser signing does
not authenticate who controls the recipient address.

Run `npm ci`, `npm test`, and `npm run build`. For local signing, provide
`VITE_TRIVIA_FAUCET_PRIVATE_KEY` through the environment or an ignored `.env.local`.
The key must match the configured admin address. Publishing uses the existing
GitHub Pages workflow; no API URL or separate server is needed.

The server tools remain optional for operators: copy `server/config.example.json`
to ignored `server/config.json`, fill the verified vault/ghost/fee policy, and set
`FAUCET_ADMIN_PRIVATE_KEY` in ignored `.env.server`. They use the same submission
client as the page.

## Heartbeat

`intelligent_contracts/heartbeat.py` is a deterministic liveness probe with no LLM or
web call: one counter and `beat(value)`, which accepts only `counter + 1`.
`scripts/heartbeat.py` deploys a fresh copy every hour and sends
`beat(counter + 1)` to the newest one every five minutes, reading each outcome from
the chain (stored status and `VoteRevealed` votes).

```sh
python3 scripts/heartbeat.py            # Clarke, CLI profile clarke-trivia, account vault-deployer
python3 scripts/heartbeat.py --once     # one step, then exit
python3 tests/direct/run.py             # contract tests on the deployed runtime
```

It needs a `genlayer` CLI network profile for the target instance and an account
unlocked in the OS keychain; `--help` lists the options. The script installs its own
CLI 0.40.3 under `~/.trivia-heartbeat` and runs it against a private copy of the CLI
config, so the shell's active network and account are not changed. Each transaction
holds a 0.05 GEN fee deposit until it finalizes; the measured net cost is about
0.00003 GEN per transaction. State and the last error are in
`~/.trivia-heartbeat/state.json`.

## Requests and recovery

The page saves a random uint256 request ID before its first broadcast. Duplicate
requests return the existing on-chain transaction. Each browser serializes its writes and retries explicit nonce conflicts between
visitors with the same request ID. If a broadcast outcome is uncertain, that browser stops new writes until the transaction is reconciled. Do not
create a replacement request ID while the original outcome is uncertain. The browser preserves IDs across reloads and never reports accepted work as paid.

Canceled/failed requests can be reconciled with:

```sh
npm run reconcile -- 0x<64-hex-character-request-id>
# Cancel through the vault when consensus permits the current phase:
npm run cancel -- 0x<64-hex-character-request-id>
```

This is an explicit on-chain admin operation. The vault rejects cleanup of live
work and delayed callbacks. Failed external dispatch can recover its reward from
the finalized recorded message; terminal work with no payout releases its slot.
If a recipient rejects native GEN, settlement credits that recipient and releases
the slot. The recipient calls `vault.claimCredit(destination)` to withdraw it, or anyone
can call `vault.retryCredit(recipient)` with more gas to pay the original recipient.
Unused consensus fee refunds belong to the submitting vault; the owner can recycle
unreserved funds to the admin signer with `withdraw`. Reserve at least 2,500 GEN
for a full 50-request queue, plus separate admin gas and consensus fees.

## Validation

```sh
npm test
npm run build
# Start a disposable Hardhat node from the paired consensus checkout on port 18545.
# Compile the paired contracts, then run the shared browser client against the deployed vault:
CONSENSUS_ARTIFACTS=/absolute/path/to/consensus/artifacts npm run test:integration
```

The integration test uses the real vault and browser submission client, with consensus progression
mocked. It verifies concurrent duplicate submissions, current calldata/fee
forwarding, finalization-only payout, replay protection, and quota enforcement.
A live Bradbury smoke test is still required after the new faucet deployment:
answer → accepted (no GEN yet) → finalized → settled → GEN received.

## Studio validation

The SDK is pinned to `genlayer-js@2.0.0-rc.2`. Run the exact Python source from the
paired consensus checkout:

```sh
npm run test:studio -- /absolute/path/to/consensus/intelligent_contracts/trivia_faucet.py
```

This deploys a disposable Studio devnet contract with an ephemeral sender standing
in for the vault, waits for finalization, executes a real LLM call, verifies one
finalization-only external message and checks authorization/input rejections.
`STUDIO_EVIDENCE_PATH` optionally saves a sanitized report and source hash.
Studio does not execute arbitrary Solidity callbacks and does not expose complete
external-call calldata in this receipt. The vault tests and post-deployment
Bradbury smoke test cover those boundaries.

Wallets, questions and answers are public blockchain data. Do not enter secrets or
confidential information in the page. Admission uses Orbit block timestamps; the
page's rate display is informational and the vault enforces the limits.

## Deployment and message fee evidence

See [fee calibration](docs/fee-calibration.md) for the genlayer.js deployment command,
measured callback gas, exact message allocation and the SDK retry outcome. The
second live deployment also finalized with a VM execution error; the page remains
disabled pending diagnosis and a successful live payout.
