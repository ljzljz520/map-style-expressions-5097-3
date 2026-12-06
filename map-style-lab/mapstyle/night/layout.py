"""纸图样张分幅与相邻图幅接缝的错位几何。

默认分幅把数据范围切成 ``cols × rows`` 个矩形图幅，内部接缝为直线。
复核迁入结果时可以给每一段接缝单独加错位量：

* 纵向接缝 ``V<c>R<r>`` 是第 ``c`` 条竖缝在第 ``r`` 行图幅带内的段，
  其 x 相对基准缝偏移 ``dx``；
* 横向接缝 ``H<r>C<c>`` 是第 ``r`` 条横缝在第 ``c`` 列图幅带内的段，
  其 y 相对基准缝偏移 ``dy``。

相邻段错位不同，接缝在十字交点处形成“错口”，即制图编辑所说的
“错开相邻图幅的接缝”。图幅归属（用于核对连线跨幅）仍按基准网格判定，
错位只作用于接缝绘制与复核视角。
"""

from __future__ import annotations

from typing import Any

Point = tuple[float, float]


def _bounds(survey: dict[str, Any]) -> tuple[float, float, float, float]:
    b = survey["bounds"]
    return float(b["minx"]), float(b["miny"]), float(b["maxx"]), float(b["maxy"])


def base_grid(survey: dict[str, Any], cols: int, rows: int) -> dict[str, Any]:
    minx, miny, maxx, maxy = _bounds(survey)
    xs = [minx + (maxx - minx) * c / cols for c in range(cols + 1)]
    ys = [miny + (maxy - miny) * r / rows for r in range(rows + 1)]
    return {"xs": xs, "ys": ys}


def _offset(offsets: dict[str, Any], key: str) -> float:
    try:
        return float(offsets.get(key, 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def stagger_offsets(cols: int, rows: int, amplitude: float) -> dict[str, float]:
    """Checkerboard seam-segment offsets so neighbouring seams jog apart."""
    offsets: dict[str, float] = {}
    amp = float(amplitude or 0.0)
    for c in range(max(1, cols) - 1):
        for r in range(max(1, rows)):
            offsets[f"V{c}R{r}"] = amp if (r + c) % 2 == 0 else -amp
    for r in range(max(1, rows) - 1):
        for c in range(max(1, cols)):
            offsets[f"H{r}C{c}"] = amp if (r + c) % 2 == 0 else -amp
    return offsets


def build_sheet_layout(
    survey: dict[str, Any],
    cols: int,
    rows: int,
    seam_offsets: dict[str, Any] | None = None,
    stagger_amplitude: float = 0.0,
) -> dict[str, Any]:
    """Return drawable sheets, seam segments and labels for the paper view."""
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    offsets = dict(seam_offsets or {})
    amp = float(stagger_amplitude or 0.0)

    # “自动错开”：未显式给出的相邻段按棋盘式交替错位，形成错口。
    if amp:
        for key, value in stagger_offsets(cols, rows, amp).items():
            offsets.setdefault(key, value)

    grid = base_grid(survey, cols, rows)
    xs, ys = grid["xs"], grid["ys"]

    sheets: list[dict[str, Any]] = []
    for r in range(rows):
        for c in range(cols):
            sheets.append(
                {
                    "id": f"S{r+1}{c+1}",
                    "row": r,
                    "col": c,
                    "label": f"图幅 {chr(65 + r)}{c + 1}",
                    "rect": [xs[c], ys[r], xs[c + 1], ys[r + 1]],
                }
            )

    seams: list[dict[str, Any]] = []
    # 纵向接缝段：沿 y 方向跨越第 r 行图幅带。
    for c in range(cols - 1):
        base_x = xs[c + 1]
        for r in range(rows):
            key = f"V{c}R{r}"
            dx = _offset(offsets, key)
            x = base_x + dx
            seams.append(
                {
                    "id": key,
                    "kind": "vertical",
                    "index": c,
                    "band": r,
                    "offset": dx,
                    "base": base_x,
                    "points": [[x, ys[r]], [x, ys[r + 1]]],
                    "label": f"竖缝 V{c + 1}·R{r + 1} Δx={dx:+.1f}",
                }
            )
    # 横向接缝段：沿 x 方向跨越第 c 列图幅带。
    for r in range(rows - 1):
        base_y = ys[r + 1]
        for c in range(cols):
            key = f"H{r}C{c}"
            dy = _offset(offsets, key)
            y = base_y + dy
            seams.append(
                {
                    "id": key,
                    "kind": "horizontal",
                    "index": r,
                    "band": c,
                    "offset": dy,
                    "base": base_y,
                    "points": [[xs[c], y], [xs[c + 1], y]],
                    "label": f"横缝 H{r + 1}·C{c + 1} Δy={dy:+.1f}",
                }
            )

    # 接缝交点处的错口连接（把相邻段端点用短折线连起来，便于画布画 jog）。
    jogs: list[dict[str, Any]] = []
    for c in range(cols - 1):
        for r in range(rows - 1):
            v_above = next(s for s in seams if s["id"] == f"V{c}R{r}")
            v_below = next(s for s in seams if s["id"] == f"V{c}R{r + 1}")
            h_left = next(s for s in seams if s["id"] == f"H{r}C{c}")
            h_right = next(s for s in seams if s["id"] == f"H{r}C{c + 1}")
            cross_x_base, cross_y_base = xs[c + 1], ys[r + 1]
            jogs.append(
                {
                    "id": f"J{c}R{r}",
                    "cross": [cross_x_base, cross_y_base],
                    "vertical_jog": [
                        v_above["points"][1],
                        [cross_x_base, cross_y_base],
                        v_below["points"][0],
                    ],
                    "horizontal_jog": [
                        h_left["points"][1],
                        [cross_x_base, cross_y_base],
                        h_right["points"][0],
                    ],
                }
            )

    return {
        "cols": cols,
        "rows": rows,
        "bounds": [xs[0], ys[0], xs[-1], ys[-1]],
        "sheets": sheets,
        "seams": seams,
        "jogs": jogs,
        "seam_offsets": {s["id"]: s["offset"] for s in seams},
        "stagger_amplitude": amp,
    }


def quad_point(p0: Point, control: Point, p1: Point, t: float) -> Point:
    mt = 1.0 - t
    return (
        mt * mt * p0[0] + 2 * mt * t * control[0] + t * t * p1[0],
        mt * mt * p0[1] + 2 * mt * t * control[1] + t * t * p1[1],
    )


def link_control(link: dict[str, Any], ports_by_id: dict[str, dict[str, Any]]) -> tuple[Point, Point, Point]:
    a = tuple(ports_by_id[link["from"]]["geometry"])  # type: ignore[arg-type]
    b = tuple(ports_by_id[link["to"]]["geometry"])  # type: ignore[arg-type]
    mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = max((dx * dx + dy * dy) ** 0.5, 1e-9)
    bend = float(link.get("bend", 0.0))
    control = (mx - dy / length * bend, my + dx / length * bend)
    return a, control, b


def sample_link(
    link: dict[str, Any], ports_by_id: dict[str, dict[str, Any]], n: int = 24
) -> list[Point]:
    p0, c, p1 = link_control(link, ports_by_id)
    return [quad_point(p0, c, p1, i / n) for i in range(n + 1)]


def sheet_id_at(point: Point, layout: dict[str, Any]) -> str | None:
    x, y = point
    for sheet in layout["sheets"]:
        x0, y0, x1, y1 = sheet["rect"]
        if x0 <= x <= x1 and y0 <= y <= y1:
            return sheet["id"]
    return None


def sheets_crossed_by_link(
    link: dict[str, Any],
    ports_by_id: dict[str, dict[str, Any]],
    layout: dict[str, Any],
) -> list[str]:
    """Sheets whose base rectangle the sampled link curve passes through."""
    ids: list[str] = []
    for point in sample_link(link, ports_by_id):
        sid = sheet_id_at(point, layout)
        if sid and sid not in ids:
            ids.append(sid)
    return ids
