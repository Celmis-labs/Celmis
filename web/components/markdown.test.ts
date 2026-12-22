import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {} }) }));

const { Markdown, headingTag } = await import("./markdown");

const render = (text: string, baseLevel?: number) =>
  renderToStaticMarkup(createElement(Markdown, { text, baseLevel }));

describe("markdown headings", () => {
  it("keep their own level by default, as every caller had them", () => {
    const html = render("# One\n\n## Two\n\n##### Five");
    expect(html).toContain('<h1 class="text-base font-semibold">One</h1>');
    expect(html).toContain('<h2 class="text-sm font-semibold">Two</h2>');
    expect(html).toContain("<h5>Five</h5>");
  });

  it("sit under the page's headings when given a base level, with the same look", () => {
    const html = render("# One\n\n## Two\n\n#### Four", 3);
    expect(html).toContain('<h3 class="text-base font-semibold">One</h3>');
    expect(html).toContain('<h4 class="text-sm font-semibold">Two</h4>');
    expect(html).toContain('<h6 class="text-sm font-medium">Four</h6>');
    expect(html).not.toMatch(/<h[12]\b/);
  });

  it("never go past h6 or below h1", () => {
    expect(headingTag(6, 3)).toBe("h6");
    expect(headingTag(1, 0)).toBe("h1");
    expect(headingTag(2, 2)).toBe("h3");
  });
});

describe("blocks that scroll sideways", () => {
  it("take the focus and have a name, so a keyboard can scroll them", () => {
    const html = render("```\nconst a = 1;\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |");
    expect(html).toMatch(/<pre tabindex="0" role="region" aria-label="Code"/);
    expect(html).toMatch(/<div tabindex="0" role="region" aria-label="[^"]+"[^>]*><table/);
  });
});
