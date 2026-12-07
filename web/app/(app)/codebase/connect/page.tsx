import { redirect } from "next/navigation";

/**
 * /codebase/connect is retired.
 *
 * It was a second place that told a person how to connect an agent, and it
 * gave the address of the read-only developer endpoint while Settings, MCP
 * gave the address of the full one. Two pages with two addresses for one
 * task made people stop and ask which one is right. Settings, MCP is now the
 * one place: it shows the address, the browser sign-in and the tokens. The
 * plugin is explained in its README and in docs/MCP_DEV.md. Old links and
 * bookmarks land there.
 */
export default function ConnectRedirect() {
  redirect("/settings/mcp");
}
