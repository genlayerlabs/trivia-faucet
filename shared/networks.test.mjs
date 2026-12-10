import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const registry = JSON.parse(
  readFileSync(new URL("../src/networks.json", import.meta.url), "utf8"),
);
const address = /^0x[0-9a-fA-F]{40}$/;
const bound = [
  "consensusMain",
  "consensusData",
  "feeManager",
  "messages",
  "transactionManager",
  "admin",
];

test("the default network is deployed and enabled", () => {
  const entry = registry.networks[registry.default];
  assert.ok(entry);
  assert.match(entry.vault, address);
  assert.match(entry.ghost, address);
  assert.equal(entry.enabled, true);
});

test("every network has the same shape and its own consensus instance", () => {
  const entries = Object.values(registry.networks);
  const keys = Object.keys(entries[0]).sort();
  for (const entry of entries) {
    assert.deepEqual(Object.keys(entry).sort(), keys);
    assert.ok(entry.label);
    for (const name of bound) assert.match(entry[name], address);
    // A network without a vault and contract must not accept submissions.
    if (!address.test(entry.vault) || !address.test(entry.ghost))
      assert.equal(entry.enabled, false);
  }
  for (const name of ["consensusMain", "vault"]) {
    const values = entries.map((entry) => entry[name]).filter(Boolean);
    assert.equal(new Set(values).size, values.length);
  }
});
