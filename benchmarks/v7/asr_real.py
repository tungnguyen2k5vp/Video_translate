import asyncio,json,sys,time,os
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
# Use the installed model and two self-authored synthetic samples only.
os.environ['WHISPER_CPU_THREADS']='4';os.environ['WHISPER_DEVICE']='cpu';os.environ['WHISPER_COMPUTE_TYPE']='int8'
from app.transcription import WhisperYoutubeTranscriber
from faster_whisper import BatchedInferencePipeline
import edge_tts
out=Path('benchmarks/v7/audio');out.mkdir(exist_ok=True)
samples=[('en','en-US-AriaNeural',"I don't think that's what he meant. The new model costs forty two dollars. Could you give me a hand?"),('zh','zh-TW-HsiaoChenNeural','我覺得他不是這個意思。這個模型的價格是四十二美元。請幫我看一下。')]
async def generate():
 for lang,voice,text in samples:
  file=out/f'{lang}.mp3'
  if not file.exists():await asyncio.wait_for(edge_tts.Communicate(text,voice=voice).save(str(file)),timeout=35)
report={'synthetic':True,'samples':[]}
try:
 asyncio.run(generate());model=WhisperYoutubeTranscriber()._get_model()
 for lang,voice,text in samples:
  for size in (1,4):
   begin=time.perf_counter();engine=model if size==1 else BatchedInferencePipeline(model)
   options={'language':lang,'beam_size':1,'vad_filter':True,'word_timestamps':True}
   if size>1:options['batch_size']=size
   segments,info=engine.transcribe(str(out/f'{lang}.mp3'),**options);items=list(segments)
   report['samples'].append({'language':lang,'batch_size':size,'reference':text,'hypothesis':' '.join(s.text.strip() for s in items),'seconds':round(time.perf_counter()-begin,4),'audio_seconds':info.duration,'segments':len(items)})
except Exception as e:report['error']={'type':type(e).__name__,'status':getattr(e,'status',None)}
Path('benchmarks/v7/asr-real.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=True))
