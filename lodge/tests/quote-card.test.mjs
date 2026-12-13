// Unit and disposable-DOM checks for the QuoteCard kit piece.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
for (const key of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "localStorage"])
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const { QuoteCard, shortPagePath } = await vite.ssrLoadModule("/src/ui/QuoteCard.tsx");
await vite.close();

async function mount(t, element) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}

async function click(el) {
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
}

test("shortPagePath strips the site prefix and normalizes root paths", () => {
  assert.equal(shortPagePath("/wolt/alpha/site/plans/design.html"), "plans/design.html");
  assert.equal(shortPagePath("/wolt/alpha/site/"), "index.html");
  assert.equal(shortPagePath("/wolt/alpha/site/docs/"), "docs/index.html");
  assert.equal(shortPagePath("notes/today.html"), "notes/today.html");
});

test("QuoteCard shows page path, passage, open callback, and dismiss button", async (t) => {
  let dismissed = 0;
  let opened = 0;
  const host = await mount(
    t,
    React.createElement(QuoteCard, {
      page: "/wolt/alpha/site/plans/design.html",
      quote: "Modular single-job packages keep core lean.",
      onOpenPage: () => opened++,
      onDismiss: () => dismissed++,
    }),
  );
  assert.match(host.textContent, /plans\/design\.html/);
  assert.match(host.textContent, /Modular single-job packages keep core lean\./);
  assert.ok(host.querySelector("blockquote"));
  await click(host.querySelector('button[title="/wolt/alpha/site/plans/design.html"]'));
  assert.equal(opened, 1);
  await click(host.querySelector('button[aria-label="Remove quote"]'));
  assert.equal(dismissed, 1);
});

test("QuoteCard omits blockquote on empty quote and expands long passages unless compact", async (t) => {
  const emptyHost = await mount(t, React.createElement(QuoteCard, { page: "/wolt/alpha/site/", quote: "   " }));
  assert.match(emptyHost.textContent, /index\.html/);
  assert.equal(emptyHost.querySelector("blockquote"), null);

  const longQuote = Array.from({ length: 5 }, (_, i) => `Line ${i + 1}: narrow contracts over shared state.`).join(
    "\n",
  );
  const fullHost = await mount(
    t,
    React.createElement(QuoteCard, { page: "/wolt/alpha/site/spec.html", quote: longQuote }),
  );
  const toggle = [...fullHost.querySelectorAll("button")].find((b) => /Show more/.test(b.textContent));
  assert.ok(toggle);
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  await click(toggle);
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  assert.match(toggle.textContent, /Show less/);

  const compactHost = await mount(
    t,
    React.createElement(QuoteCard, { page: "/wolt/alpha/site/spec.html", quote: longQuote, compact: true }),
  );
  assert.equal(compactHost.querySelectorAll("button").length, 0);
});
