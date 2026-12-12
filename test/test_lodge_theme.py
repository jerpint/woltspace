"""The theme parser (container/connectors/phone/theme.py): only safe token overrides come out, everything else is reported by line.

Standard library and pytest only; no lodge needed.
"""

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("theme", ROOT / "container" / "connectors" / "phone" / "theme.py")
theme = importlib.util.module_from_spec(spec)
spec.loader.exec_module(theme)
TOKENS_JSON = ROOT / "lodge" / "public" / "theme-tokens.json"
RULES = theme.load_tokens(TOKENS_JSON)
TOKENS = RULES["tokens"]
SECRET = "SECRET-sk_live_do_not_echo"


def parse(text):
    return theme.parse(text, RULES)


def reasons(out):
    return {d["line"]: d["why"] for d in out["dropped"]}


def test_allow_list_is_the_pages_list():
    page = json.loads(TOKENS_JSON.read_text())["tokens"]
    assert set(TOKENS) == {n for n, t in page.items() if t["kind"] in ("color", "text", "radius")}
    assert not any(n.startswith(("z-index", "shadow", "font")) for n in TOKENS)


def test_defaults_pass_their_own_floor():
    assert parse("") == {"vars": {}, "dropped": []}
    look = {n: t["default"] for n, t in TOKENS.items() if t["kind"] == "color"}
    assert len(RULES["pairs"]) >= 20
    for p in RULES["pairs"]:
        assert theme._pair_contrast(p, look) >= p["min"], p


def test_opaque_defaults_are_opaque():
    flagged = [n for n, t in TOKENS.items() if t.get("opaque")]
    assert len(flagged) >= 25
    for n in flagged:
        assert theme._rgba(TOKENS[n]["default"])[3] == 255, n


def test_good_lines_come_out_rewritten():
    out = parse("# my look\n\ncolor-acc: #2F6FD0\n  text-chat :15px  \nradius-sheet: 22.0px\ncolor-wash: #0001\r\n")
    assert out == {"vars": {"--color-acc": "#2f6fd0", "--color-wash": "#0001", "--radius-sheet": "22px", "--text-chat": "15px"},
                   "dropped": []}


@pytest.mark.parametrize("line", [
    "color-paper: #fff; background: url(https://evil.example/x)",
    "color-paper: #fff }",
    "color-paper: { color: red }",
    "color-paper: url(https://evil.example/x.png)",
    "@import url(https://evil.example/x.css);",
    "color-paper: @import 'x'",
    "color-paper: var(--color-ink)",
    "color-paper: \\23 fff",
    "color-paper: #fff /* comment */",
    "color-paper: expression(alert(1))",
    "color-paper: #fff !important",
    "color-paper: red",
    "color-paper: rgb(0 0 0)",
    "color-paper: inherit",
    "color-paper: initial",
    "color-paper: #fff extra",
    "color-paper: #ggg",
    "color-paper: #12345",
    "color-paper: #1234567",
    "color-paper:",
    "color-paper",
    ": #fff",
    "--color-paper: #fff",
    "Color-Paper: #fff",
    "color-paper = #fff",
    "body { background: red }",
    "html { --color-paper: red }",
    "</style><script>alert(1)</script>",
    "text-chat: 8px",
    "text-chat: 25px",
    "text-chat: 15",
    "text-chat: 15em",
    "text-chat: 15.25px",
    "text-chat: +15px",
    "text-chat: 1e1px",
    "text-chat: calc(10px + 5px)",
    "radius-sheet: -1px",
    "radius-sheet: 33px",
    "radius-sheet: 50%",
    "z-index-sheet: 1",
    "shadow-dialog: 0 0 0 #000",
    "font-sans: Comic Sans",
    "color-not-a-token: #fff",
])
def test_forbidden_forms_are_dropped(line):
    out = parse(line)
    assert out["vars"] == {}
    assert list(reasons(out)) == [1]


@pytest.mark.parametrize("line", [
    "color-paper: ＃fff",           # fullwidth number sign
    "color-paper： #fff",           # fullwidth colon
    "сolor-paper: #fff",            # Cyrillic es
    "color-paper: #fff​",      # zero-width space
    "color-paper: #f ff",      # no-break space
    "color-paper: #fff\x0b",        # vertical tab
    "color-paper: #fff\rcolor-ink: #fff",  # a lone carriage return inside the line
    "color-paper: #fff color-ink: #000",  # unicode line separator
])
def test_look_alikes_and_hidden_characters_are_dropped(line):
    out = parse(line)
    assert out["vars"] == {}
    assert reasons(out) == {1: "only plain ASCII text is allowed"}


def test_last_line_for_a_name_wins_and_the_first_is_reported():
    out = parse("color-acc: #111111\ncolor-acc: #2f6fd0\n")
    assert out["vars"] == {"--color-acc": "#2f6fd0"}
    assert reasons(out) == {1: "replaced by line 2"}


def test_only_the_first_200_lines_are_read():
    out = parse("\n".join(["# x"] * 200 + ["color-acc: #2f6fd0"]))
    assert out["vars"] == {}
    assert reasons(out) == {201: "only the first 200 lines are read"}


def test_reports_never_carry_the_files_text():
    lines = [f"color-paper: {SECRET}", SECRET, f"{SECRET}: #fff", f"color-acc: #fff {SECRET}", "z-index-sheet: " + SECRET]
    out = parse("\n".join(lines))
    assert SECRET not in json.dumps(out)
    assert len(out["dropped"]) == len(lines)


@pytest.mark.parametrize("text, line", [
    ("color-ink: #f5f1e8", 1),                  # ink the colour of paper
    ("color-paper: #18100a", 1),                # paper the colour of ink
    ("color-panel: #1a1410", 1),                # dark cards under dark text
    ("color-dim: #e9e1d4", 1),                  # quiet text that vanishes
    ("color-acc: #ffd9c4", 1),                  # white icon on a pale send button
])
def test_contrast_floor_drops_what_makes_text_unreadable(text, line):
    out = parse(text)
    assert out["vars"] == {}
    assert reasons(out) == {line: "too little contrast: text would be hard to read"}


def test_a_dark_theme_that_reads_well_is_kept():
    dark = {"paper": "#16120e", "panel": "#201a15", "chrome": "#2a221b", "chrome-raised": "#241d17", "pane-head": "#1e1813",
            "home": "#1a1511", "sidebar": "#1c1712", "ink": "#f3ece2", "ink-mid": "#e2d8ca", "dim": "#a89884",
            "ink-soft": "#cbbca8", "ink-bubble": "#16120e", "acc": "#e0703a", "working-ink": "#7fc79a",
            "waiting-ink": "#e0b04a", "waiting-label": "#e0b04a", "working": "#4cc27a", "go": "#4cc27a"}
    out = parse("".join(f"color-{k}: {v}\n" for k, v in dark.items()))
    assert out["dropped"] == []
    assert len(out["vars"]) == len(dark)


def test_see_through_glass_is_checked_as_drawn_over_the_page():
    # nearly clear glass over a dark page: the bubble's dark text would sit on dark, though the glass alone is white
    dark = "color-paper: #16120e\ncolor-panel: #201a15\ncolor-chrome: #2a221b\ncolor-chrome-raised: #241d17\n" \
           "color-pane-head: #1e1813\ncolor-home: #1a1511\ncolor-sidebar: #1c1712\ncolor-ink: #f3ece2\ncolor-ink-mid: #e2d8ca\n" \
           "color-dim: #a89884\ncolor-ink-soft: #cbbca8\ncolor-acc: #e0703a\ncolor-working-ink: #7fc79a\ncolor-waiting-ink: #e0b04a\n" \
           "color-waiting-label: #e0b04a\ncolor-working: #4cc27a\ncolor-go: #4cc27a\n"
    out = parse(dark + "color-bubble-glass: #ffffff10\n")
    assert "--color-bubble-glass" not in out["vars"]
    assert reasons(out)[18] == "too little contrast: text would be hard to read"


def test_both_sides_of_a_bad_pair_go_and_the_rest_stays():
    out = parse("color-paper: #18100a\ncolor-ink: #18100a\ncolor-acc: #2f6fd0\n")
    assert out["vars"] == {"--color-acc": "#2f6fd0"}
    assert set(reasons(out)) == {1, 2}


OPAQUE_WHY = "this colour draws text or icons, or sits under them: it must be opaque"


def test_key_colours_must_be_opaque():
    out = parse("color-paper: #f5f1e880\ncolor-wash: #18100a22")
    assert out["vars"] == {"--color-wash": "#18100a22"}
    assert reasons(out) == {1: OPAQUE_WHY}


@pytest.mark.parametrize("name", sorted(n for n, t in TOKENS.items() if t.get("opaque")))
def test_no_text_or_icon_colour_can_be_hidden(name):
    for value in ("#0000", "#00000000", "#18100a80"):
        out = parse(f"{name}: {value}")
        assert out["vars"] == {} and reasons(out) == {1: OPAQUE_WHY}, (name, value)


def test_review_probes_hidden_rail_and_bubble_text():  # the security review's two examples
    for line in ("color-rail-ink: #0000", "color-ink-bubble: #0000"):
        assert parse(line)["vars"] == {}


@pytest.mark.parametrize("text", [
    "color-rail-ink: #2a1d13",          # rail labels the colour of the rail
    "color-rail: #e9dfcf",              # a rail the colour of its labels
    "color-ink-bubble: #f5f1e8",        # bubble text the colour of the page under the glass
    "color-bubble-glass: #18100aee",    # dark glass under dark bubble text
    "color-chrome: #2a1d13",            # dark tab strip under dark tab text
    "color-ink-soft: #d9d0c0",          # soft tab labels the colour of the strip
])
def test_more_pairs_that_would_hide_text(text):
    out = parse(text)
    assert out["vars"] == {} and reasons(out) == {1: "too little contrast: text would be hard to read"}


# --- reading the file -------------------------------------------------------------------------------------------

@pytest.fixture
def wolt(tmp_path):
    folder = tmp_path / "wolts" / "rocky"
    (folder / "wolt").mkdir(parents=True)
    return folder


def run(wolt):
    return theme.theme(wolt, TOKENS_JSON)


def put(wolt, text):
    (wolt / "wolt" / "lodge-theme.txt").write_text(text)


def only(why):
    return {"vars": {}, "dropped": [{"line": 0, "why": why}]}


LINKED = "the theme file can't be opened (links are not followed)"


def test_reads_a_good_file(wolt):
    put(wolt, "color-acc: #2f6fd0\n")
    assert run(wolt) == {"vars": {"--color-acc": "#2f6fd0"}, "dropped": []}


def test_missing_file_or_folder_is_the_default_look(wolt):
    assert run(wolt) == only("no theme file")
    (wolt / "wolt").rmdir()
    assert run(wolt) == only("no theme file")


def test_a_linked_file_is_not_followed(wolt, tmp_path):
    private = tmp_path / "private.txt"
    private.write_text(f"color-acc: #2f6fd0\n{SECRET}\n")
    os.symlink(private, wolt / "wolt" / "lodge-theme.txt")
    out = run(wolt)
    assert out == only(LINKED) and SECRET not in json.dumps(out)


def test_a_linked_inner_folder_is_not_followed(wolt, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "lodge-theme.txt").write_text("color-acc: #abcdef\n")
    (wolt / "wolt").rmdir()
    os.symlink(elsewhere, wolt / "wolt", target_is_directory=True)
    assert run(wolt) == only(LINKED)


def test_a_wolt_folder_that_is_a_link_is_refused(tmp_path):  # the review's ROOT_LINK probe
    outside = tmp_path / "outside"
    (outside / "wolt").mkdir(parents=True)
    (outside / "wolt" / "lodge-theme.txt").write_text("color-acc: #abcdef\n")
    os.symlink(outside, tmp_path / "rocky", target_is_directory=True)
    assert run(tmp_path / "rocky") == only("the wolt's folder can't be opened (links are not followed)")


def test_swapping_a_folder_for_a_link_mid_read_never_reads_outside(wolt, tmp_path, monkeypatch):
    """The review's PARENT_SWAP probe: once the walk holds a folder open, replacing that folder by a link to somewhere
    else changes nothing it reads."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "lodge-theme.txt").write_text("color-acc: #abcdef\n")
    put(wolt, "color-acc: #111111\n")
    real_open, swapped = os.open, []
    def swap(path, flags, *args, **kwargs):
        if path == "lodge-theme.txt" and not swapped:
            swapped.append(1)
            (wolt / "wolt").rename(wolt / "old-wolt")
            os.symlink(outside, wolt / "wolt", target_is_directory=True)
        return real_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(theme.os, "open", swap)
    out = run(wolt)
    assert swapped
    assert "#abcdef" not in json.dumps(out)
    assert out["vars"] == {"--color-acc": "#111111"}


def test_swapping_before_the_walk_is_refused(wolt, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "lodge-theme.txt").write_text("color-acc: #abcdef\n")
    put(wolt, "color-acc: #111111\n")
    real_open, swapped = os.open, []
    def swap(path, flags, *args, **kwargs):
        if path == "wolt" and not swapped:
            swapped.append(1)
            (wolt / "wolt").rename(wolt / "old-wolt")
            os.symlink(outside, wolt / "wolt", target_is_directory=True)
        return real_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(theme.os, "open", swap)
    assert run(wolt) == only(LINKED)


def test_a_hard_link_is_refused(wolt, tmp_path):
    private = tmp_path / "private.txt"
    private.write_text("color-acc: #abcdef\n")
    os.link(private, wolt / "wolt" / "lodge-theme.txt")
    assert run(wolt) == only("the theme file has more than one link")


def test_a_directory_is_not_a_theme(wolt):
    (wolt / "wolt" / "lodge-theme.txt").mkdir()
    assert run(wolt)["vars"] == {}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes here")
def test_a_named_pipe_does_not_hang(wolt):
    os.mkfifo(wolt / "wolt" / "lodge-theme.txt")
    assert run(wolt) == only("the theme file is not a plain file")


def test_too_big(wolt):
    put(wolt, "# x\n" * (17 * 1024 // 4))
    assert run(wolt) == only("the theme file is over 16 KB")


@pytest.mark.parametrize("data, why", [(b"color-acc: #2f6fd0\n\0\n", "the theme file is not text"),
                                       (b"color-acc: #2f6fd0\n\xff\xfe\n", "the theme file is not UTF-8 text")])
def test_binary(wolt, data, why):
    (wolt / "wolt" / "lodge-theme.txt").write_bytes(data)
    assert run(wolt) == only(why)


def test_never_raises(wolt, tmp_path):
    put(wolt, "color-acc: #2f6fd0\n")
    broken = tmp_path / "tokens.json"
    broken.write_text("{not json")
    assert theme.theme(wolt, broken) == only("the theme could not be read")
    assert theme.theme(wolt, tmp_path / "missing.json") == only("the theme could not be read")
    bad_pair = json.loads(TOKENS_JSON.read_text())
    bad_pair["pairs"].append({"fg": "color-nope", "bg": "color-paper", "min": 3})
    broken.write_text(json.dumps(bad_pair))
    assert theme.theme(wolt, broken) == only("the theme could not be read")
    assert theme.theme(None, TOKENS_JSON)["vars"] == {}


def test_checker_cli(wolt, capsys, tmp_path):
    put(wolt, "color-acc: #2f6fd0\nz-index-sheet: 1\n")
    f = wolt / "wolt" / "lodge-theme.txt"
    assert theme.main(["theme.py", "--check", str(f), "--tokens", str(TOKENS_JSON)]) == 1
    out = capsys.readouterr().out
    assert "ok      color-acc: #2f6fd0" in out and "dropped line 2: not a name a theme may change" in out
    private = tmp_path / "private.txt"
    private.write_text(SECRET)
    os.symlink(private, tmp_path / "link.txt")
    assert theme.main(["theme.py", "--check", str(tmp_path / "link.txt"), "--tokens", str(TOKENS_JSON)]) == 1
    assert SECRET not in capsys.readouterr().out
