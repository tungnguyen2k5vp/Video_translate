import concurrent.futures,json,urllib.request
from pathlib import Path
out=Path('benchmarks/v7/research/repos');out.mkdir(parents=True,exist_ok=True)
repos={'Huanshere/VideoLingo':['core/step4_1_summarize.py','core/step4_2_translate.py','core/prompts.py'],'buxuku/SmartSub':[],'laubonghaudoi/subtitle-editor':[],'katspaugh/wavesurfer.js':['src/plugins/regions.ts'],'muxinc/media-chrome':['src/js/media-controller.ts'],'QuentinFuxa/WhisperLiveKit':['whisperlivekit/online_asr.py'],'SYSTRAN/faster-whisper':['faster_whisper/transcribe.py'],'yt-dlp/yt-dlp':['yt_dlp/YoutubeDL.py']}
def get(url):
 req=urllib.request.Request(url,headers={'User-Agent':'VietSub-Flow-local-research'})
 with urllib.request.urlopen(req,timeout=25) as r:return r.read(1300000).decode('utf-8','replace')
def task(item):
 repo,paths=item;folder=out/repo.split('/')[-1];folder.mkdir(exist_ok=True);report={'repo':repo,'files':[],'errors':[]}
 try:
  info=json.loads(get(f'https://api.github.com/repos/{repo}'));branch=info['default_branch'];report.update(branch=branch,license=info.get('license'),pushed_at=info.get('pushed_at'))
  tree=json.loads(get(f'https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1'));(folder/'tree.json').write_text(json.dumps(tree),encoding='utf-8')
  names=[x['path'] for x in tree.get('tree',[]) if x['type']=='blob']
  wanted=['README.md']+[n for n in names if n.upper() in ('LICENSE','LICENSE.MD','LICENSE.TXT')]+[n for n in paths if n in names]
  if repo.endswith('SmartSub'):wanted += [n for n in names if any(w in n.lower() for w in ('translate','proofread','whisper')) and n.endswith(('.ts','.js','.py'))][:4]
  if repo.endswith('subtitle-editor'):wanted += [n for n in names if any(w in n.lower() for w in ('history','undo','subtitle')) and n.endswith(('.ts','.tsx'))][:4]
  for n in wanted:
   try:
    content=get(f'https://raw.githubusercontent.com/{repo}/{branch}/{n}');dest=folder/n.replace('/','__');dest.write_text(content,encoding='utf-8');report['files'].append({'path':n,'url':f'https://github.com/{repo}/blob/{branch}/{n}','bytes':len(content.encode())})
   except Exception as e:report['errors'].append(n+': '+str(e))
 except Exception as e:report['errors'].append(str(e))
 (folder/'inventory.json').write_text(json.dumps(report,indent=2),encoding='utf-8');return repo,len(report['files']),report['errors']
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
 for result in pool.map(task,repos.items()):print(result,flush=True)
