"""Typed style-expression evaluator.

Expressions are plain JSON-compatible data, e.g.::

    ["get", "navigable"]
    ["==", ["get", "passengers"], 0]
    ["case", [["<", ["get", "zoom"], 12], "thin"], "thick"]
    ["to-number", ["get", "depth"], 0.0]

Evaluation is total: an operator that cannot be applied (arithmetic on text,
conversion failure, ...) returns :class:`Failure` instead of raising, and any
failure propagating through an expression yields the explicit fallback given
to :func:`evaluate`. Every evaluation appends human-readable steps so the
GUI trace panel can explain why a value came out the way it did.
"""

from __future__ import annotations

from typing import Any, Callable

from .values import EMPTY, MISSING, FAILURE, Failure, classify, is_missing_like


class EvalContext:
    """Feature + zoom evaluation state, including the step trace."""

    def __init__(self, props: dict[str, Any], zoom: float) -> None:
        self.props = props
        self.zoom = zoom
        self.steps: list[dict[str, Any]] = []

    def log(self, expr: Any, result: Any, note: str = "") -> None:
        self.steps.append(
            {
                "expr": _short(expr),
                "result": _decode(result),
                "state": _state(result),
                "note": note,
            }
        )


def _short(expr: Any, limit: int = 60) -> str:
    text = str(expr)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _decode(value: Any) -> Any:
    if value is EMPTY:
        return None
    if value is MISSING:
        return None
    if isinstance(value, Failure):
        return None
    return value


def _state(value: Any) -> str:
    if value is EMPTY:
        return "empty"
    if value is MISSING:
        return "missing"
    if isinstance(value, Failure):
        return "failure"
    if value is FAILURE:
        return "failure"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "zero" if value == 0 else "number"
    return "value"


def _fail(ctx: EvalContext, expr: Any, reason: str) -> Failure:
    failure = Failure(reason)
    ctx.log(expr, failure, reason)
    return failure


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numeric_comparable(value: Any) -> bool:
    # Booleans are deliberately excluded: False must not compare equal to 0.
    return _is_number(value)


def evaluate(expr: Any, ctx: EvalContext, fallback: Any = None) -> Any:
    """Evaluate ``expr`` against ``ctx``; failures become ``fallback``."""
    try:
        result = _eval(expr, ctx)
    except Exception as exc:  # defensive: evaluation must stay total
        result = _fail(ctx, expr, f"error: {exc}")
    if isinstance(result, Failure) or result in (FAILURE, MISSING, EMPTY):
        ctx.log(
            ["fallback", expr, fallback],
            fallback,
            f"fallback used because state={_state(result)}",
        )
        return fallback
    return result


def _eval(expr: Any, ctx: EvalContext) -> Any:
    if not isinstance(expr, list):
        if isinstance(expr, str) and expr == "$zoom":
            ctx.log(expr, ctx.zoom)
            return ctx.zoom
        ctx.log(expr, expr, "literal")
        return expr

    op = expr[0]
    handler = _HANDLERS.get(op)
    if handler is None:
        return _fail(ctx, expr, f"unknown operator {op!r}")
    return handler(expr, ctx)


def _h_get(expr: list, ctx: EvalContext) -> Any:
    key = expr[1]
    value = classify(ctx.props, key)
    if value is MISSING:
        ctx.log(expr, value, f"property {key!r} is absent")
    elif value is EMPTY:
        ctx.log(expr, value, f"property {key!r} is present but empty")
    else:
        ctx.log(expr, value, f"property {key!r} read from feature")
    return value


def _h_has(expr: list, ctx: EvalContext) -> Any:
    key = expr[1]
    result = key in ctx.props
    ctx.log(expr, result, "key presence (empty value still counts as present)")
    return result


def _h_to_number(expr: list, ctx: EvalContext) -> Any:
    raw = _eval(expr[1], ctx)
    if is_missing_like(raw):
        return raw if isinstance(raw, Failure) else _fail(
            ctx, expr, f"cannot convert state={_state(raw)} to number"
        )
    if _is_number(raw):
        ctx.log(expr, raw, "already a number")
        return raw
    if isinstance(raw, str):
        try:
            value = float(raw) if "." in raw else int(raw)
        except ValueError:
            return _fail(ctx, expr, f"non-numeric text {raw!r}")
        ctx.log(expr, value, "text converted to number")
        return value
    return _fail(ctx, expr, f"cannot convert {type(raw).__name__} to number")


def _h_case(expr: list, ctx: EvalContext) -> Any:
    for branch in expr[1:]:
        if isinstance(branch, list) and len(branch) == 2 and isinstance(branch[0], list):
            cond = _eval(branch[0], ctx)
            if isinstance(cond, Failure):
                return cond
            if cond is True:
                value = _eval(branch[1], ctx)
                ctx.log(expr, value, f"case branch taken: {_short(branch[0])}")
                return value
    return _fail(ctx, expr, "no case branch matched")


def _h_match(expr: list, ctx: EvalContext) -> Any:
    input_expr, *rest = expr[1:]
    actual = _eval(input_expr, ctx)
    if isinstance(actual, Failure):
        return actual
    i = 0
    while i < len(rest) - 1:
        labels, output = rest[i], rest[i + 1]
        if not isinstance(labels, list):
            return _fail(ctx, expr, "match labels must be a list")
        for label in labels:
            if _loose_equal(actual, label):
                value = _eval(output, ctx)
                ctx.log(expr, value, f"match label {label!r}")
                return value
        i += 2
    default = rest[-1]
    value = _eval(default, ctx)
    ctx.log(expr, value, "match default")
    return value


def _loose_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if _is_number(a) and _is_number(b):
        return a == b
    return a == b


def _h_coalesce(expr: list, ctx: EvalContext) -> Any:
    for sub in expr[1:]:
        value = _eval(sub, ctx)
        if not is_missing_like(value):
            ctx.log(expr, value, "first non-empty value")
            return value
    return _fail(ctx, expr, "coalesce: every argument was empty/missing/failed")


def _comparison(name: str, compare: Callable[[Any, Any], bool]) -> Callable:
    def handler(expr: list, ctx: EvalContext) -> Any:
        left = _eval(expr[1], ctx)
        right = _eval(expr[2], ctx)
        if isinstance(left, Failure) or isinstance(right, Failure):
            return left if isinstance(left, Failure) else right
        if is_missing_like(left) or is_missing_like(right):
            ctx.log(expr, False, f"{name}: missing-like state never satisfies a comparison")
            return False
        if name in ("==", "!="):
            equal = _loose_equal(left, right)
            result = equal if name == "==" else not equal
        else:
            if not (_numeric_comparable(left) and _numeric_comparable(right)):
                return _fail(ctx, expr, f"{name}: operands are not numeric")
            result = compare(left, right)
        ctx.log(expr, result)
        return result

    return handler


def _h_all(expr: list, ctx: EvalContext) -> Any:
    for sub in expr[1:]:
        value = _eval(sub, ctx)
        if isinstance(value, Failure):
            return value
        if value is not True:
            ctx.log(expr, False, "all: short-circuit")
            return False
    ctx.log(expr, True)
    return True


def _h_any(expr: list, ctx: EvalContext) -> Any:
    for sub in expr[1:]:
        value = _eval(sub, ctx)
        if isinstance(value, Failure):
            return value
        if value is True:
            ctx.log(expr, True, "any: short-circuit")
            return True
    ctx.log(expr, False)
    return False


def _state_test(expected: Any) -> Callable:
    def handler(expr: list, ctx: EvalContext) -> Any:
        value = _eval(expr[1], ctx)
        result = value is expected or (expected is FAILURE and isinstance(value, Failure))
        ctx.log(expr, result, f"explicit state test for {_state(value)!r}")
        return result

    return handler


def _h_not(expr: list, ctx: EvalContext) -> Any:
    value = _eval(expr[1], ctx)
    if isinstance(value, Failure):
        return value
    if is_missing_like(value):
        ctx.log(expr, True, "not: missing-like is not truthy")
        return True
    result = not value
    ctx.log(expr, result)
    return result


def _arithmetic(name: str) -> Callable:
    ops = {
        "+": lambda a, b: a + b,
        "-": lambda a, b: a - b,
        "*": lambda a, b: a * b,
        "/": lambda a, b: a / b,
    }

    def handler(expr: list, ctx: EvalContext) -> Any:
        left = _eval(expr[1], ctx)
        right = _eval(expr[2], ctx)
        if isinstance(left, Failure) or isinstance(right, Failure):
            return left if isinstance(left, Failure) else right
        if not (_numeric_comparable(left) and _numeric_comparable(right)):
            return _fail(ctx, expr, f"{name}: non-numeric operand")
        if name == "/" and right == 0:
            return _fail(ctx, expr, "division by zero")
        result = ops[name](left, right)
        ctx.log(expr, result)
        return result

    return handler


_HANDLERS = {
    "get": _h_get,
    "has": _h_has,
    "empty": _state_test(EMPTY),
    "missing": _state_test(MISSING),
    "failed": _state_test(FAILURE),
    "to-number": _h_to_number,
    "case": _h_case,
    "match": _h_match,
    "coalesce": _h_coalesce,
    "all": _h_all,
    "any": _h_any,
    "not": _h_not,
    "==": _comparison("==", lambda a, b: a == b),
    "!=": _comparison("!=", lambda a, b: a != b),
    "<": _comparison("<", lambda a, b: a < b),
    "<=": _comparison("<=", lambda a, b: a <= b),
    ">": _comparison(">", lambda a, b: a > b),
    ">=": _comparison(">=", lambda a, b: a >= b),
    "+": _arithmetic("+"),
    "-": _arithmetic("-"),
    "*": _arithmetic("*"),
    "/": _arithmetic("/"),
}
