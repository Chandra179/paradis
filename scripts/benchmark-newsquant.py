#!/usr/bin/env python3
"""Measure scalar quantity extraction and optional concept attachment on NewsQuant."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from bisect import bisect_right
from collections import Counter
from decimal import Decimal
from pathlib import Path

SCALAR = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
RANGE = re.compile(rf"({SCALAR.pattern})\s*[-–]\s*({SCALAR.pattern})")
NOUN = {"NOUN", "PROPN"}
COMPOUND = {"amod", "compound", "flat"}
SUBJECT = {"nsubj", "nsubjpass", "nsubj:pass"}
DIMENSION_UNITS = {
    alias: name
    for name, aliases in {
        "%": "percentage",
        "dollar": "$",
        "metre": "m meter meters metre metres",
        "kilometre": "km kilometer kilometers kilometre kilometres",
        "decimetre": "dm decimeter decimeters decimetre decimetres",
        "centimetre": "cm centimeter centimeters centimetre centimetres",
        "millimetre": "mm millimeter millimeters millimetre millimetres",
        "micrometre": "µm μm micrometer micrometers micrometre micrometres",
        "picometre": "picometer picometers picometre picometres",
        "mile": "mi mile miles",
        "yard": "yd yard yards",
        "foot": "ft foot feet",
        "inch": "inch inches",
        "kilogram": "kg kilogram kilograms",
        "gram": "g gram grams",
        "milligram": "mg milligram milligrams",
        "microgram": "µg μg microgram micrograms",
        "pound-mass": "lb lbs pound pounds",
        "ounce": "oz ounce ounces",
        "metric ton": "tonne tonnes",
        "millilitre": "ml milliliter milliliters millilitre millilitres",
        "litre": "l liter liters litre litres",
        "kilometre per hour": "km/h",
        "mile per hour": "mph",
        "millisecond": "milliseconds",
        "second": "seconds",
        "minute": "minutes",
        "hour": "hours",
        "day": "days",
        "week": "weeks",
        "month": "months",
        "year": "years",
    }.items()
    for alias in aliases.split()
}


def measurement(value, unit, normalized_units=False):
    value = value.strip()
    if not SCALAR.fullmatch(value):
        return None
    unit = " ".join(unit.lower().split())
    # Count the symbol and its spelled-out form as the same unit.
    if unit in ("percent", "per cent"):
        unit = "%"
    if unit.startswith("us $"):
        unit = "us$" + unit[len("us $"):]
    if normalized_units:
        unit = re.sub(r" */ *", "/", unit)
        numerator, per, denominator = unit.partition(" per ")
        unit = DIMENSION_UNITS.get(numerator, numerator) + per + denominator
    return Decimal(value), unit


def scores(expected, predicted, filter_key=lambda key: True):
    expected = Counter({key: count for key, count in expected.items() if filter_key(key)})
    predicted = Counter({key: count for key, count in predicted.items() if filter_key(key)})
    matched = (expected & predicted).total()
    gold, found = expected.total(), predicted.total()
    return {
        "gold": gold,
        "predictions": found,
        "matches": matched,
        "precision": matched / found if found else None,
        "recall": matched / gold if gold else None,
        "f1": 2 * matched / (gold + found) if gold + found else None,
    }


def extract(executable, sentences, dependency_python, normalized_units=False):
    text = "\n".join(sentences)
    encoded = text.encode()
    offsets = [0]
    for sentence in sentences:
        offsets.append(offsets[-1] + len(sentence.encode()) + 1)

    with tempfile.TemporaryDirectory(prefix="paradis-newsquant-") as directory:
        path = Path(directory) / "sentences.txt"
        path.write_bytes(encoded)
        result = subprocess.run(
            [executable, "--source-id", "newsquant", "--", path],
            check=True, capture_output=True, encoding="utf-8", timeout=30,
        )
        annotations = None
        if dependency_python:
            parsed = subprocess.run(
                [dependency_python, Path(__file__).with_name("parse-dependencies.py"), path,
                 "--one-sentence-per-line"],
                check=True, capture_output=True, encoding="utf-8", timeout=60,
            )
            annotations = json.loads(parsed.stdout)
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    attempt, document_row, *candidate_rows = rows
    document = document_row["document"]
    digest = hashlib.sha256(encoded).hexdigest()
    if (
        attempt["record_type"] != "attempt"
        or attempt["disposition"] != "accepted"
        or document_row["record_type"] != "document"
        or document_row["truncated"]
        or document_row["candidate_count"] != len(candidate_rows)
        or document["id"] != attempt["document_version_id"]
        or document["normalized_text"] != text
        or document["normalized_text_sha256"] != digest
        or document["payload_sha256"] != digest
    ):
        raise ValueError("extractor did not return the complete unchanged corpus")

    predicted = Counter()
    ranges = Counter()
    versions = set()
    mentions = [[] for _ in sentences]
    for row in candidate_rows:
        candidate = row["candidate"]
        value = candidate["value"]
        if value["kind"] not in {"quantity", "quantity_range"}:
            continue
        evidence = candidate["evidence"]
        start, end = evidence["start_byte"], evidence["end_byte"]
        sentence = bisect_right(offsets, start) - 1
        if (
            row["record_type"] != "candidate"
            or evidence["document_version_id"] != document["id"]
            or not 0 <= sentence < len(sentences)
            or not offsets[sentence] <= start < end < offsets[sentence + 1]
            or encoded[start:end] != evidence["quote"].encode()
            or not candidate["rule_id"]
            or not candidate["extractor_version"]
        ):
            raise ValueError("quantity has invalid evidence or spans multiple sentences")
        versions.add(candidate["extractor_version"])
        if value["kind"] == "quantity_range":
            key = range_measurement(value["lower"], value["upper"], value["unit"], normalized_units)
            if key is None:
                raise ValueError("expected ascending decimal range bounds")
            ranges[(sentence, *key)] += 1
            continue
        key = measurement(value["value"], value["unit"], normalized_units)
        if key is None:
            raise ValueError("expected a scalar quantity candidate")
        predicted[(sentence, *key)] += 1
        mentions[sentence].append((start, end, key))
    return predicted, sorted(versions), (encoded, offsets, mentions, annotations), ranges


def range_measurement(lower, upper, unit, normalized_units):
    lower = measurement(lower, unit, normalized_units)
    upper = measurement(upper, unit, normalized_units)
    if lower is None or upper is None or lower[0] > upper[0]:
        return None
    return lower[0], upper[0], lower[1]


def concept_terms(value):
    return tuple(sorted(set(re.findall(r"[^,\s]+", value.casefold())) - {"-", "—"}))


def dependency_noun(tokens, children, words, anchors, nouns, end):
    # A measure followed by "of" can name the measured concept explicitly.
    complement = {
        child for parent in anchors for prep in children[parent]
        if words[prep].casefold() == "of" and tokens[prep]["start_byte"] >= end
        for child in children[prep]
        if tokens[child]["relation"] == "pobj" and child in nouns
    }
    external_heads = {tokens[index]["head"] for index in anchors} - anchors - {None}
    heads = complement or external_heads
    if len(heads) != 1:
        return None
    head = next(iter(heads))
    if head in nouns:
        return head
    if tokens[head]["pos"] == "ADP":
        head = tokens[head]["head"]
    if head is None or tokens[head]["pos"] not in {"VERB", "AUX"}:
        return None
    subjects = [child for child in children[head] if tokens[child]["relation"] in SUBJECT]
    return subjects[0] if len(subjects) == 1 and subjects[0] in nouns else None


def concept_predictions(encoded, offsets, mentions, annotations):
    trees = annotations["sentences"]
    if (
        annotations["normalized_text_sha256"] != hashlib.sha256(encoded).hexdigest()
        or len(trees) != len(mentions)
    ):
        raise ValueError("dependency annotations do not match the corpus")

    methods = {"nearest_nominal_v1": Counter(), "local_dependency_v1": Counter()}
    for sentence, (tokens, quantities) in enumerate(zip(trees, mentions)):
        children = [[] for _ in tokens]
        words = []
        cursor = offsets[sentence]
        limit = offsets[sentence + 1] - 1
        for index, token in enumerate(tokens):
            start, end = token["start_byte"], token["end_byte"]
            if not cursor <= start < end <= limit or encoded[cursor:start].decode().strip():
                raise ValueError("dependency token ranges do not cover the sentence")
            words.append(encoded[start:end].decode())
            cursor = end
            head = token["head"]
            if head is not None:
                if not 0 <= head < len(tokens) or index == head:
                    raise ValueError("invalid dependency head")
                children[head].append(index)
        if encoded[cursor:limit].decode().strip():
            raise ValueError("dependency token ranges leave text uncovered")

        overlapping = [
            {index for index, token in enumerate(tokens)
             if token["start_byte"] < end and start < token["end_byte"]}
            for start, end, _ in quantities
        ]
        occupied = set().union(*overlapping)
        nouns = {index for index, token in enumerate(tokens)
                 if token["pos"] in NOUN and index not in occupied}
        for (_, end, key), anchors in zip(quantities, overlapping):
            if not nouns or not anchors:
                continue
            distances = {noun: min(abs(noun - anchor) for anchor in anchors) for noun in nouns}
            smallest = min(distances.values())
            nearest = [noun for noun, distance in distances.items() if distance == smallest]
            choices = {
                "nearest_nominal_v1": nearest[0] if len(nearest) == 1 else None,
                "local_dependency_v1": dependency_noun(tokens, children, words, anchors, nouns, end),
            }
            for method, noun in choices.items():
                if noun is None:
                    continue
                start = noun
                while (start - 1 in children[noun] and start - 1 not in occupied
                       and tokens[start - 1]["relation"] in COMPOUND):
                    start -= 1
                span = encoded[tokens[start]["start_byte"]:tokens[noun]["end_byte"]].decode()
                terms = concept_terms(span)
                if terms:
                    methods[method][(sentence, *key, terms)] += 1
    return methods


def score_concepts(expected, predicted, evidence, expected_concepts):
    def quantities(counts):
        result = Counter()
        for key, count in counts.items():
            result[key[:3]] += count
        return result

    measurable = quantities(expected_concepts)
    ceiling = (measurable & predicted).total()
    encoded, offsets, mentions, annotations = evidence
    predictions = concept_predictions(encoded, offsets, mentions, annotations)
    return {
        "parser": annotations["parser"],
        "gold_with_concept": expected_concepts.total(),
        "gold_without_concept": expected.total() - expected_concepts.total(),
        "value_unit_ceiling_matches": ceiling,
        "methods": {
            name: {
                **scores(expected_concepts, proposals),
                "matching_labeled_quantities": (measurable & quantities(proposals)).total(),
                "abstentions": predicted.total() - proposals.total(),
                "verified_concept_spans": proposals.total(),
            }
            for name, proposals in predictions.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("newsquant", type=Path)
    parser.add_argument("--extractor", default=Path("target/debug/paradis-snapshot"), type=Path)
    parser.add_argument("--dependency-python", type=Path, help="Python with the offline spaCy model")
    parser.add_argument("--normalized-unit-labels", action="store_true",
                        help="score CQE dimension labels using same-unit spelling aliases")
    parser.add_argument("--ranges", action="store_true",
                        help="also score ascending numeric range labels")
    args = parser.parse_args()
    try:
        raw = args.newsquant.read_bytes()
        data = json.loads(raw)
        sentences = [row["text"].strip() for row in data]
        if not sentences or any(not sentence or "\r" in sentence or "\n" in sentence for sentence in sentences):
            raise ValueError("expected one nonempty line per sentence")
        expected = Counter()
        expected_ranges = Counter()
        expected_concepts = Counter()
        excluded = 0
        for index, row in enumerate(data):
            for item in row["quantities"]:
                unit = item["normalized_unit"] if args.normalized_unit_labels else item["unit"]
                key = measurement(item["value"], unit, args.normalized_unit_labels)
                if key is None:
                    excluded += 1
                    bounds = RANGE.fullmatch(item["value"].strip())
                    if args.ranges and bounds:
                        key = range_measurement(*bounds.groups(), unit, args.normalized_unit_labels)
                        if key is not None:
                            expected_ranges[(index, *key)] += 1
                else:
                    expected[(index, *key)] += 1
                    if args.dependency_python:
                        terms = concept_terms(item["referred_concepts"])
                        if terms:
                            expected_concepts[(index, *key, terms)] += 1
        predicted, versions, evidence, predicted_ranges = extract(
            args.extractor, sentences, args.dependency_python, args.normalized_unit_labels,
        )
        report = {
            "corpus_sha256": hashlib.sha256(raw).hexdigest(),
            "sentences": len(sentences),
            "excluded_non_scalar_annotations": excluded,
            "extractor_versions": versions,
            "scalar_quantities": scores(expected, predicted),
            "percentages": scores(expected, predicted, lambda item: item[2] == "%"),
            "other_quantities": scores(expected, predicted, lambda item: item[2] != "%"),
            "verified_quantity_spans": predicted.total(),
        }
        if args.dependency_python:
            report["quantity_concepts"] = score_concepts(expected, predicted, evidence, expected_concepts)
        if args.normalized_unit_labels:
            report["unit_scoring"] = "dimension_aliases_v1"
        if args.ranges:
            report["quantity_ranges"] = scores(expected_ranges, predicted_ranges)
            report["currency_symbol_ranges"] = scores(
                expected_ranges, predicted_ranges,
                lambda key: key[3].partition(" ")[0] in {"$", "£", "€", "us$"},
            )
            report["verified_range_spans"] = predicted_ranges.total()
            report["excluded_non_scalar_range_labels"] = excluded - expected_ranges.total()
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, subprocess.SubprocessError) as error:
        parser.exit(1, f"NewsQuant scoring failed: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
