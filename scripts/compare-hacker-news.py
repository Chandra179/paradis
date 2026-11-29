#!/usr/bin/env python3
"""Compare two title-only Hacker News captures by story ID."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen


def read_capture(path, normalizer):
    with path.open(encoding="utf-8") as capture:
        return validate_capture((json.loads(line) for line in capture), path, normalizer)


def validate_capture(records, path, normalizer):
    documents = {}
    versions = {}
    attempts = []
    for row in records:
        record_type = row["record_type"]
        if record_type == "request_attempt":
            attempts.append({
                key: row.get(key)
                for key in ("request_kind", "http_status", "disposition", "reason")
            })
            continue
        if record_type == "document":
            document = row["document"]
            story_id = row["source_record"]["id"]
            version = document["id"]
            text = document["normalized_text"].encode()
            if (
                story_id in documents
                or version in versions
                or document["normalizer_version"] != normalizer
                or hashlib.sha256(text).hexdigest() != document["normalized_text_sha256"]
            ):
                raise ValueError(f"{path}: inconsistent document for story {story_id}")
            documents[story_id] = (text, Counter())
            versions[version] = story_id
            continue
        if record_type == "candidate":
            candidate = row["candidate"]
            evidence = candidate["evidence"]
            version = evidence["document_version_id"]
            if version not in versions:
                raise ValueError(f"{path}: candidate cites an unknown version ID")
            text, candidates = documents[versions[version]]
            start, end = evidence["start_byte"], evidence["end_byte"]
            quote = evidence["quote"]
            arguments = (candidate.get("argument_evidence") or {}).values()
            if any(
                argument["document_version_id"] != version
                or not 0 <= argument["start_byte"] < argument["end_byte"] <= len(text)
                or text[argument["start_byte"]:argument["end_byte"]] != argument["quote"].encode()
                for argument in arguments
            ):
                raise ValueError(f"{path}: candidate cites invalid argument evidence")
            if (
                not 0 <= start < end <= len(text)
                or text[start:end] != quote.encode()
                or not candidate["rule_id"]
                or not candidate["extractor_version"]
            ):
                raise ValueError(f"{path}: candidate cites an invalid evidence span")
            candidates[(json.dumps(candidate["value"], sort_keys=True), start, end, quote)] += 1
            continue
        raise ValueError(f"{path}: unexpected record type {record_type!r}")
    if not attempts:
        raise ValueError(f"{path}: missing request attempts")
    return documents, attempts


def server_capture(server, receipt_id, normalizer, policy):
    def get(path):
        with urlopen(server.rstrip("/") + path, timeout=15) as response:
            return json.load(response)

    receipt = get("/feeds/imports/" + quote(receipt_id, safe=""))
    if (
        receipt["attempt_id"] != receipt_id
        or receipt["retention"] != "title_only"
        or receipt["disposition"] != "accepted"
        or receipt["acquisition"]["policy"] != policy
    ):
        raise ValueError(f"{receipt_id}: expected an accepted {policy} receipt")

    def records():
        for request in receipt["acquisition"]["requests"]:
            yield {
                "record_type": "request_attempt",
                "request_kind": request["url"],
                "http_status": request["status"],
                "disposition": request["disposition"],
                "reason": request["reason"],
            }
        for entry in receipt["entries"]:
            story_id = int(entry["item_id"])
            field, = entry["fields"]
            if story_id <= 0 or field["locator"] != "title":
                raise ValueError(f"{receipt_id}: invalid story or non-title field")
            version = field["document_version_id"]
            document = get("/documents/" + quote(version, safe=""))
            if document["id"] != version:
                raise ValueError(f"{receipt_id}: document version mismatch")
            yield {"record_type": "document", "document": document, "source_record": {"id": story_id}}
            for candidate in document["candidates"]:
                yield {
                    "record_type": "candidate",
                    "candidate": {
                        **candidate,
                        "evidence": {
                            "document_version_id": version,
                            **{key: candidate[key] for key in ("start_byte", "end_byte", "quote")},
                        },
                    },
                }

    return validate_capture(records(), receipt_id, normalizer)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api_capture", help="capture file or API receipt ID")
    parser.add_argument("other_capture", help="capture file or second receipt ID")
    parser.add_argument("--server", help="compare saved receipts on a running Paradis server")
    parser.add_argument("--route", choices=("page", "rss"), default="page")
    args = parser.parse_args()
    try:
        route = args.route
        normalizer, policy = {
            "page": ("hn-front-page-title-v1", "hacker-news-front-page-v1-title-only"),
            "rss": ("hn-rss-title-v1", "hacker-news-rss-title-only-v1"),
        }[route]
        if args.server:
            api, api_attempts = server_capture(
                args.server, args.api_capture, "hn-title-v1", "hacker-news-public-api-v1-title-only"
            )
            other, other_attempts = server_capture(args.server, args.other_capture, normalizer, policy)
        else:
            api, api_attempts = read_capture(Path(args.api_capture), "hn-title-v1")
            other, other_attempts = read_capture(Path(args.other_capture), normalizer)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Hacker News comparison failed: {error}\n")
    shared = api.keys() & other.keys()
    matching_title = {story_id for story_id in shared if api[story_id][0] == other[story_id][0]}
    matching_candidates = {story_id for story_id in matching_title if api[story_id][1] == other[story_id][1]}
    print(json.dumps({
        "api_titles": len(api),
        f"{route}_titles": len(other),
        "matched_story_ids": len(shared),
        "exact_title_matches": len(matching_title),
        "matching_candidate_sets_on_equal_titles": len(matching_candidates),
        "api_only_story_ids": sorted(api.keys() - other.keys()),
        f"{route}_only_story_ids": sorted(other.keys() - api.keys()),
        "title_mismatch_story_ids": sorted(shared - matching_title),
        "candidate_mismatch_story_ids_on_equal_titles": sorted(matching_title - matching_candidates),
        "api_candidates": sum(candidates.total() for _, candidates in api.values()),
        f"{route}_candidates": sum(candidates.total() for _, candidates in other.values()),
        "api_attempts": api_attempts,
        f"{route}_attempts": other_attempts,
    }, indent=2))


if __name__ == "__main__":
    main()
