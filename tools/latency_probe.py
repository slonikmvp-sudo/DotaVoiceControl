"""Paced PCM replay; measure wall-clock delivery relative to annotated source end."""
import argparse, audioop, json, random, sys, time, wave
from array import array
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dvc.speech import NativeVosk
from dvc.platform_win import memory_mb

def fixture(name):
    with wave.open(str(ROOT/'tests/fixtures'/f'{name}.wav')) as f:
        return f.readframes(f.getnframes())
def endpoint(pcm):
    return max((i+320 for i in range(0,len(pcm),320) if audioop.rms(pcm[i:i+320],2)>180),default=0)/32000
def run(mode, sensitivity=65, noise=True):
    rng=random.Random(47)
    ru=fixture('ru')
    noisy=audioop.add(ru,array('h',(rng.randint(-350,350) for _ in range(len(ru)//2))).tobytes(),2)
    short=fixture('ulta')
    pair=ru[:int((endpoint(ru)+.32)*16000)*2]
    cases=[('ru','защита',ru),('ru','ульта',short),('ru','шум + защита',noisy),('en','one zero zero zero one',fixture('en')),('ru','тишина',bytes(48000)),('ru','щелчки',(bytes(3000)+b'\xff\x5f')*14),('ru','две разные',pair+short),('ru','повтор',pair+ru)]
    results=[]
    for language,name,data in cases:
        model=NativeVosk(language)
        words=['защита','щит','ульта','хук','крюк','гниль','вонь','кушать','курьер','атака','стой','сожрать','телепорт','герой','вонючка','зацепи','one zero zero zero one']
        model.grammar(words)
        if mode!='baseline':
            from dvc.endpoint import SpeechSegmenter
            segment=SpeechSegmenter(model,mode)
        end=endpoint(ru) if name == "шум + защита" else endpoint(data)
        step=1280 if mode=='baseline' else 640
        start=time.monotonic()
        cpu_start=time.process_time()
        events=[]
        for i in range(0,len(data)+32000,step):
            chunk=(data[i:i+step]+bytes(step))[:step]
            time.sleep(max(0,start+(i+step)/32000-time.monotonic()))
            res=model.accept(chunk) if mode=='baseline' else segment.feed(chunk, start+i/32000, sensitivity, noise)
            if res and res.get('text'):
                now=time.monotonic()
                events.append([res['text'],round((now-start)*1000),round(min(w['conf'] for w in res['result']),2)])
        results.append(dict(case=name,end_ms=round(end*1000),events=events,
                            cpu_ms=round((time.process_time()-cpu_start)*1000,1),
                            rss_mib=round(memory_mb(),1)))
        model.close()
    return results
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['baseline','fast','balanced','precise'])
    parser.add_argument('--sensitivity', type=int, choices=range(101), default=65, metavar="0..100")
    parser.add_argument('--noise', action=argparse.BooleanOptionalAction, default=True)
    args=parser.parse_args()
    print(json.dumps(run(args.mode, args.sensitivity, args.noise),ensure_ascii=False,indent=2))
