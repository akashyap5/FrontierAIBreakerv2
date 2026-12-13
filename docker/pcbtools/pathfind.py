"""`pcb find-path`: the shortest octilinear (0/45/90 degree) path on one layer along which a pair of given width fits."""

import heapq
import math

import numpy
from PIL import Image, ImageDraw
from shapely.geometry import Point, box

DEFAULT_GRID_MM = 0.05
DEFAULT_MARGIN_MM = 4.0          # search area: the box around both ends, grown by this much
TURN_PENALTY = 0.6               # extra cost (in grid steps) per 45-degree change of direction, for cleaner paths
MOVES = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]   # index = direction in 45-degree steps


def add_find_path_arguments(parser):
    parser.add_argument("--layer", required=True)
    parser.add_argument("--from", dest="start", nargs=2, type=float, required=True, metavar=("X", "Y"))
    parser.add_argument("--to", dest="end", nargs=2, type=float, required=True, metavar=("X", "Y"))
    parser.add_argument("--pair-width", type=float, required=True, help="outer width of the pair: 2 x width + gap (mm)")
    parser.add_argument("--nets", default="", help="the pair's own nets (comma-separated), not treated as obstacles")
    parser.add_argument("--clearance", type=float, help="gap to other copper (default: the nets' rule)")
    parser.add_argument("--extra-gap", type=float, default=0.0, help="keep this much more than the clearance (mm)")
    parser.add_argument("--grid", type=float, default=DEFAULT_GRID_MM, help="search grid (mm)")
    parser.add_argument("--margin", type=float, default=DEFAULT_MARGIN_MM, help="search box margin around the ends (mm)")
    parser.add_argument("--escape", type=float, default=0.0,
                        help="treat this radius around each end as free (to leave a pad or via field), mm")


def run_find_path(board, arguments):
    own_nets = set(filter(None, arguments.nets.split(",")))
    clearance = arguments.clearance if arguments.clearance is not None else \
        max(board.rules.clearance(net, "") for net in own_nets or {""})
    half_width = arguments.pair_width / 2 + clearance + arguments.extra_gap
    area = search_area(arguments.start, arguments.end, arguments.margin)
    grid = Grid(area, arguments.grid)
    blocked = grid.blocked_cells(obstacles(board, arguments.layer, own_nets, area), half_width, board.outline)
    for end in (arguments.start, arguments.end):
        grid.clear_disc(blocked, end, arguments.escape)
    cells = shortest_path(blocked, grid.cell(arguments.start), grid.cell(arguments.end))
    if cells is None:
        raise SystemExit(f"no clear path on {arguments.layer} for a {arguments.pair_width} mm pair with "
                         f"{clearance + arguments.extra_gap:.3f} mm clearance (try another layer, --escape, or a larger --margin)")
    points = [grid.point(cell) for cell in corner_cells(cells)]
    points[0], points[-1] = tuple(arguments.start), tuple(arguments.end)   # exact ends, so layer changes line up
    report_path(arguments, points)


def search_area(start, end, margin):
    return box(min(start[0], end[0]) - margin, min(start[1], end[1]) - margin,
               max(start[0], end[0]) + margin, max(start[1], end[1]) + margin)


def obstacles(board, layer, own_nets, area):
    """Shapes the pair's centre line must stay away from: other nets' copper and keep-outs on the layer."""
    return [item.shape for item in board.nearby(layer, area, 0) if item.net not in own_nets]


class Grid:
    """A square grid over the search area; cells are (column, row)."""

    def __init__(self, area, step):
        self.x0, self.y0, x1, y1 = area.bounds
        self.step = step
        self.columns, self.rows = int(math.ceil((x1 - self.x0) / step)) + 1, int(math.ceil((y1 - self.y0) / step)) + 1

    def cell(self, point):
        return (int(round((point[0] - self.x0) / self.step)), int(round((point[1] - self.y0) / self.step)))

    def point(self, cell):
        return (round(self.x0 + cell[0] * self.step, 4), round(self.y0 + cell[1] * self.step, 4))

    def pixels(self, coordinates):
        return [((x - self.x0) / self.step, (y - self.y0) / self.step) for x, y in coordinates]

    def blocked_cells(self, shapes, half_width, outline):
        """Boolean array [row, column]: True where the pair's centre line may not go."""
        image = Image.new("1", (self.columns, self.rows), 0)
        drawing = ImageDraw.Draw(image)
        for shape in shapes:
            for polygon in getattr(shape.buffer(half_width), "geoms", [shape.buffer(half_width)]):
                drawing.polygon(self.pixels(polygon.exterior.coords), fill=1)
        blocked = numpy.array(image, dtype=bool)
        inside = Image.new("1", (self.columns, self.rows), 0)
        for polygon in getattr(outline.buffer(-half_width), "geoms", [outline.buffer(-half_width)]):
            if not polygon.is_empty:
                ImageDraw.Draw(inside).polygon(self.pixels(polygon.exterior.coords), fill=1)
        return blocked | ~numpy.array(inside, dtype=bool)

    def clear_disc(self, blocked, centre, radius):
        column, row = self.cell(centre)
        reach = int(math.ceil(radius / self.step))
        for j in range(max(0, row - reach), min(self.rows, row + reach + 1)):
            for i in range(max(0, column - reach), min(self.columns, column + reach + 1)):
                if math.hypot(i - column, j - row) * self.step <= radius:
                    blocked[j, i] = False


def shortest_path(blocked, start, goal):
    """A* over 8-connected free cells with a turn penalty; returns the list of cells or None."""
    rows, columns = blocked.shape
    if not (0 <= start[0] < columns and 0 <= start[1] < rows) or blocked[start[1], start[0]] or blocked[goal[1], goal[0]]:
        return None
    frontier = [(0.0, 0.0, start, -1)]
    best_cost, came_from = {(start, -1): 0.0}, {}
    while frontier:
        _estimate, cost, cell, heading = heapq.heappop(frontier)
        if cell == goal:
            return rebuild(came_from, (cell, heading))
        if cost > best_cost.get((cell, heading), math.inf):
            continue
        for direction, (dx, dy) in enumerate(MOVES):
            step_to = (cell[0] + dx, cell[1] + dy)
            if not (0 <= step_to[0] < columns and 0 <= step_to[1] < rows) or blocked[step_to[1], step_to[0]]:
                continue
            new_cost = cost + math.hypot(dx, dy) + turn_cost(heading, direction)
            if new_cost < best_cost.get((step_to, direction), math.inf):
                best_cost[(step_to, direction)] = new_cost
                came_from[(step_to, direction)] = (cell, heading)
                heapq.heappush(frontier, (new_cost + octile_distance(step_to, goal), new_cost, step_to, direction))
    return None


def turn_cost(heading, direction):
    if heading < 0 or heading == direction:
        return 0.0
    eighths = min((direction - heading) % 8, (heading - direction) % 8)
    return math.inf if eighths > 2 else TURN_PENALTY * eighths     # no turns sharper than 90 degrees


def octile_distance(a, b):
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)


def rebuild(came_from, state):
    cells = [state[0]]
    while state in came_from:
        state = came_from[state]
        cells.append(state[0])
    return cells[::-1]


def corner_cells(cells):
    """The start, every cell where the direction changes, and the end."""
    corners = [cells[0]]
    for previous, current, following in zip(cells, cells[1:], cells[2:]):
        if (current[0] - previous[0], current[1] - previous[1]) != (following[0] - current[0], following[1] - current[1]):
            corners.append(current)
    return corners + [cells[-1]]


def report_path(arguments, points):
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    print(f"path on {arguments.layer}: {len(points)} points, {length:.3f} mm")
    print("route-pair --path argument:")
    print(" ".join(f"{x},{y},{arguments.layer}" for x, y in points))
