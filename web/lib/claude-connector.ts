/** The name claude.ai shows for the connector it adds. */
const CONNECTOR_NAME = "Celmis";

/**
 * The claude.ai "Add custom connector" dialog, filled in with this server's
 * address. The link only fills in the form: claude.ai shows that the values came
 * from a link, and the person confirms before anything is added. `admin` opens
 * the organization's settings instead, where an Owner of a Team or Enterprise
 * plan adds the connector for everybody. Null for an address that is not an
 * absolute https URL (a page rendered on the server, a local http setup), where
 * the link would only fail.
 */
export function claudeConnectorLink(url: string, admin = false): string | null {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:") return null;
  const base = admin
    ? "https://claude.ai/admin-settings/connectors"
    : "https://claude.ai/customize/connectors";
  const query = new URLSearchParams({
    modal: "add-custom-connector",
    connectorName: CONNECTOR_NAME,
    connectorUrl: parsed.toString(),
  });
  return `${base}?${query.toString()}`;
}
