// Buttons a wolt offers: the last line `buttons: a | b` becomes choices, and is taken off the words.
//   node --test web/tests/asks.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { splitAsk, askState } from "../src/asks.js";

test("the last line offers the choices and leaves the words", () => {
  assert.deepEqual(splitAsk("The fix is ready.\n\nbuttons: merge deploy | show me first | wait\n"), {
    text: "The fix is ready.",
    options: ["merge deploy", "show me first", "wait"],
    notes: ["", "", ""],
  });
  assert.deepEqual(splitAsk("Buttons:  yes |no"), { text: "", options: ["yes", "no"], notes: ["", ""] });
});

test("only the last line counts, and ordinary words stay ordinary", () => {
  for (const t of ["buttons: a | b\nand then more words", "no buttons here", "he said buttons: are nice", ""])
    assert.deepEqual(splitAsk(t), { text: t, options: [], notes: [] });
  assert.deepEqual(splitAsk(undefined), { text: "", options: [], notes: [] });
});

test("a line that is not short plain choices stays text", () => {
  for (const line of [
    "buttons: a | b | c | d | e",
    "buttons: a | | b",
    "buttons: " + "x".repeat(41),
    "buttons: [link](x) | b",
    "buttons: `rm` | b",
    "buttons: same | Same",
    "buttons: <b>x</b>",
  ])
    assert.deepEqual(splitAsk("words\n" + line), { text: "words\n" + line, options: [], notes: [] });
});

test("what became of the ask is the first thing you said after it", () => {
  const o = ["merge deploy", "wait"];
  assert.deepEqual(askState(o, []), { open: true, picked: "" });
  assert.deepEqual(askState(o, ["Merge deploy "]), { open: false, picked: "merge deploy" });
  assert.deepEqual(askState(o, ["something else", "wait"]), { open: false, picked: "" });
});

test("a permission stays open until one of its buttons is said, whatever else you say", () => {
  const code = "\u200b\u200c\u200d\u2060".repeat(8);
  const o = [`Allow${code}`, `Deny${code}`];
  assert.deepEqual(askState(o, ["wait, why?", "Allow"]), { open: true, picked: "" });
  assert.deepEqual(askState(o, ["wait, why?", o[1]]), { open: false, picked: o[1] });
});

test("a list at the end offers choices with a note under each", () => {
  assert.deepEqual(
    splitAsk(
      "Ready.\n\nbuttons:\n- deploy on my lodge: restarts the app: a few seconds\n- wait\n* merge both:  goes to main\n",
    ),
    {
      text: "Ready.",
      options: ["deploy on my lodge", "wait", "merge both"],
      notes: ["restarts the app: a few seconds", "", "goes to main"],
    },
  );
  assert.deepEqual(splitAsk("buttons:\n- yes: do it"), { text: "", options: ["yes"], notes: ["do it"] });
});

test("a list that is not short plain choices, or not at the end, stays text", () => {
  for (const t of [
    "buttons:\n- a\n- b\nmore words",
    "buttons:\n- a: " + "x".repeat(121),
    "buttons:\n- a\n- A",
    "buttons:\n- 1\n- 2\n- 3\n- 4\n- 5",
    "buttons:\n\n- a",
    "buttons:",
  ])
    assert.deepEqual(splitAsk("words\n" + t), { text: "words\n" + t, options: [], notes: [] });
});

test("a note can hold any text: it is shown as it is, never sent", () => {
  assert.deepEqual(splitAsk("Ready.\nbuttons:\n- open the PR: push as woltspace[bot] + `draft` <PR>\n- wait"), {
    text: "Ready.",
    options: ["open the PR", "wait"],
    notes: ["push as woltspace[bot] + `draft` <PR>", ""],
  });
  assert.deepEqual(splitAsk("buttons:\n- [bot]: a choice still has to be plain"), {
    text: "buttons:\n- [bot]: a choice still has to be plain",
    options: [],
    notes: [],
  });
});
