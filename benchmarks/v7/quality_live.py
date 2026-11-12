import asyncio,json,sys,time,subprocess,os
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from app.translation import GoogleTranslatorProvider
from app.translation_units import TranslationUnitBuilder,split_translation_to_cues
samples=[('en',["I don't think","that's what he meant."]),('en',['Could you','give me a hand?']),('en',['The model costs','42 dollars.']),('zh',['我覺得','他不是這個意思。']),('zh',['這個模型的價格是','42美元。'])]
report={'scope':'Five self-authored public test sentences; Google public provider only. No keys or user media. Before=independent cue input; after=utterance input; not a human-scored quality guarantee.','samples':[]}
p=GoogleTranslatorProvider()
for language in ('en','zh'):
 selected=[s for lang,s in samples if lang==language];flat=[x for ss in selected for x in ss];rows=[{'cue_index':i,'start':i*2,'duration':2,'original_text':s} for i,s in enumerate(flat)]
 units=TranslationUnitBuilder().build(rows)
 try:
  begin=time.perf_counter();before=p.translate_many(flat,language,'vi');before_s=time.perf_counter()-begin
  begin=time.perf_counter();after=p.translate_many([u.source_text for u in units],language,'vi');after_s=time.perf_counter()-begin
  report['samples'].append({'language':language,'source_cues':flat,'before_cue_translations':before,'after_utterance_translations':after,'before_seconds':before_s,'after_seconds':after_s,'units':[u.source_text for u in units]})
 except Exception as e:report['samples'].append({'language':language,'error':str(e)})
Path('benchmarks/v7/translation-quality-live.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=True))
