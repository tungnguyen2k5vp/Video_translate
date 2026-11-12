"""Install only the 643 MB data model; uses dependencies already present for ASR."""
from pathlib import Path
from huggingface_hub import snapshot_download

if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / ".models/nllb-600m-int8"
    snapshot_download(
        "JustFrederik/nllb-200-distilled-600M-ct2-int8",
        revision="302d78f00e6fdb50a1064059df7c392b735e9d05",
        local_dir=target,
        allow_patterns=["model.bin", "config.json", "shared_vocabulary.txt", "tokenizer.json", "README.md"],
        max_workers=2,
    )
    print(f"Ready: {target} (NLLB license: CC-BY-NC-4.0; personal/research use)")
