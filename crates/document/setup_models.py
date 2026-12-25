"""Explicit online preparation for offline extraction. Requires huggingface_hub."""

import argparse
from pathlib import Path

from huggingface_hub import snapshot_download

MODELS = {
    "PP-LCNet_x1_0_textline_ori": "cd237a44b0e359d4fe38310a416203cf7403faa5",
    "PP-DocBlockLayout": "f270657da59d956ab69ffc2c4722fe1f557bf17b",
    "PP-DocLayout_plus-L": "aa52b8528c84f9b1a34ac3a88fe0e576edb9d11d",
    "PP-FormulaNet_plus-L": "0809597a77f735bfb35354edb632f2e6dff606f3",
    "PP-LCNet_x1_0_doc_ori": "d3b95a6dff5fe8a94f2748e12b61cb26818a0df8",
    "PP-LCNet_x1_0_table_cls": "2fa6323e7dab88fa883081db1460995f46af2922",
    "PP-OCRv5_mobile_det": "0d63e78e2b680928f6b1747d76a08db6e645efb7",
    "PP-OCRv5_mobile_rec": "682f20538d8c086cb2128e5cfac775e6c4904e85",
    "RT-DETR-L_wired_table_cell_det": "e2bd53c06b3a815d86acbf5c6779dada58819cfe",
    "RT-DETR-L_wireless_table_cell_det": "25ca86356a601c877476bb0dcc5fd09153d9d64d",
    "SLANeXt_wired": "763069fcda6a065f2171753205a32bf899a88d15",
    "SLANet_plus": "bae6e5f8c3c4e7da0c0b7639fdf3228fe76184e2",
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("directory", type=Path)
parser.add_argument(
    "--formula-small",
    action="store_true",
    help="fetch only the small formula benchmark model",
)
parser.add_argument("--structure", action="store_true")
parser.add_argument(
    "--probes", action="store_true", help="also fetch chart and VL benchmark models"
)
args = parser.parse_args()
selected = {
    name: revision
    for name, revision in MODELS.items()
    if args.structure or name.startswith("PP-OCRv5_mobile")
}
if args.formula_small:
    if args.structure or args.probes:
        parser.error("--formula-small is a standalone download")
    selected = {"PP-FormulaNet_plus-S": "3d46f557e3a1752f4bf81202395af3b5ecfadfd2"}
if args.probes:
    selected.update(
        {
            "PP-Chart2Table_safetensors": "13f9fa591480881e8eba90080dee5f82020007b2",
            "PaddleOCR-VL-1.8": "7ce6ff8e4aac449e61f6086641912161b09216ae",
            "PP-DocLayoutV4": "d77d29861881a39d6ca2585a586c34d8e0caffb1",
        }
    )
for model, revision in selected.items():
    snapshot_download(
        "PaddlePaddle/" + model,
        revision=revision,
        local_dir=args.directory / model,
        ignore_patterns=["README.md", ".gitattributes", "*.py"],
    )
