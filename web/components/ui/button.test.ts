import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { Button, type ButtonProps } from "./button";

const html = (props: ButtonProps) => renderToStaticMarkup(React.createElement(Button, props, "Save"));

/** The <button> element Button renders, to call its click handler directly. */
type Rendered = React.ReactElement<React.ButtonHTMLAttributes<HTMLButtonElement>>;
const render = (props: ButtonProps): Rendered =>
  (Button as unknown as { render: (p: ButtonProps, r: null) => Rendered }).render(props, null);

const click = () => {
  const e = { preventDefault: vi.fn(), stopPropagation: vi.fn() };
  return e as unknown as React.MouseEvent<HTMLButtonElement> & typeof e;
};

describe("Button loading", () => {
  it("stays focusable: aria-disabled and aria-busy, not the native attribute", () => {
    const out = html({ loading: true });
    expect(out).toContain('aria-disabled="true"');
    expect(out).toContain('aria-busy="true"');
    expect(out).not.toMatch(/\sdisabled=""/);
  });

  it("ignores a press and cancels a form submit while loading", () => {
    const onClick = vi.fn();
    const e = click();
    render({ loading: true, onClick }).props.onClick?.(e);
    expect(onClick).not.toHaveBeenCalled();
    expect(e.preventDefault).toHaveBeenCalled();
  });

  it("passes the press on when not loading", () => {
    const onClick = vi.fn();
    const e = click();
    render({ onClick }).props.onClick?.(e);
    expect(onClick).toHaveBeenCalledWith(e);
    expect(e.preventDefault).not.toHaveBeenCalled();
  });

  it("keeps native disabled for a button that is really disabled", () => {
    const out = html({ disabled: true });
    expect(out).toMatch(/\sdisabled=""/);
    expect(out).not.toContain("aria-disabled");
  });
});
