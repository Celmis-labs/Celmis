import { describe, expect, it } from "vitest";

import { chooseTheme, readThemeChoice, themeChoiceOf, type ChoiceEnv } from "./theme-choice";

function fakeEnv(opts: { saved?: string | null; systemDark?: boolean; blocked?: boolean } = {}) {
  let saved = opts.saved ?? null;
  const classes = new Set<string>();
  const env: ChoiceEnv = {
    localStorage: {
      getItem: () => {
        if (opts.blocked) throw new Error("blocked");
        return saved;
      },
      setItem: (_k: string, v: string) => {
        if (opts.blocked) throw new Error("blocked");
        saved = v;
      },
      removeItem: () => {
        if (opts.blocked) throw new Error("blocked");
        saved = null;
      },
    },
    matchMedia: () => ({ matches: opts.systemDark ?? false }),
    document: {
      documentElement: {
        classList: {
          toggle: (token: string, force: boolean) => {
            if (force) classes.add(token);
            else classes.delete(token);
          },
        },
      },
    },
  };
  return { env, saved: () => saved, dark: () => classes.has("dark") };
}

describe("themeChoiceOf", () => {
  it("reads a saved light or dark as itself and everything else as the system", () => {
    expect(themeChoiceOf("light")).toBe("light");
    expect(themeChoiceOf("dark")).toBe("dark");
    expect(themeChoiceOf(null)).toBe("system");
    expect(themeChoiceOf(undefined)).toBe("system");
    expect(themeChoiceOf("sepia")).toBe("system");
  });
});

describe("chooseTheme", () => {
  it("saves a light or dark choice and applies it whatever the system says", () => {
    const f = fakeEnv({ systemDark: true });
    chooseTheme("light", f.env);
    expect(f.saved()).toBe("light");
    expect(f.dark()).toBe(false);
    chooseTheme("dark", f.env);
    expect(f.saved()).toBe("dark");
    expect(f.dark()).toBe(true);
  });

  it("goes back to the system by removing the saved value", () => {
    const f = fakeEnv({ saved: "light", systemDark: true });
    chooseTheme("system", f.env);
    expect(f.saved()).toBeNull();
    expect(f.dark()).toBe(true);
    expect(readThemeChoice(f.env)).toBe("system");
  });

  it("still applies the choice to the page when storage is blocked", () => {
    const f = fakeEnv({ blocked: true });
    chooseTheme("dark", f.env);
    expect(f.dark()).toBe(true);
    expect(readThemeChoice(f.env)).toBe("system");
  });
});
