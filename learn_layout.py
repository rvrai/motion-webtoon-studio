"""Tiny supervised editorial shot calibration, not image/LLM training.
Fit per-event camera-label counts from lawful, explicitly annotated local pairs.
Only two or more unanimous observations may override a proposed shot. Abstain otherwise.
"""
from __future__ import annotations
import argparse, json, hashlib
from collections import Counter, defaultdict
from pathlib import Path
from studio import canonical, atomic, sha_file

CAMERAS={'wide','medium','close'}
def event_type(text):
    t=text.casefold()
    if any(x in t for x in ('cross','runs','run to','jump','flee','chase','leaps','walk across','rushes','दौड़','पार','कूद')):return 'action'
    if any(x in t for x in ('portrait','introducing','identity','introduce','पहचान')):return 'portrait'
    if any(x in t for x in ('builds','building','carpenter','brick','बनाता')):return 'work'
    if any(x in t for x in ('says','asks','replies','said','speaks','बोला','पूछा',':')):return 'dialogue'
    return 'other'

def fit(samples):
    counts=defaultdict(Counter)
    if not 1<=len(samples)<=10000:raise ValueError('Annotation count outside allowed range')
    for r in samples:
        if r.get('camera') not in CAMERAS or not isinstance(r.get('event'),str):raise ValueError('Invalid training label')
        counts[r['event']][r['camera']]+=1
    return {'model_type':'event-camera-frequency-v1','sample_count':len(samples),'counts':{k:dict(v) for k,v in sorted(counts.items())},'min_unanimous_evidence':2}

def learned_camera(model,event):
    counts=model['counts'].get(event,{})
    if not isinstance(counts,dict) or len(counts)!=1:return None
    camera,count=next(iter(counts.items()));return camera if camera in CAMERAS and isinstance(count,int) and count>=2 else None

def apply_feedback(model,beats,panels):
    if len(beats)!=len(panels):raise ValueError('Feedback requires aligned beats')
    out=[];changes=[]
    for b,p in zip(beats,panels):
        q=dict(p);event=event_type(b['text']);camera=learned_camera(model,event)
        if camera and p['camera']!=camera:
            q['camera']=camera;changes.append({'beat':p['beat'],'event':event,'old_camera':p['camera'],'new_camera':camera,'evidence_count':model['counts'][event][camera]})
        out.append(q)
    return out,changes

def actual_pd_annotations(root):
    from PIL import Image,ImageStat
    root=Path(root);manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    # Independently visually reviewed original 5 historical illustrations, 2026-12-29.
    tags={'max_identity_0-01.jpg':('portrait','close','Two head-and-shoulder identity anchors, side-by-side.'),'max_tailor_3-01.jpg':('portrait','close','Böck head/shoulders, fixed hat and glasses dominate frame.'),'max_emerge_3-05.jpg':('action','wide','Full-body tailor, bridge/bushes and two boys, broad spatial/action context.'),'max_land_3-09.jpg':('action','wide','Full body and birds flying across open spatial context.'),'three_pigs_plate3.jpg':('work','medium','Pig torso, arms, bricks, wall and ladder; work context visible.')}
    records=[]
    for entry in manifest['items']:
        f=entry['file']
        if f not in tags:continue
        p=root/f
        if sha_file(p)!=entry['sha256']:raise ValueError('PD provenance hash mismatch: '+f)
        event,camera,reason=tags[f]
        with Image.open(p) as im:
            im.load();w,h=im.size;stat=ImageStat.Stat(im.convert('L'))
            records.append({'source_file':f,'source_url':entry['url'],'sha256':entry['sha256'],'credit':entry['credit'],'event':event,'camera':camera,'annotation':reason,'width':w,'height':h,'aspect_ratio':round(w/h,4),'mean_luminance':round(stat.mean[0],3)})
    if len(records)!=5:raise ValueError('Expected 5 verified historical visual annotations')
    return records

def evaluate(model,records):
    covered=correct=0
    for r in records:
        pred=learned_camera(model,r['event'])
        if pred is not None:covered+=1;correct+=pred==r['camera']
    return {'covered':covered,'correct_among_covered':correct,'total':len(records)}

def train_pd(root,output):
    records=actual_pd_annotations(root);model=fit(records);model['sample_hashes']=[r['sha256'] for r in records]
    model['training_metrics']=evaluate(model,records)
    loo=[]
    for i,r in enumerate(records):
        m=fit(records[:i]+records[i+1:]);p=learned_camera(m,r['event']);loo.append({'held_out':r['source_file'],'expected':r['camera'],'prediction':p,'abstained':p is None})
    report={'purpose':'Small visual design-rule calibration on five historically verified examples; not image model or broad performance proof.','annotations':records,'model':model,'leave_one_out':loo,'loo_coverage':sum(not r['abstained'] for r in loo)}
    atomic(Path(output),canonical(report));return report

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--pd-root',required=True);p.add_argument('--output',required=True);a=p.parse_args();r=train_pd(a.pd_root,a.output);print(json.dumps({'samples':len(r['annotations']),'training_metrics':r['model']['training_metrics'],'loo_coverage':r['loo_coverage']},indent=2))
if __name__=='__main__':main()
