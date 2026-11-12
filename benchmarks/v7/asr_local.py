import json,sys,time,re,statistics,threading
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
import os
os.environ['WHISPER_CPU_THREADS']='4';os.environ['WHISPER_DEVICE']='cpu';os.environ['WHISPER_COMPUTE_TYPE']='int8'
from app.transcription import WhisperYoutubeTranscriber
from faster_whisper import BatchedInferencePipeline
import psutil
ref='I do not think that is what he meant. The new model costs forty two dollars. Could you give me a hand?'
def normalize(s):return re.sub(r'[^a-z0-9 ]','',s.lower().replace('forty two','42')).split()
def wer(a,b):
 old=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  new=[i]
  for j,y in enumerate(b,1):new.append(min(new[-1]+1,old[j]+1,old[j-1]+(x!=y)))
  old=new
 return old[-1]/max(1,len(a))
model=WhisperYoutubeTranscriber()._get_model();report={'fixture':'Windows SAPI Microsoft David; self-authored English; synthetic clean audio only','reference':ref,'chinese':'not measured: no installed Mandarin TTS; Edge TTS returned HTTP 403','trials':[]}
for size in (1,4):
 for n in range(3):
  engine=model if size==1 else BatchedInferencePipeline(model)
  opts={'language':'en','beam_size':1,'vad_filter':True,'word_timestamps':True}
  if size>1:opts['batch_size']=size
  start=time.perf_counter();segments,info=engine.transcribe('benchmarks/v7/audio/en.wav',**opts);rows=list(segments);elapsed=time.perf_counter()-start;text=' '.join(x.text for x in rows)
  report['trials'].append({'batch':size,'trial':n,'wall_seconds':round(elapsed,4),'audio_seconds':info.duration,'hypothesis':text,'wer':wer(normalize(ref),normalize(text)),'rss_mib':round(psutil.Process().memory_info().rss/1048576,2),'segments':len(rows),'word_timestamps_valid':all(w.start<=w.end for x in rows for w in (x.words or []))})
report['median_seconds']={str(size):statistics.median(r['wall_seconds'] for r in report['trials'] if r['batch']==size) for size in (1,4)}
Path('benchmarks/v7/asr-real.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report))
