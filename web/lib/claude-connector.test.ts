import { describe, expect, it } from "vitest";

import { claudeConnectorLink } from "./claude-connector";

describe("claudeConnectorLink", () => {
  it("opens the add-custom-connector dialog with the name and the encoded address", () => {
    const link = claudeConnectorLink("https://celmis.example.com/backend/mcp/")!;
    const u = new URL(link);
    expect(u.origin + u.pathname).toBe("https://claude.ai/customize/connectors");
    expect(u.searchParams.get("modal")).toBe("add-custom-connector");
    expect(u.searchParams.get("connectorName")).toBe("Celmis");
    expect(u.searchParams.get("connectorUrl")).toBe("https://celmis.example.com/backend/mcp/");
    expect(link).toContain("connectorUrl=https%3A%2F%2Fcelmis.example.com%2Fbackend%2Fmcp%2F");
  });

  it("uses the organization settings for an owner", () => {
    const u = new URL(claudeConnectorLink("https://celmis.example.com/backend/mcp/", true)!);
    expect(u.origin + u.pathname).toBe("https://claude.ai/admin-settings/connectors");
    expect(u.searchParams.get("modal")).toBe("add-custom-connector");
  });

  it("gives no link for an address claude.ai cannot reach", () => {
    expect(claudeConnectorLink("/mcp/dev/")).toBeNull();
    expect(claudeConnectorLink("http://localhost:8000/mcp/")).toBeNull();
    expect(claudeConnectorLink("javascript:alert(1)")).toBeNull();
    expect(claudeConnectorLink("")).toBeNull();
  });

  it("keeps a query string of the address inside the parameter", () => {
    const u = new URL(claudeConnectorLink("https://celmis.example.com/mcp/?a=1&b=2")!);
    expect(u.searchParams.get("connectorUrl")).toBe("https://celmis.example.com/mcp/?a=1&b=2");
    expect(u.searchParams.get("b")).toBeNull();
  });
});
