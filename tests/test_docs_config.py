"""Guard: docs/configuration.md must cover action.yml, exactly.

The configuration reference claims to document every action input and
output with the defaults the action ships. This test parses action.yml
(a small hand parser; the file's shape is stable and the package has
no YAML dependency) and fails if an input or output is missing from
the reference, or if a default value stated in action.yml appears
nowhere in it. Docs that drift from the code are worse than no docs.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTION_YML = ROOT / "action.yml"
CONFIG_DOC = ROOT / "docs" / "configuration.md"


def _section(lines, start, end):
    out, inside = [], False
    for line in lines:
        if line.startswith(start):
            inside = True
            continue
        if inside and line.startswith(end):
            break
        if inside:
            out.append(line)
    return out


def _blocks(lines):
    """Map '  name:' entries in a section to their indented body lines."""
    blocks = {}
    current = None
    for line in lines:
        match = re.match(r"^  ([a-z0-9-]+):\s*$", line)
        if match:
            current = match.group(1)
            blocks[current] = []
        elif current is not None:
            blocks[current].append(line)
    return blocks


def _action_inputs():
    lines = ACTION_YML.read_text(encoding="utf-8").splitlines()
    return _blocks(_section(lines, "inputs:", "outputs:"))


def _action_outputs():
    lines = ACTION_YML.read_text(encoding="utf-8").splitlines()
    return _blocks(_section(lines, "outputs:", "runs:"))


def _default_of(body_lines):
    for line in body_lines:
        match = re.match(r"^\s+default:\s*(.+?)\s*$", line)
        if match:
            return match.group(1).strip("\"'")
    return None


def test_every_action_input_is_documented():
    doc = CONFIG_DOC.read_text(encoding="utf-8")
    for name in _action_inputs():
        assert name in doc, f"action input {name!r} missing from docs/configuration.md"


def test_every_action_output_is_documented():
    doc = CONFIG_DOC.read_text(encoding="utf-8")
    for name in _action_outputs():
        assert name in doc, f"action output {name!r} missing from docs/configuration.md"


def test_documented_defaults_match_action_yml():
    doc = CONFIG_DOC.read_text(encoding="utf-8")
    for name, body in _action_inputs().items():
        default = _default_of(body)
        if default:
            assert default in doc, (
                f"default {default!r} of input {name!r} not found in "
                "docs/configuration.md"
            )
