"""The board's layer stack-up read from the .kicad_pcb text: thickness of every layer and the height of each copper layer."""

import re

STACKUP_START = "(stackup"
NUMBER = r"([-0-9.eE]+)"


def stackup_block(board_text):
    """The '(stackup ...)' s-expression, found by paren matching."""
    start = board_text.find(STACKUP_START)
    if start < 0:
        return ""
    depth = 0
    for index in range(start, len(board_text)):
        depth += {"(": 1, ")": -1}.get(board_text[index], 0)
        if depth == 0:
            return board_text[start:index + 1]
    return ""


def layer_blocks(block):
    """[(name, text)] for each top-level '(layer "name" ...)' entry inside the stack-up block."""
    entries, depth, start = [], 0, None
    for index, character in enumerate(block):
        if character == "(":
            depth += 1
            if depth == 2:
                start = index
        elif character == ")":
            if depth == 2 and start is not None and block.startswith("(layer", start):
                text = block[start:index + 1]
                entries.append((re.match(r'\(layer "([^"]+)"', text).group(1), text))
            depth -= 1
    return entries


class Stackup:
    """Layer thicknesses in board order and the z position (mm from the top surface) of each copper layer's centre."""

    def __init__(self, board_path):
        self.layers = []   # (name, kind, thickness_mm, relative permittivity or None)
        for name, text in layer_blocks(stackup_block(open(board_path).read())):
            kind = re.search(r'\(type "([^"]+)"\)', text)
            thicknesses = [float(value) for value in re.findall(r"\(thickness " + NUMBER, text)]
            permittivity = re.search(r"\(epsilon_r " + NUMBER, text)
            self.layers.append((name, kind.group(1) if kind else "", sum(thicknesses),
                                float(permittivity.group(1)) if permittivity else None))
        self.copper_z = self.copper_centres()

    def copper_centres(self):
        z_by_layer, z = {}, 0.0
        for name, _kind, thickness, _permittivity in self.layers:
            if name.endswith(".Cu"):
                z_by_layer[name] = z + thickness / 2
            z += thickness
        return z_by_layer

    def barrel_mm(self, layer_a, layer_b):
        """Vertical distance a via carries current between two copper layers (centre to centre)."""
        return abs(self.copper_z.get(layer_a, 0) - self.copper_z.get(layer_b, 0))

    def rows(self):
        return self.layers
