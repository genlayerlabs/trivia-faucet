#!/usr/bin/env python3
"""Keep a consensus instance busy with a deterministic heartbeat contract.

Every --deploy-interval seconds a fresh intelligent_contracts/heartbeat.py is deployed;
every --beat-interval seconds beat(counter + 1) is sent to the newest one. Outcomes are
read from the chain, not from the CLI's output.

Needs Python 3.9+ (standard library only), npm, and in your `genlayer` CLI config:
  - a network profile for the target instance (--profile), and
  - an account that is unlocked in the OS keychain (--account) and holds GEN.
The script installs its own pinned CLI and runs it against a private copy of that
config, so your installed CLI and the network and account selected in your shell are
never changed. CLI 0.40.0-clarke.2 and older send the method name under a calldata key
the v0.4.0 runtime ignores, so their writes all finish with an error.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import ssl
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "intelligent_contracts" / "heartbeat.py"
NEW_TRANSACTION = "0xdab9102861c7483a187584d6371d88316f005af507982ccf95c110879f3ed5a5"
VOTE_REVEALED = "0x14d4bda97d7d28622aa0ad6e4d069bb9215b9e2346ecbdf2313b04121da0b68a"
STORED_STATUS = "0x2b2c28f2"  # getStoredTransactionStatus(bytes32)
ACCEPTED, UNDETERMINED, FINALIZED, CANCELED = 5, 6, 7, 8
DECIDED = {ACCEPTED, UNDETERMINED, FINALIZED, CANCELED, 11, 12}
FINISHED_WITH_RETURN = 1
CLI_VERSION = "0.40.3"
# The deposit is held until the transaction finalizes; the unused part is refunded.
FEES = {
    "distribution": {
        "leaderTimeunitsAllocation": "130",
        "validatorTimeunitsAllocation": "230",
        "appealRounds": "0",
        "executionBudgetPerRound": "50000000000000000",
        "executionConsumed": "0",
        "totalMessageFees": "0",
        "rotations": ["0"],
        "maxPriceGenPerTimeUnit": "2",
        "storageFeeMaxGasPrice": "300000000",
        "receiptFeeMaxGasPrice": "12000000",
    }
}
stopping = False


def tls_context():
    # python.org builds of Python ship without a CA bundle; fall back to the system one.
    context = ssl.create_default_context()
    if not context.get_ca_certs():
        for bundle in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
            if os.path.exists(bundle):
                context.load_verify_locations(bundle)
                break
    return context


def log(message):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}", flush=True)


class Chain:
    def __init__(self, url):
        self.url = url
        self.tls = tls_context()

    def rpc(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        error = RuntimeError(f"{method}: no attempt made")
        for attempt in range(6):
            try:
                request = urllib.request.Request(
                    self.url, body, {"content-type": "application/json", "user-agent": "heartbeat"}
                )
                with urllib.request.urlopen(request, timeout=30, context=self.tls) as response:
                    answer = json.load(response)
                if "error" not in answer:
                    return answer["result"]
                error = RuntimeError(f"{method}: {answer['error']}")
            except (OSError, ValueError) as failure:
                error = failure
            time.sleep(2**attempt)
        raise error

    def block(self):
        return int(self.rpc("eth_blockNumber", []), 16)

    def balance(self, address):
        return int(self.rpc("eth_getBalance", [address, "latest"]), 16)

    def status(self, data, tx_id):
        call = {"to": data, "data": STORED_STATUS + tx_id[2:]}
        return int(self.rpc("eth_call", [call, "latest"]), 16)

    def logs(self, address, topics, start):
        query = {"address": address, "topics": topics, "fromBlock": hex(start), "toBlock": "latest"}
        return self.rpc("eth_getLogs", [query])

    def sender(self, evm_hash):
        return self.rpc("eth_getTransactionByHash", [evm_hash])["from"].lower()


class Heartbeat:
    def __init__(self, args):
        self.args = args
        self.dir = Path(args.state_dir).expanduser()
        self.home = self.dir / "cli-home"
        self.state_file = self.dir / "state.json"
        network = json.loads((ROOT / "src" / "networks.json").read_text())["networks"][args.network]
        self.main, self.data = network["consensusMain"], network["consensusData"]
        self.chain = Chain(args.rpc or network["rpcUrl"])
        self.state = {"contract": None, "deployed_at": 0, "counter": 0, "last_beat_at": 0}
        if self.state_file.exists():
            self.state.update(json.loads(self.state_file.read_text()))
        self.binary = self.install_cli()
        self.account = self.prepare_cli()

    def install_cli(self):
        prefix = self.dir / "cli"
        binary = prefix / "node_modules" / ".bin" / "genlayer"
        marker = prefix / "version"
        if not binary.exists() or not marker.exists() or marker.read_text() != self.args.cli_version:
            prefix.mkdir(parents=True, exist_ok=True)
            log(f"installing genlayer CLI {self.args.cli_version}")
            subprocess.run(
                ["npm", "install", "--prefix", str(prefix), "--silent", f"genlayer@{self.args.cli_version}"],
                check=True,
            )
            marker.write_text(self.args.cli_version)
        return str(binary)

    def prepare_cli(self):
        """Copy the user's CLI config and one keystore into a private home directory."""
        source = Path.home() / ".genlayer"
        keystore = source / "keystores" / f"{self.args.account}.json"
        if not keystore.exists():
            raise SystemExit(f"No genlayer CLI account named {self.args.account}")
        target = self.home / ".genlayer"
        (target / "keystores").mkdir(parents=True, exist_ok=True)
        shutil.copy(source / "genlayer-config.json", target / "genlayer-config.json")
        shutil.copy(keystore, target / "keystores" / keystore.name)
        # The CLI unlocks the keystore through the login keychain, found under ~/Library.
        library = self.home / "Library"
        if not library.exists() and (Path.home() / "Library").exists():
            library.symlink_to(Path.home() / "Library")
        self.cli("network", "set", self.args.profile)
        self.cli("account", "use", self.args.account)
        return "0x" + json.loads(keystore.read_text())["address"].lower().removeprefix("0x")

    def cli(self, *arguments, check=True):
        result = subprocess.run(
            [self.binary, *arguments],
            env={**os.environ, "HOME": str(self.home)},
            capture_output=True,
            text=True,
            timeout=600,
        )
        if check and result.returncode:
            raise RuntimeError(f"genlayer {arguments[0]} failed: {result.stdout[-400:]}{result.stderr[-400:]}")
        return result

    def save(self, **changes):
        self.state.update(changes)
        self.dir.mkdir(parents=True, exist_ok=True)
        temporary = self.state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.state, indent=2))
        temporary.replace(self.state_file)

    def submitted(self, start, recipient=None):
        """Find the consensus transaction this account created since block `start`."""
        topics = [NEW_TRANSACTION, None, "0x" + recipient[2:].lower().rjust(64, "0")] if recipient else [NEW_TRANSACTION]
        deadline = time.time() + 90
        while time.time() < deadline:
            for entry in reversed(self.chain.logs(self.main, topics, start)):
                if self.chain.sender(entry["transactionHash"]) == self.account:
                    return entry["topics"][1], "0x" + entry["topics"][2][-40:], int(entry["blockNumber"], 16)
            time.sleep(5)
        return None

    def outcome(self, tx_id, block):
        """Wait until the transaction is decided; True when the execution returned."""
        deadline = time.time() + self.args.decide_timeout
        status = -1
        while time.time() < deadline and not stopping:
            status = self.chain.status(self.data, tx_id)
            if status in DECIDED:
                break
            time.sleep(10)
        votes = [int(entry["data"][2:66], 16) for entry in self.chain.logs(self.main, [VOTE_REVEALED, tx_id], block)]
        returned = sum(vote == FINISHED_WITH_RETURN for vote in votes)
        ok = status in (ACCEPTED, FINALIZED) and votes and returned * 2 > len(votes)
        return bool(ok), f"status {status}, {returned}/{len(votes)} FinishedWithReturn"

    def send(self, kind, *arguments, recipient=None):
        balance = self.chain.balance(self.account)
        if balance < self.args.min_balance * 10**18:
            raise RuntimeError(f"Balance {balance / 1e18:.4f} GEN is below {self.args.min_balance} GEN")
        start = self.chain.block()
        # The CLI can fail on its own follow-up read after a successful send, so its
        # exit code is ignored and the chain decides whether a transaction exists.
        result = self.cli(kind, *arguments, "--fees", json.dumps(FEES), check=False)
        found = self.submitted(start, recipient)
        if not found:
            raise RuntimeError(f"{kind} was not submitted: {(result.stdout + result.stderr)[-300:].strip()}")
        tx_id, target, block = found
        ok, detail = self.outcome(tx_id, block)
        spent = (balance - self.chain.balance(self.account)) / 1e18
        return ok, tx_id, target, f"{detail}, balance change {-spent:+.6f} GEN"

    def deploy(self):
        ok, tx_id, contract, detail = self.send("deploy", "--contract", str(CONTRACT))
        log(f"deploy {tx_id} -> {contract}: {'ok' if ok else 'FAILED'} ({detail})")
        if ok:
            self.save(contract=contract, deployed_at=time.time(), counter=0, deploy_tx=tx_id)
        return ok

    def beat(self):
        value = self.state["counter"] + 1
        contract = self.state["contract"]
        ok, tx_id, _, detail = self.send("write", contract, "beat", "--args", str(value), recipient=contract)
        log(f"beat({value}) on {contract} {tx_id}: {'ok' if ok else 'FAILED'} ({detail})")
        if ok:
            self.save(counter=value, last_beat_at=time.time(), last_beat_tx=tx_id)
        return ok

    def step(self):
        now = time.time()
        if not self.state["contract"] or now - self.state["deployed_at"] >= self.args.deploy_interval:
            if not self.deploy():
                return
        elif now - self.state["last_beat_at"] < self.args.beat_interval:
            return
        self.beat()

    def run(self):
        log(f"heartbeat on {self.args.network} as {self.account}, state in {self.dir}")
        while not stopping:
            try:
                self.step()
                self.save(last_error=None)
            except Exception as error:  # Keep the loop alive; the next tick retries.
                log(f"ERROR {error}")
                self.save(last_error=str(error), last_error_at=time.time())
            if self.args.once:
                break
            for _ in range(15):
                if stopping:
                    break
                time.sleep(1)
        log("stopped")


def stop(*_):
    global stopping
    stopping = True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network", default="clarke", help="entry of src/networks.json")
    parser.add_argument("--profile", default="clarke-trivia", help="genlayer CLI network profile")
    parser.add_argument("--account", default="vault-deployer", help="genlayer CLI account, unlocked")
    parser.add_argument("--cli-version", default=CLI_VERSION, help="genlayer CLI release to install")
    parser.add_argument("--rpc", help="chain RPC URL; defaults to the network's rpcUrl")
    parser.add_argument("--state-dir", default="~/.trivia-heartbeat")
    parser.add_argument("--deploy-interval", type=int, default=3600)
    parser.add_argument("--beat-interval", type=int, default=300)
    parser.add_argument("--decide-timeout", type=int, default=900)
    parser.add_argument("--min-balance", type=float, default=0.2, help="GEN needed to cover a fee deposit")
    parser.add_argument("--once", action="store_true", help="run a single step and exit")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    Heartbeat(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
