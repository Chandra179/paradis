"""Check the production coordinate mapping over exact real numbers."""

from adaptive import normalized_box
from z3 import And, Not, Reals, Solver, sat, unsat

x, y, w, h, cw, ch, a, b, c, d = Reals("x y w h cw ch a b c d")
solver = Solver()
solver.set(timeout=10000)
solver.add(
    x >= 0,
    y >= 0,
    x + cw <= w,
    y + ch <= h,
    a >= 0,
    a < c,
    c <= cw,
    b >= 0,
    b < d,
    d <= ch,
)
if solver.check() != sat:
    raise SystemExit("Invalid or undecidable crop assumptions")
left, top, right, bottom = normalized_box((x, y), (w, h), (a, b, c, d))
valid = And(
    0 <= left,
    left < right,
    right <= 1,
    0 <= top,
    top < bottom,
    bottom <= 1,
    left * w == x + a,
    right * w == x + c,
    top * h == y + b,
    bottom * h == y + d,
)
solver.add(Not(valid))
result = solver.check()
if result != unsat:
    raise SystemExit(
        f"Crop proof failed: {solver.model() if result == sat else solver.reason_unknown()}"
    )
print("Proved normalized bounds and page offsets for valid crops over exact reals")
