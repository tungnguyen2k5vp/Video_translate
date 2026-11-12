import json, subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
out=Path('benchmarks/v7/research');out.mkdir(parents=True,exist_ok=True)
rea=Path('D:/ReactJS/Rea-HSK-Reference/scripts/rea.mjs')
urls=['https://opensubs.app/','https://subtitle-editor.org/','https://www.veed.io/tools/video-translator','https://www.descript.com/features','https://www.rask.ai/tools/video-translator']
with sync_playwright() as p:
 browser=p.chromium.launch(channel='msedge',headless=True,args=['--remote-debugging-port=9337'])
 page=browser.new_page(viewport={'width':1440,'height':1000})
 for i,url in enumerate(urls):
  record={'url':url,'actions':['navigate public URL','read rendered body','screenshot','REA passive inspection']}
  try:
   response=page.goto(url,wait_until='domcontentloaded',timeout=35000)
   page.wait_for_timeout(1500)
   record.update(status=response.status if response else None,final_url=page.url,title=page.title(),text=page.locator('body').inner_text(timeout=5000)[:26000])
   page.screenshot(path=str(out/f'web-{i}.png'),full_page=False)
   targets=subprocess.run(['node',str(rea),'list-browser-targets','http://127.0.0.1:9337','--format','json'],capture_output=True,text=True,encoding='utf-8',timeout=40)
   (out/f'targets-{i}.json').write_text(targets.stdout,encoding='utf-8')
   # Select the actual target ID from Chromium rather than guessing CLI output structure.
   import urllib.request
   with urllib.request.urlopen('http://127.0.0.1:9337/json/list') as f: ts=json.load(f)
   target=next(t for t in ts if t.get('url')==page.url and t['type']=='page')
   capture=subprocess.run(['node',str(rea),'inspect-web-page','http://127.0.0.1:9337',target['id'],'--include-accessibility-text','--observation-ms','500','--format','json'],capture_output=True,text=True,encoding='utf-8',timeout=45)
   (out/f'rea-{i}.json').write_text(capture.stdout,encoding='utf-8');record['rea_returncode']=capture.returncode
  except Exception as e:record['error']=str(e)
  (out/f'web-{i}.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
  print(i,record.get('status'),record.get('title'),record.get('error',''),flush=True)
 browser.close()
