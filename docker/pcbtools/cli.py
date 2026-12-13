"""`pcb`: engineer-style tools for a KiCad board (view, query, lengths, path finding, pair routing, tuning, checks).

Every command takes --board (default: $PCB_BOARD, else the only .kicad_pcb in the current folder). Units are mm.
Commands that edit the board write it in place; keep a copy if you may want to go back.
"""

import argparse
import os
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
warnings.filterwarnings("ignore")

import board_model  # noqa: E402

COMMANDS = {}   # name -> (module, add_arguments function name, run function name, needs zone fills, help)


def register(name, module_name, help_text, needs_zones=False):
    COMMANDS[name] = (module_name, help_text, needs_zones)


register("view", "render", "draw a region to a PNG (layers, highlighted nets, optional zones)")
register("info", "board_facts", "layers, stack-up, net classes and clearances")
register("net", "board_facts", "a net's pads, copper, routed length and connection state")
register("query", "board_facts", "copper and keep-outs at a point or inside a box, with nets and gaps")
register("length", "board_facts", "routed length (track + via barrel) of nets and the P/N skew of a pair")
register("find-path", "pathfind", "shortest clear path for a pair on one layer between two points")
register("via-site", "via_site", "clear places for a P/N via pair (with GND vias) near a point")
register("route-pair", "route", "place a differential pair along a centre-line path, with vias and GND vias")
register("delete", "route", "remove a net's tracks and vias (optionally only inside a box)")
register("tune", "tune", "add skew-tuning bumps to the shorter leg of a pair")
register("check", "checks", "fast clearance and connectivity check of chosen nets", needs_zones=True)
register("drc", "checks", "zone refill + KiCad DRC, filtered to chosen nets (the authoritative check)")


def main():
    parser = argparse.ArgumentParser(prog="pcb", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name, (module_name, help_text, _needs_zones) in COMMANDS.items():
        if not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), module_name + ".py")):
            continue   # TEMPORARY while the tools are being written
        subparser = subparsers.add_parser(name, help=help_text, description=help_text)
        subparser.add_argument("--board", help="board file (default $PCB_BOARD or the only .kicad_pcb here)")
        getattr(load(module_name), "add_" + name.replace("-", "_") + "_arguments")(subparser)
    arguments = parser.parse_args()
    module_name, _help_text, needs_zones = COMMANDS[arguments.command]
    board = board_model.Board(board_model.find_board_path(arguments.board), should_load_zones=needs_zones
                              or getattr(arguments, "zones", False))
    getattr(load(module_name), "run_" + arguments.command.replace("-", "_"))(board, arguments)


def load(module_name):
    return __import__(module_name)


if __name__ == "__main__":
    main()
