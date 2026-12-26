# UniMER-Test equation benchmark

See the [five-engine comparison](five-engines.md) for the expanded benchmark.

## Scope

This is a CPU pilot on 20 of the 23,757 formula images in
[UniMER-Test](https://github.com/opendatalab/UniMERNet). The sample has
five simple printed expressions (SPE), five complex printed expressions
(CPE), five screenshots (SCE) and five handwritten expressions (HWE).
Each split is sorted by the SHA-256 of the UTF-8 ZIP member path. We
started with the first three per split and extended to five using the same
ordering. A single example changes a split rate by 20 percentage points.
The results cannot establish a production winner or be compared directly
with full-dataset scores.

## Results

| Profile | Page matches | Precision | Recall | Isolated crops labeled as math | Exact LaTeX | Mean edit distance |
| --- | --- | --- | --- | --- | --- | --- |
| PP-StructureV3 | 15/20 | 88.2% | 75% | 3/20 | 7/20 | 0.139 |
| PaddleOCR-VL | 16/20 | 84.2% | 80% | 0/20 | 10/20 | 0.049 |
| Surya | 16/20 | 88.9% | 80% | 18/20 | 1/20 | 0.314 |

PaddleOCR-VL had the closest LaTeX strings on this sample. Its layout
model labeled none of the isolated crops as equations, yet its formula
prompt returned ten exact matches on the same crops. Surya had one fewer
unmatched prediction than PaddleOCR-VL on the generated pages. The
recognition scores come from known crops, so these measurements cannot
predict the accuracy of chaining the two engines together.

| Exact normalized LaTeX | Simple printed | Complex printed | Screenshots | Handwritten |
| --- | --- | --- | --- | --- |
| PP-StructureV3 | 2/5 | 1/5 | 2/5 | 2/5 |
| PaddleOCR-VL | 3/5 | 2/5 | 4/5 | 1/5 |
| Surya | 0/5 | 0/5 | 1/5 | 0/5 |

The [machine-readable report](results/unimer-pilot.json) includes
per-category edit distances, false positives, misses and the sample digest.
The complete dataset would require over a thousand times as many crops
as this CPU run. Full-set performance remains unknown.

## Method

UniMER-Test supplies cropped formulas and LaTeX references. It has no
full-page layout annotations. We used two detection checks and one
recognition test on the same images.

- **Page detection** uses five generated single-column pages with four
  formulas each. Each row contains ordinary prose and a centered image
  from one split. Each image retains its original aspect ratio within
  a 768 by 176 pixel area. The pasted rectangle includes any blank margin.
  The scorer pairs predicted equation boxes with these rectangles by
  descending intersection over union (IoU), requiring at least 0.50 and
  allowing each box one match. Precision divides matches by predictions.
  Recall divides matches by 20. An unmatched prediction can be a misplaced
  box, a duplicate or a false alarm on text. This tests a controlled layout.
  Real PDFs can contain inline formulas, columns and less whitespace.
- **Crop labeling** counts isolated images with a formula, display_formula,
  inline_formula or Equation label. Equation numbers alone do not count.
  Every image is positive, so this check cannot estimate precision.
- **LaTeX recognition** supplies the original crop directly to the
  recognizer regardless of detection. We strip outer response tags and
  math delimiters and normalize whitespace following
  [UniMERNet test.py](https://github.com/opendatalab/UniMERNet/blob/5a2c80d96b1d2dba447ff18d873e5fb73ba03c35/test.py).
  The numeric image stem indexes the reference line starting at zero.
  The filenames have gaps. Exact matches require identical normalized
  strings. Normalized edit distance divides character Levenshtein distance
  by the longer string length, then averages over crops. Lower is better.
  Equivalent LaTeX can differ in braces, styling or spacing commands.
  These metrics measure source agreement, not mathematical equivalence.

We ran the components in separate offline Docker jobs on Linux x86-64,
Python 3.12, four CPU cores and 32 GiB memory. The jobs use the existing
[engine caches](document-engines.md) and [model hashes](results/engine-artifacts.json).
Paddle jobs share PaddleOCR 3.8.0, PaddlePaddle 3.3.1 and tokenizers 0.22.2,
with oneDNN disabled. Surya uses surya-ocr 0.24.1 with llama.cpp b13721.
These are component tests. No layout coordinates are fed to the recognizers.

| Profile | Layout | Direct recognition |
| --- | --- | --- |
| PP-StructureV3 | PP-DocLayout_plus-L | PP-FormulaNet_plus-L |
| PaddleOCR-VL | PP-DocLayoutV4 | PaddleOCR-VL-1.8-0.9B with its formula prompt |
| Surya | Surya 2.5 layout prompt | Surya 2.5 standard block OCR prompt with HTML math output |

The two vision-language recognizers use a limit of 1,024 generated tokens
per crop. Surya receives its standard block prompt, which can return plain
text or HTML. PaddleOCR-VL receives an explicit formula hint.

## Reproduce

Run from the repository root with Python 3.12 and the dedicated caches
from the engine setup. Keep the archive, dependencies, caches and raw
predictions outside the checkout. Check upstream terms before use.
The archive is read in place and verified before inference and scoring.

```sh
root=/workspace/unimer
models=/workspace/models
deps=/workspace/engines
mkdir -p "$root"
curl -fL --retry 3 -o "$root/UniMER-Test.zip" \
  https://huggingface.co/datasets/wanderkid/UniMER_Dataset/resolve/2343ddd963290469da36ca83e3a56c66e068add9/UniMER-Test.zip
docker build --target base --build-arg ENGINE=surya -t paradis-fixture-base \
  -f services/extraction/Containerfile services/extraction
uv pip install --python 3.12 --target "$deps/paddleocr" \
  'paddleocr[doc-parser]==3.8.0' paddlepaddle==3.3.1 tokenizers==0.22.2
uv pip install --python 3.12 --target "$deps/surya-ocr" surya-ocr==0.24.1
count=5
for engine in pp-structure paddleocr-vl surya
do
  pkg=paddleocr
  if [ "$engine" = surya ]; then pkg=surya-ocr; fi
  sh benchmarks/document/unimer.sh "$engine" "$deps/$pkg" "$models/$engine" "$root" "$count"
done
python3 benchmarks/document/unimer.py "$root/UniMER-Test.zip" "$root/runs" --count "$count" --pilot
```

Set count to zero for all available images. Increasing the count reuses
completed predictions. Start with a fresh runs directory if the models,
preprocessing or runtime change. A missing prediction stops scoring.
