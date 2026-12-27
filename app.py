import os, uuid, json, re, threading, subprocess, shutil
from pathlib import Path
from typing import Dict, Any
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl
import yt_dlp

BASE = Path(__file__).parent
OUT = Path(os.getenv('OUTPUT_DIR', BASE / 'output')); OUT.mkdir(exist_ok=True, parents=True)
JOBS: Dict[str, Dict[str, Any]] = {}
app = FastAPI(title='ClipForge AI')
app.mount('/static', StaticFiles(directory=BASE/'static'), name='static')

class JobRequest(BaseModel):
    url: str
    clips: int = 3
    duration: int = 45

@app.get('/', response_class=HTMLResponse)
def home():
    return (BASE/'templates'/'index.html').read_text(encoding='utf-8')

@app.post('/api/jobs')
def create_job(req: JobRequest, bg: BackgroundTasks):
    if not re.match(r'^https?://', req.url.strip()): raise HTTPException(400, 'Valid video URL required')
    if not 1 <= req.clips <= 8: raise HTTPException(400, 'Choose 1 to 8 clips')
    if not 20 <= req.duration <= 90: raise HTTPException(400, 'Clip duration must be 20–90 seconds')
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {'status':'queued','progress':0,'message':'Queue mein hai...','clips':[],'error':None}
    bg.add_task(process_job, jid, req.url.strip(), req.clips, req.duration)
    return {'id':jid}

@app.get('/api/jobs/{jid}')
def job_status(jid: str):
    if jid not in JOBS: raise HTTPException(404, 'Job not found')
    return JOBS[jid]

@app.get('/download/{filename}')
def download(filename: str):
    p = (OUT/filename).resolve()
    if p.parent != OUT.resolve() or not p.is_file(): raise HTTPException(404, 'File not found')
    return FileResponse(p, filename=p.name, media_type='video/mp4')

def run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode: raise RuntimeError((p.stderr or p.stdout)[-2500:])

def score_text(text: str) -> int:
    t=text.lower(); score=0
    terms=['wait','what','why','how','secret','crazy','insane','never','impossible','biggest','worst','best','mistake','challenge','surprise','shocked','million','destroy','win','lose','fail','finally','but then','the truth','you won’t believe','i can’t believe']
    score += sum(3 for w in terms if w in t)
    score += min(len(re.findall(r'[!?]', text)), 5)
    score += 2 if re.search(r'\b(but|however|until|then|because)\b', t) else 0
    return score

def make_srt(segments, start, end, path):
    lines=[]; n=1
    for s in segments:
        a=max(float(s.start), start); b=min(float(s.end), end)
        txt=re.sub(r'\s+',' ',s.text.strip())
        if b<=a or not txt: continue
        def ts(x):
            ms=int(x*1000); h=ms//3600000; ms%=3600000; m=ms//60000; ms%=60000; sec=ms//1000; ms%=1000
            return f'{h:02}:{m:02}:{sec:02},{ms:03}'
        lines += [str(n), f'{ts(a-start)} --> {ts(b-start)}', txt, '']; n+=1
    Path(path).write_text('\n'.join(lines), encoding='utf-8')

def process_job(jid, url, nclips, clipdur):
    work=OUT/jid; work.mkdir(exist_ok=True)
    def update(p,msg): JOBS[jid].update(progress=p,message=msg,status='processing')
    try:
        update(5,'Video download ho rahi hai...')
        src=work/'source.mp4'
        opts={'outtmpl':str(work/'source.%(ext)s'),'format':'best[height<=1080][ext=mp4]/best[height<=1080]/best','merge_output_format':'mp4','noplaylist':True,'quiet':True,'no_warnings':True}
        with yt_dlp.YoutubeDL(opts) as ydl: info=ydl.extract_info(url, download=True)
        candidates=list(work.glob('source.*'))
        candidates=[p for p in candidates if p.suffix.lower() in ['.mp4','.mkv','.webm','.mov']]
        if not candidates: raise RuntimeError('Video download nahi hui. Link public/accessible hona chahiye.')
        src=candidates[0]
        update(35,'Audio aur transcript analyze ho raha hai...')
        wav=work/'audio.wav'
        run(['ffmpeg','-y','-i',str(src),'-vn','-ac','1','-ar','16000',str(wav)])
        from faster_whisper import WhisperModel
        model=WhisperModel(os.getenv('WHISPER_MODEL','base'), device='cpu', compute_type='int8')
        segments, meta=model.transcribe(str(wav), vad_filter=True, word_timestamps=False)
        segments=list(segments)
        if not segments: raise RuntimeError('Speech detect nahi hui. Is video mein clear speech zaroori hai.')
        update(55,'Interesting moments select ho rahe hain...')
        dur=float(info.get('duration') or 0)
        if not dur:
            probe=subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(src)],text=True); dur=float(probe.strip())
        # Score transcript windows, then choose non-overlapping moments.
        step=10; windows=[]
        for start in range(0,max(1,int(dur-clipdur)+1),step):
            end=min(start+clipdur,dur)
            text=' '.join(s.text for s in segments if float(s.end)>start and float(s.start)<end)
            if text.strip(): windows.append((score_text(text),start,end,text))
        if not windows: windows=[(0,0,min(clipdur,dur),'')]
        windows.sort(key=lambda x:x[0], reverse=True)
        chosen=[]
        for w in windows:
            if all(abs(w[1]-c[1]) >= clipdur*0.65 for c in chosen): chosen.append(w)
            if len(chosen)>=nclips: break
        chosen.sort(key=lambda x:x[1]); results=[]
        for i,(_,start,end,_) in enumerate(chosen,1):
            update(60+int(35*i/max(1,len(chosen))),f'Clip {i}/{len(chosen)} ban rahi hai...')
            srt=work/f'{i}.srt'; make_srt(segments,start,end,srt)
            outname=f'{jid}_clip_{i}.mp4'; out=OUT/outname
            # 9:16 center crop, animated-style bold outlined captions, burn subtitles.
            vf=f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,subtitles='{str(srt).replace(chr(92),'/').replace(':','\\:')}'"
            run(['ffmpeg','-y','-ss',str(start),'-i',str(src),'-t',str(end-start),'-vf',vf,'-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac','-b:a','128k','-movflags','+faststart',str(out)])
            results.append({'name':outname,'url':f'/download/{outname}','start':round(start),'duration':round(end-start)})
        JOBS[jid].update(status='done',progress=100,message='Clips tayyar hain!',clips=results)
    except Exception as e:
        JOBS[jid].update(status='error',message='Processing fail ho gayi',error=str(e)[-1800:])

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=int(os.getenv('PORT',8000)))
