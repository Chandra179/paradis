"""Attach the mounted fixture and runtime identifiers to a worker stream."""

import json
import sys
from pathlib import Path

from score import file_hash

with Path(sys.argv[1]).open() as stream:
    header = json.loads(next(stream))
    header.update(source_sha256=file_hash(Path(sys.argv[2])), image=sys.argv[3])
    print(json.dumps(header))
    for line in stream:
        print(line, end="")
