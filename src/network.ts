import registry from "./networks.json";

const networks = registry.networks as Record<
  string,
  (typeof registry.networks)[keyof typeof registry.networks]
>;
const STORAGE_KEY = "trivia-faucet-network";
const deployed = (id: string | null): id is string =>
  Boolean(
    id &&
    Object.prototype.hasOwnProperty.call(networks, id) &&
    /^0x[0-9a-fA-F]{40}$/.test(networks[id].vault) &&
    /^0x[0-9a-fA-F]{40}$/.test(networks[id].ghost),
  );
function stored() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}
// A link's ?network= wins over the remembered choice; an undeployed or unknown
// name falls back to the default network.
const requested = new URLSearchParams(location.search).get("network");
export const networkId =
  [requested, stored()].find(deployed) || registry.default;
export const network = networks[networkId];
export const isDefaultNetwork = networkId === registry.default;
export const networkOptions = Object.entries(networks).map(([id, entry]) => ({
  id,
  label: entry.label,
  deployed: deployed(id),
}));
// Every client object is bound to one network, so switching reloads the page.
export function selectNetwork(id: string) {
  if (!deployed(id) || id === networkId) return;
  try {
    localStorage.setItem(STORAGE_KEY, id);
  } catch {
    // The URL below still carries the choice.
  }
  const url = new URL(location.href);
  url.searchParams.set("network", id);
  location.assign(url);
}
