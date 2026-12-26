"""Optional conservative symbolic check for non-exact transcriptions."""

from latex2sympy2_extended import latex2sympy
from latex2sympy2_extended.latex2sympy2 import ConversionConfig
from math_verify import verify
from math_verify.utils import TimeoutException, timeout

# OCR must preserve case and distinguish membership from equality.
CONVERSION = ConversionConfig(lowercase_symbols=False, interpret_contains_as_eq=False)


@timeout(5)
def compare(reference, prediction):
    a, b = [
        latex2sympy(expr, normalization_config=None, conversion_config=CONVERSION)
        for expr in (reference, prediction)
    ]
    if a.free_symbols != b.free_symbols or a.is_Relational != b.is_Relational:
        return False
    return all(
        verify(
            x,
            y,
            strict=True,
            float_rounding=12,
            timeout_seconds=None,
            raise_on_error=True,
        )
        for x, y in [(a, b), (b, a)]
    )


def check(reference, prediction):
    if not prediction:
        return False
    try:
        return compare(reference, prediction)
    except (Exception, TimeoutException):
        return None
