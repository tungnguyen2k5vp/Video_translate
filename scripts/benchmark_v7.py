"""Local V7 regression/performance workload; no network or user database writes."""
import re
import argparse,json,sys,tempfile,threading,time,zipfile,subprocess
from pathlib import Path
from unittest.mock import patch
parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);parser.add_argument('--baseline',action='store_true');parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
if args.baseline:
 with tempfile.TemporaryDirectory() as directory:
  with zipfile.ZipFile(args.root/'benchmarks/v7/source-before.zip') as z:z.extractall(directory)
  subprocess.run([sys.executable,__file__,'--root',directory,'--output',str(args.output.resolve())],check=True)
 sys.exit()
sys.path.insert(0,str(args.root))
from app.storage import JobStorage
from app.jobs import JobManager
from app.translation_units import TranslationUnitBuilder,split_translation_to_cues
class Provider:
 name='contextual';model='deterministic-latency-fixture'
 def __init__(self):self.requests=0;self.units=0;self.active=0;self.peak=0;self.lock=threading.Lock()
 def translate_many(self,texts,*_):
  with self.lock:self.requests+=1;self.units+=len(texts);self.active+=1;self.peak=max(self.peak,self.active)
  time.sleep(.003)
  with self.lock:self.active-=1
  results=[]
  for text in texts:
   source=json.loads(text[len("[VSB_CONTEXT]"):])["text"] if text.startswith("[VSB_CONTEXT]") else text
   results.append('Translated sentence '+source)
  return results

with tempfile.TemporaryDirectory() as directory:
 storage=JobStorage(Path(directory)/'test.sqlite3');storage.initialize();manager=JobManager(storage)
 job=storage.create_job(signature='bench',video_id='fixture',video_url='https://example.com/fixture',source_language='en',target_language='vi',provider='contextual',auto_transcribe=False,quality_profile='balanced')
 for n in range(120):storage.upsert_cue(job['id'],n,n*2,2,f'Example sentence {n}.')
 provider=Provider();report={}
 with patch('app.jobs.get_translation_provider',return_value=provider):
  for label in ('cold','resume'):
   begin=time.perf_counter();before=provider.requests
   manager._translate(job['id'],storage.get_job(job['id']),storage.get_cues(job['id']),None,threading.Event(),time.monotonic())
   report[label]={'seconds':round(time.perf_counter()-begin,5),'requests':provider.requests-before,'completed':storage.count_translated_cues(job['id'])}
 report['peak_provider_concurrency']=provider.peak
 report['notes']='Deterministic mock provider; 3ms simulated per request. Not an ASR or production network speed claim.'
 manager.executor.shutdown(wait=True)
args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
