"""Run from the project root: .venv/Scripts/python scripts/check_translation_local.py."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.translation_auto import AutoTranslatorProvider, LocalTranslatorProvider, valid_translation

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    provider = LocalTranslatorProvider()
    for language, texts in [
        ("zh", ["我覺得這個陣容很強，但是現在不要花錢，先存到50金幣。", "這件裝備給他就好了。", "下一局我們再試一次。"]),
        ("en", ["I do not think that is what he meant. The new model costs $42.", "Use ZXQ000QXZ and buy 2 items for $42.", "This team needs more damage."]),
    ]:
        started = time.monotonic()
        result = provider.translate_many(texts, language)
        print(json.dumps({"language": language, "seconds": round(time.monotonic() - started, 3), "device": provider._device, "source": texts, "translated": result}, ensure_ascii=False))
        assert len(result) == len(texts) and all(valid_translation(source, value) for source, value in zip(texts, result))
    result = AutoTranslatorProvider(realtime=True).translate_many(['[VSB_CONTEXT]' + json.dumps({"text": "先存到50金幣。", "before": "", "after": ""}, ensure_ascii=False)], "zh")
    assert result[0] and result.provenance[0]["provider"]
    print(json.dumps({"auto": result, "provenance": result.provenance}, ensure_ascii=False))
