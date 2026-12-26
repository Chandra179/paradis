# Five-engine extraction comparison

The [results](results/five-engines.json) are a checkpoint. Check
`complete`, `paired_crops` and `pdf.pending` before interpreting the scores.
The target is 400 UniMER-Test crops, 100 mixed layout sheets and five real
PDF pages for each engine. A partial report includes only the longest
balanced prefix completed by all five engines and complete PDF streams.
The two experiments have independent denominators.

## Equations

The [UniMER protocol](unimer.md) describes the crop sampling, placement,
IoU matching and exact scoring. The same
[archive](https://huggingface.co/datasets/wanderkid/UniMER_Dataset/resolve/2343ddd963290469da36ca83e3a56c66e068add9/UniMER-Test.zip)
and path ordering extend to 100 per split. The report pins the archive
and ordered sample by SHA-256. Layout uses synthetic pages with known
rectangles. Recognition gets ground-truth crops independently of detection.
Surya uses a general block prompt. Other profiles get a formula hint.
MinerU uses PP-DocLayoutV4 ONNX and the local MinerU 2.5 Pro GGUF model
with one full-crop equation block. Docling uses Heron and CodeFormulaV2.

For non-exact predictions we parse the complete strings with
latex2sympy2-extended, preserve case, check free symbols and relation
status, then require strict Math-Verify agreement in both directions.
`exact_or_verified` combines exact matches with additional accepted pairs.
`inconclusive` counts parser or verifier errors and five-second timeouts.
These remain in the denominator. This heuristic can misinterpret notation
or fail on complex expressions. It cannot establish mathematical identity
in general. Mean character similarity equals one minus mean normalized
edit distance.

Wall seconds exclude initial model loading for UniMER. Crop times include
the isolated-crop layout diagnostic. We sampled summed container RSS after
each item, which can miss transient peaks and count shared pages twice.
After an out-of-memory interruption, PaddleOCR-VL reused 13 crop and three
sheet records from the pilot. The overlapping seven crops and two sheets
matched. Only records with timings contribute to resource metrics.
Concurrent jobs shared four CPU cores and 32 GiB. Timing is descriptive.

## Real PDF pages

The [original PDF URLs and SHA-256 hashes](../benchmarks/document/real_sources.json)
identify the sources. Physical pages start at one. OpenStax books are
from Rice University, available free at [OpenStax](https://openstax.org/)
under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
See originals for third-party credits. The NCHS brief is from CDC.

| Source | Page | Target |
| --- | ---: | --- |
| [NCHS Data Brief 507](https://www.cdc.gov/nchs/data/databriefs/db507.pdf) | 2 | Grouped bar chart, nine printed values |
| [University Physics](https://assets.openstax.org/oscms-prodcms/media/documents/university-physics-volume-1_-_WEB.pdf) | 114 | Position versus time line chart |
| University Physics | 39 | Bullseye illustration, negative control |
| [Financial Accounting](https://assets.openstax.org/oscms-prodcms/media/documents/principles-financial-accounting_-_WEB.pdf) | 105 | Eight amounts in a borderless table |
| [Calculus](https://assets.openstax.org/oscms-prodcms/media/documents/calculus-volume-1_-_WEB.pdf) | 40 | Point-slope equation |

Each page has three short text anchors. Scores count recovered phrases
and correctly ordered pairs out of the visible pairs, with 15 possible
pairs overall. The target class must match at IoU ≥ 0.50. A figure alone
does not earn chart credit. Chart payload presence and bar value occurrence
counts cannot verify series assignment or line coordinates. Tables require
the amount in the correct HTML row and column. The illustration can match
either panel or both together. The wider equation box including its number
is diagnostic only. We added the panel and number diagnostics after
inspecting MinerU output. These few targets are exploratory, with no
independent human sign-off. Worker peak RSS excludes child processes.

## Reproduction

Use the [engine setup](document-engines.md) and [base image](unimer.md).
Install the scoring requirements into a Python 3.12 environment. Put
the verified UniMER ZIP in an external directory and download the four
original PDFs there using the JSON keys as basenames with a .pdf suffix.
Use dedicated external package and model directories. Both Paddle profiles
here used the PP-Structure dependency directory with tokenizers 0.22.2.

```sh
root=/workspace/full
b=benchmarks/document
python -m pip install -r "$b/requirements-check.txt" -r "$b/requirements-equivalence.txt"
python "$b/real_pages.py" "$root" --prepare "$root"
for e in pp-structure paddleocr-vl surya mineru docling
do
  pkg=$e
  case $e in
    pp-structure|paddleocr-vl) pkg=paddleocr ;;
    surya) pkg=surya-ocr ;;
  esac
  sh "$b/unimer.sh" "$e" "/workspace/engines/$pkg" "/workspace/models/$e" "$root" 100
  sh "$b/mounted_fixture.sh" "$e" "/workspace/engines/$pkg" "/workspace/models/$e" "$root/real.pdf" > "$root/$e.jsonl"
done
python "$b/checkpoint.py" "$root"
```

Use `--partial` to inspect progress. A full score requires every expected
record. Keep the generated PDF, ZIP, model files and raw outputs external.
