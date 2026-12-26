"""Additional formatting diagnostic. Never accepts a prediction as evidence."""

import re

from score import formula_tokens


def presentation(value):
    tokens = formula_tokens(value)
    # Keep fraction arguments, script scope, operators and all visible delimiters.
    # Only unwrap a complete fraction or root in an expression operand position.
    pairs = {}
    stack = []
    for i, token in enumerate(tokens):
        if token == "{":
            stack.append(i)
        elif token == "}":
            if not stack:
                return None
            pairs[stack.pop()] = i
    if stack or re.search(r"(?<![\\a-zA-Z])frac\s*\{", value):
        return None
    skip = set()
    for i, end in pairs.items():
        head = tokens[i + 1]
        if (
            end == i + 2
            and i
            and tokens[i - 1] in ("_", "^")
            and re.fullmatch(r"\\[a-zA-Z]+", head)
        ):
            skip.update((i, end))
        if i and tokens[i - 1] not in ("=", "+", "-", "("):
            continue
        count = {r"\frac": 2, r"\sqrt": 1}.get(head, 0)
        if not count:
            continue
        pos = i + 2
        for _ in range(count):
            if pos not in pairs or pairs[pos] == pos + 1:
                pos = -1
                break
            pos = pairs[pos] + 1
        if pos == end and (end + 1 == len(tokens) or tokens[end + 1] not in ("^", "_")):
            skip.update((i, end))
    return [
        t
        for i, t in enumerate(tokens)
        if i not in skip and not (t == r"\big" and tokens[i + 1 : i + 2] == ["/"])
    ]


def compare(expected, actual):
    a, b = presentation(expected), presentation(actual)
    if a is None or b is None or not a or not b:
        return "invalid or missing"
    if formula_tokens(expected) == formula_tokens(actual):
        return "original match"
    if a == b:
        return "formatting only"
    return "review difference"
