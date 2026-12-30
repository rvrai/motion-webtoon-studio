"""Real local storyboard + procedural ink-and-color rendering. Not generative diffusion.
Uses Pillow if already installed; does not install, fetch, or contact any service by default.
"""
from __future__ import annotations
import argparse, base64, io, json, math, re, hashlib, sys, time, shutil, random, uuid
from pathlib import Path
from urllib.parse import urlsplit
from flux_upstream import MODEL_ID,REVISION
from studio import MAX_PAGES, utf8_console, Studio, atomic, canonical, sha, request_local_json, memory_available_gb, ac_connected, validate_worker_url

W,H=720,900
HEX=re.compile(r'#[0-9a-fA-F]{6}')
MAX_CAST=1000
CID=re.compile(r'[a-z][a-z0-9_-]{0,29}')
SCENES=('garden','bridge','forest','room','market','night')
CAMERAS=('wide','medium','close')


def pillow():
    try:from PIL import Image,ImageDraw,ImageColor,ImageFilter
    except ImportError:raise ValueError('Local procedural/image decode mode requires an already-authorized Pillow installation (no auto install)')
    return Image,ImageDraw,ImageColor,ImageFilter

def png_bytes(im):
    b=io.BytesIO();im.save(b,format='PNG',compress_level=5);return b.getvalue()

def rgb(value):
    if not isinstance(value,str) or not HEX.fullmatch(value):raise ValueError('Identity colors must be #RRGGBB')
    return tuple(int(value[i:i+2],16) for i in (1,3,5))

def mix(c,d,x):return tuple(round(a*(1-x)+b*x) for a,b in zip(c,d))

def character_sprite(spec,view='front'):
    """Original composited ink-and-color sprite. Identity geometry remains fixed."""
    Image,Draw,_,_=pillow();im=Image.new('RGBA',(480,700));d=Draw.Draw(im)
    hair,skin,cloth,acc=[rgb(spec[k]) for k in ('hair','skin','clothing','accessory')];ink=(29,26,39,255);dark=mix(cloth,(24,24,42),.58);shade=mix(skin,(72,41,52),.28);highlight=mix(cloth,(255,255,255),.35)
    # Shoes, trousers and hands over a full silhouette; line weights and shadows give depth.
    d.rounded_rectangle((128,485,232,660),24,fill=dark,outline=ink,width=6);d.rounded_rectangle((248,485,352,660),24,fill=dark,outline=ink,width=6)
    d.rounded_rectangle((107,640,232,681),18,fill=(50,45,65),outline=ink,width=6);d.rounded_rectangle((248,640,373,681),18,fill=(50,45,65),outline=ink,width=6)
    d.polygon([(130,278),(83,310),(54,461),(89,488),(131,448),(144,374)],fill=cloth,outline=ink,width=6);d.polygon([(350,278),(397,310),(426,461),(391,488),(349,448),(336,374)],fill=cloth,outline=ink,width=6)
    d.ellipse((61,451,99,501),fill=skin,outline=ink,width=5);d.ellipse((381,451,419,501),fill=skin,outline=ink,width=5)
    d.rounded_rectangle((124,267,356,510),43,fill=cloth,outline=ink,width=7);d.polygon([(142,299),(184,275),(226,377),(180,490),(137,480)],fill=highlight);d.polygon([(335,320),(292,380),(308,501),(351,488)],fill=dark);d.line((240,320,240,503),fill=ink,width=5)
    d.polygon([(185,273),(240,324),(295,273),(277,260),(240,287),(203,260)],fill=(245,232,213),outline=ink,width=4)
    d.rounded_rectangle((226,235,255,288),9,fill=skin,outline=ink,width=4)
    d.polygon([(178,274),(134,247),(125,264),(205,320),(218,296)],fill=acc,outline=ink,width=4);d.polygon([(205,299),(171,368),(193,375),(229,311)],fill=acc,outline=ink,width=3)
    # Hair silhouette, ears, face shadow and stylized inked eyes.
    d.ellipse((114,43,367,281),fill=hair,outline=ink,width=7)
    d.ellipse((115,153,155,205),fill=skin,outline=ink,width=4);d.ellipse((325,153,365,205),fill=skin,outline=ink,width=4)
    if view=='back':
        d.rounded_rectangle((145,75,335,255),48,fill=hair,outline=ink,width=4)
        for k in range(5):d.arc((158+k*11,85,310+k*4,252),95,235,fill=mix(hair,(242,205,200),.2),width=3)
    else:
        d.rounded_rectangle((143,97,337,256),61,fill=skin,outline=ink,width=5)
        d.polygon([(320,149),(332,170),(329,219),(303,244),(268,248),(307,222)],fill=shade)
        d.polygon([(137,115),(152,70),(204,46),(280,55),(333,80),(348,131),(309,117),(286,89),(255,122),(225,95),(177,142),(169,106),(146,155)],fill=hair,outline=ink,width=5)
        for x in (160,190,220,250,280):d.line([(x,90),(x+18,73),(x+43,76)],fill=mix(hair,(246,199,177),.25),width=3)
        eyes=(209,271) if view=='front' else (266,)
        for x in eyes:
            d.arc((x-22,147,x+22,170),185,355,fill=ink,width=5);d.ellipse((x-11,158,x+11,184),fill=(252,249,237),outline=ink,width=2);d.ellipse((x-5,160,x+7,182),fill=(42,59,71));d.ellipse((x-2,162,x+3,167),fill='white')
            d.line((x-20,142,x+19,141),fill=hair,width=4)
        if view=='side':d.line([(310,167),(329,185),(311,192)],fill=shade,width=4)
        else:d.line([(241,174),(232,193),(245,195)],fill=shade,width=3)
        d.arc((222,205,263,223),8,170,fill=(97,45,57),width=3)
        d.line((164,203,182,207),fill=mix(skin,(209,91,110),.45),width=3)
    return im

def validate_identity_spec(spec):
    if not isinstance(spec,dict) or not isinstance(spec.get('characters'),dict) or not 1<=len(spec['characters'])<=MAX_CAST:raise ValueError(f'Provide 1–{MAX_CAST} explicitly defined characters')
    for cid,c in spec['characters'].items():
        if not isinstance(cid,str) or not CID.fullmatch(cid) or not isinstance(c,dict) or not isinstance(c.get('name'),str) or not 1<=len(c['name'])<=50:raise ValueError('Invalid stable character ID/name')
        for k in ('hair','skin','clothing','accessory'):rgb(c.get(k))
        if not isinstance(c.get('appearance',''),str) or len(c.get('appearance',''))>300:raise ValueError('Appearance is at most 300 characters')
    names=[c['name'].casefold() for c in spec['characters'].values()]
    if len(names)!=len(set(names)):raise ValueError('Character names must be unique')

def distinct_names(new,taken):
    """Give a newcomer who shares a name a number at the end, so two people are never confused."""
    used={n.casefold() for n in taken};out={}
    for cid,c in new.items():
        name=c['name'];n=1
        while name.casefold() in used:n+=1;name=f"{c['name'][:46]} {n}"
        used.add(name.casefold());out[cid]={**c,'name':name}
    return out

def supplied_views(spec,folder):
    """Load <id>-front/side/back.png art; every view must exist before anything is written."""
    Image,_,_,_=pillow();art={}
    for cid in spec['characters']:
        for view in ('front','side','back'):
            path=Path(folder)/f'{cid}-{view}.png'
            if not path.is_file():raise ValueError(f'Missing character art: {path.name}')
            with Image.open(path) as im:
                if im.width>4096 or im.height>4096:raise ValueError(f'Character art too large: {path.name}')
                art[cid,view]=png_bytes(im.convert('RGB'))
    return art

def create_identity(s,spec,art_folder=None):
    validate_identity_spec(spec);art=supplied_views(spec,art_folder) if art_folder else None
    if s.meta('identity_digest'):raise ValueError('Identity already locked; use a fresh project for identity revision')
    out={'characters':identity_entries(s,spec,art)};atomic(s.root/'assets'/'identity.json',canonical(out));return out

def identity_entries(s,spec,art):
    root=s.root;out={}
    for cid,c in spec['characters'].items():
        views={}
        for view in ('front','side','back'):
            data=art[cid,view] if art else png_bytes(character_sprite(c,view));name=f'assets/identity/{cid}-{view}.png';atomic(root/name,data);views[view]={'file':name,'sha256':sha(data)}
        out[cid]={**c,'version':'v1','identity':{'style':'supplied-art' if art else 'original-procedural-ink','geometry':'supplied' if art else 'locked 480x700 v1'},**views}
    return out

def extend_identity(s,spec,art_folder):
    """Add new characters to a locked cast. Existing designs are carried over byte for byte."""
    path=s.root/'assets'/'identity.json';previous=s.root/'assets'/'identity-previous.json';digest=s.meta('identity_digest')
    if digest and previous.exists():
        # An earlier addition stopped before its lock was recorded: go back to the approved cast.
        old=previous.read_bytes()
        if sha(old)==digest:atomic(path,old)
        previous.unlink()
    data=identity(s);validate_identity_spec(spec)
    clash=set(spec['characters'])&set(data['characters'])
    if clash:raise ValueError('Already approved and cannot be redesigned: '+', '.join(sorted(clash)))
    validate_identity_spec({'characters':{**data['characters'],**spec['characters']}})
    art=supplied_views(spec,art_folder);out={'characters':{**data['characters'],**identity_entries(s,spec,art)}}
    atomic(previous,canonical(data));atomic(path,canonical(out));s.setmeta('identity_digest',sha(canonical(out)));previous.unlink();return out

def identity(s,locked=True):
    data=json.loads((s.root/'assets'/'identity.json').read_text(encoding='utf-8'));validate_identity_spec(data)
    if locked and s.meta('identity_digest')!=sha(canonical(data)):raise ValueError('Character identity not locked or changed; deliberate review required')
    for char in data['characters'].values():
        for view in ('front','side','back'):s._asset(char[view])
    return data

def lock_identity(s):
    data=identity(s,locked=False);d=sha(canonical(data));old=s.meta('identity_digest')
    if old and old!=d:raise ValueError('Existing identity lock cannot be silently changed')
    s.setmeta('identity_digest',d);return d

def mentions(text,phrase):
    """Whole-word match. \\b is unsuitable: Python does not treat Devanagari vowel signs as word characters."""
    text,phrase=text.casefold(),phrase.casefold()
    if not phrase.isascii():return phrase in text
    return re.search(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',text) is not None

def unwrap(body,names):
    """Undo hard line wrapping without crossing sentence ends, speaker labels or scene breaks."""
    out=[];last_length=0
    for line in [x.strip() for x in body.splitlines()]:
        if not line:out.append('');continue
        prev=out[-1] if out else ''
        labelled=':' in line and line.split(':',1)[0].strip().casefold() in names
        wrapped=prev and last_length>=55 or line[0].islower()
        if prev and not labelled and wrapped and any(c.isalnum() for c in prev) and any(c.isalnum() for c in line) and prev[-1] not in '.!?…।:"”’\'':out[-1]=prev+' '+line
        else:out.append(line)
        last_length=len(line)
    return [x for x in out if x]

SPEECH_VERBS=r'(?:said|says|asked|asks|replied|replies|answered|answers|shouted|shouts|yelled|yells|cried|cries|whispered|whispers|murmured|murmurs|muttered|mutters|called|calls|screamed|screams|growled|growls|snapped|snaps|sighed|sighs|added|adds|continued|continues)'

def quoted_parts(text,names):
    """Split a paragraph into (speaker, text) when exactly one cast member is named as speaking
    right beside a quote. Anything ambiguous returns None and stays verbatim narration."""
    parts=re.split(r'"([^"]*)"|“([^“”]*)”',text)
    narration=parts[0::3];speech=[a if a is not None else b for a,b in zip(parts[1::3],parts[2::3])]
    if not speech or any(q in n for n in narration for q in '"“”'):return None
    found=set()
    for name,cid in names.items():
        n=re.escape(name);after=rf'(?i)^\s*(?:{n}\s+(?:\w+ly\s+)?{SPEECH_VERBS}|{SPEECH_VERBS}\s+{n})(?!\w)';before=rf'(?i)(?<!\w){n}\s+(?:\w+ly\s+)?{SPEECH_VERBS}(?:\s+\w+){{0,3}}\s*[,:]\s*$'
        if any(re.search(after,x) for x in narration[1:]) or any(re.search(before,x) for x in narration[:-1]):found.add(cid)
    if len(found)!=1:return None
    speaker=found.pop();out=[('narrator',narration[0].strip())]
    for said,rest in zip(speech,narration[1:]):out+=[(speaker,said.strip()),('narrator',rest.strip())]
    return [(who,x) for who,x in out if x]

def source_beats(body,characters):
    names={v['name'].casefold():k for k,v in characters.items()};beats=[]
    # Preserve text, speaker identity, and sequence; no invented dialogue.
    for line in unwrap(body,names):
        speaker='narrator';text=line
        if ':' in line:
            label,rest=line.split(':',1)
            if label.strip().casefold() in names:speaker=names[label.strip().casefold()];text=rest.strip()
        if speaker!='narrator' and len(text)>1 and (text[0],text[-1]) in [('"','"'),('“','”'),("'","'")]:text=text[1:-1]
        spoken=re.fullmatch(r'"([^"]+)"|“([^“”]+)”',text) if speaker=='narrator' else None
        nested=re.fullmatch(r'"([^"]+\s"\w.*)"',text) if speaker=='narrator' and not spoken else None # a quotation inside one speech
        if nested:speaker='voice';text=nested[1].strip()
        if spoken:speaker='voice';text=(spoken[1] or spoken[2]).strip() # speech whose speaker the text does not name here
        for who,part in (quoted_parts(text,names) if speaker=='narrator' else None) or [(speaker,text)]:
            while len(part)>500:
                cut=max(part.rfind(' ',0,500),part.rfind('।',0,500),part.rfind('.',0,500))
                if cut<1:cut=500
                else:cut+=1
                beats.append({'speaker':who,'text':part[:cut].strip()});part=part[cut:].strip()
            if part:beats.append({'speaker':who,'text':part})
    if not 1<=len(beats)<=MAX_PAGES:raise ValueError(f'Chapter has {len(beats)} beats; supported range is 1–{MAX_PAGES}. Split it with another chapter heading')
    return beats

def scene_for(text,previous='garden'):
    patterns=[('bridge',('bridge','river','पुल','नदी')),('forest',('forest','wood','जंगल')),('market',('market','shop','बाज़ार','बाजार')),('room',('room','bedroom','house','bed','कमरा','घर')),('garden',('garden','flower','बगीचा','फूल')),('night',('night','midnight','moon','moonlight','moonlit','चाँद','रात'))]
    for scene,tokens in patterns:
        if any(mentions(text,x) or mentions(text,x+'s') for x in tokens):return scene
    return previous

def rule_layout(beats):
    previous='garden';out=[]
    for i,b in enumerate(beats):
        scene=scene_for(b['text'],previous);previous=scene
        camera='wide' if i==0 or b['speaker']=='narrator' else 'medium'
        out.append({'beat':i+1,'scene':scene,'camera':camera})
    return out

def local_layout(beats,worker_url):
    panels=[]
    for first in range(0,len(beats),40): # the bundled layout worker accepts at most 40 beats per request
        group=beats[first:first+40]
        payload={'schema':'webtoon-layout-v1','instruction':'For each exact beat index choose only scene and camera from allowed enums. Never rewrite source text.','allowed_scenes':list(SCENES),'allowed_cameras':list(CAMERAS),'beats':group}
        part=validate_layout(request_local_json(worker_url,payload,timeout=120).get('panels'),len(group))
        panels.extend({**p,'beat':first+p['beat']} for p in part)
    return validate_layout(panels,len(beats))

def validate_layout(panels,n):
    if not isinstance(panels,list) or len(panels)!=n:raise ValueError('Local layout must return one panel per exact beat')
    for i,p in enumerate(panels):
        if not isinstance(p,dict) or set(p)!={'beat','scene','camera'} or p['beat']!=i+1 or p['scene'] not in SCENES or p['camera'] not in CAMERAS:raise ValueError('Invalid/reordered local layout schema')
    return panels

def background(scene,seed):
    Image,Draw,_,Filter=pillow();rng=random.Random(seed);im=Image.new('RGBA',(W,H));d=Draw.Draw(im)
    palettes={'garden':((30,58,97),(251,188,133),(56,105,94)),'bridge':((21,50,94),(130,191,210),(37,109,132)),'forest':((22,48,64),(125,189,142),(36,79,58)),'room':((52,43,72),(227,180,126),(84,63,75)),'market':((52,54,94),(239,184,116),(109,74,88)),'night':((14,20,58),(72,98,128),(30,82,86))}
    top,low,ground=palettes[scene]
    for y in range(H):d.line((0,y,W,y),fill=mix(top,low,min(1,y/700)))
    # Atmospheric layered mountains, soft clouds and distant silhouettes.
    for i in range(8):
        x=rng.randint(-100,W);y=rng.randint(90,350);d.ellipse((x,y,x+rng.randint(100,230),y+20),fill=mix(top,low,.55))
    d.ellipse((520,95,657,232),fill=(255,235,173),outline=(255,249,217),width=4)
    for level in range(3):
        base=425+level*105;color=mix(ground,top,.55-level*.17);pts=[(0,H),(0,base)]
        for x in range(0,W+61,60):pts.append((x,base-rng.randint(0,115)))
        pts.extend([(W,H),(0,H)]);d.polygon(pts,fill=color)
    if scene=='room':
        d.rectangle((0,0,W,H),fill=(63,54,81));d.rounded_rectangle((182,100,540,455),15,fill=(209,178,146),outline=(30,26,44),width=8);d.line((361,100,361,455),fill=(55,47,72),width=8);d.line((182,280,540,280),fill=(55,47,72),width=8);d.polygon([(0,620),(W,620),(W,H),(0,H)],fill=(117,81,81));
    elif scene=='bridge':
        d.polygon([(0,690),(W,660),(W,H),(0,H)],fill=(50,125,154));d.polygon([(184,805),(542,805),(448,486),(279,486)],fill=(173,126,90),outline=(43,49,65),width=6)
        for y in range(500,805,34):d.line((220,y,510,y),fill=(106,78,80),width=3)
        for x in (205,515):d.line((x,800,365+(-88 if x==205 else 88),470),fill=(237,196,124),width=8)
    elif scene=='market':
        for x in (-120,145,410):
            d.rectangle((x+42,520,x+210,710),fill=(97,65,81),outline=(40,40,70),width=4)
            d.polygon([(x,530),(x+140,410),(x+265,530)],fill=(197,95,86),outline=(52,42,62),width=5)
            for j in range(4):d.ellipse((x+60+j*28,598,x+85+j*28,625),fill=(241,191,97))
    else:
        for x in (55,120,600,680):
            ht=rng.randint(340,530);d.line((x,700,x-25,700-ht),fill=(62,66,65),width=14)
            for j in range(4):d.ellipse((x-90,660-ht+j*30,x+40,760-ht+j*30),fill=mix(ground,(23,45,54),.35),outline=(27,54,63),width=2)
        for _ in range(30):
            x=rng.randint(0,W);y=rng.randint(720,H);c=rng.choice([(250,211,139),(229,143,165),(148,218,191)])
            d.line((x,y,x+5,y-18),fill=(37,90,67),width=3);d.ellipse((x-4,y-24,x+9,y-11),fill=c)
    return im

def panel_layer(s,scene,beat,panel,characters,source_hash,prior_subject):
    Image,Draw,_,_=pillow();seed=int(hashlib.sha256((source_hash+str(panel['beat'])).encode()).hexdigest()[:8],16);bg=background(scene,seed)
    speaker=beat['speaker'];chosen=[]
    if speaker!='narrator':chosen=[speaker]
    else:
        for cid,c in characters.items():
            if mentions(beat['text'],c['name']):chosen.append(cid)
        if not chosen and prior_subject:chosen=[prior_subject]
    chosen=chosen[:2];layers=[]
    def save(im,tag,**extras):
        data=png_bytes(im);name=f'assets/render/{sha(data)}.png';atomic(s.root/name,data);key=sha(data)[:24];layers.append(({ 'asset_id':key,'version':'v1',**extras.pop('layer',{})},{'file':name,'sha256':sha(data),'version':'v1',**extras}));return key
    save(bg,'scene',type='scenery',scene=scene,layer={'motion':'drift','alt':f'{scene} illustration'})
    for i,cid in enumerate(chosen):
        c=characters[cid];sprite=Image.open(s.root/c['front']['file']).convert('RGBA')
        # Fixed original reference sprite; size/camera placement changes, never facial geometry.
        target_h={'wide':450,'medium':600,'close':770}[panel['camera']];target_h=min(target_h,570) if len(chosen)>1 else target_h
        sprite=sprite.resize((round(sprite.width*target_h/sprite.height),target_h),Image.Resampling.LANCZOS)
        frame=Image.new('RGBA',(W,H));x=(W-sprite.width)//2 if len(chosen)==1 else (40 if i==0 else W-sprite.width-40);y=H-target_h-25
        frame.alpha_composite(sprite,(x,y));save(frame,'character',type='character_render',character_id=cid,character_version=c['version'],clothing_version='outfit-v1',accessory_version='accessory-v1',lighting_version='scene-light-v1',layer={'character_id':cid,'character_version':c['version'],'motion':'breathe','alt':c['name']})
    if 'lantern' in beat['text'].casefold() or 'दीप' in beat['text']:
        prop=Image.new('RGBA',(W,H));d=Draw.Draw(prop);d.ellipse((535,530,650,645),fill=(255,212,117,92));d.rounded_rectangle((565,555,620,627),8,fill=(250,191,80),outline=(57,48,67),width=5);d.arc((572,532,614,562),180,360,fill=(57,48,67),width=5);save(prop,'prop',type='accessory',layer={'motion':'glow','alt':'Glowing lantern'})
    return layers,(chosen[-1] if chosen else prior_subject)

def picture_key(url,req,scene_manifest):
    """Only what this one picture shows. New characters or places elsewhere must not throw finished pictures away."""
    place=(scene_manifest or {}).get('scenes',{}).get(req['scene'])
    return sha(canonical([url,{k:v for k,v in req.items() if k!='identity_digest'},place]))

def carried_over(res,identity_digest,scene_digest):
    """A saved picture drawn before the cast or place list grew, recorded against today's lists. Its own receipt must still
    be intact, and the caller still compares every person and place it used with the approved ones."""
    try:
        old=res['provenance'];fields=('model','revision','references','scene_manifest','identity_digest');layer=res['layers'][0]
        if sha(canonical({k:old[k] for k in fields}))!=old['reference_receipt'] or layer['reference_receipt']!=old['reference_receipt'] or res['identity_digest']!=old['identity_digest']:return None
        new={**old,'scene_manifest':scene_digest,'identity_digest':identity_digest};new['reference_receipt']=sha(canonical({k:new[k] for k in fields}))
        return {**res,'identity_digest':identity_digest,'provenance':new,'layers':[{**layer,'reference_receipt':new['reference_receipt']},*res['layers'][1:]]}
    except (KeyError,TypeError,IndexError):return None

def provider_panel(s,url,beat,panel,characters,prior,timeout=120,scene_manifest=None,scene_digest=None,context='',mood='calm',cast=None,chapter=0):
    Image,_,_,_=pillow();body=beat['text'];subjects=[beat['speaker']] if beat['speaker']!='narrator' else [k for k,c in characters.items() if mentions(body,c['name'])]
    if not subjects and prior:subjects=[prior]
    subjects=(subjects if cast is None else cast)[:2]
    req={'schema':'motion-webtoon-image-v1','width':W,'height':H,'scene':panel['scene'],'camera':panel['camera'],'beat':body,'speaker':beat['speaker'],'context':context,'mood':mood,'identity_digest':s.meta('identity_digest'),'subjects':{cid:characters[cid] for cid in subjects},'project_asset_root':str(s.root/'assets'),'rules':['No text or watermark','Preserve approved character identity, clothing, accessories, chronology','Return background and independently compositable character layers OR one reference-conditioned composite with exact subject versions; written dialogue is added by reader']}
    if panel.get('take'):req['take']=panel['take']
    if panel.get('any_light'):req['any_light']=True
    # Keep each finished picture until its chapter is approved: interruptions and single-page redraws reuse the rest.
    saved=s.root/'cache'/f'{chapter:04}'/(picture_key(url,req,scene_manifest)+'.json')
    try:res=json.loads(saved.read_text(encoding='utf-8'))
    except (OSError,ValueError):res=None
    if isinstance(res,dict) and res.get('provenance'):res=carried_over(res,s.meta('identity_digest'),scene_digest)
    fresh=not isinstance(res,dict)
    if fresh:res=request_local_json(url,req,timeout=timeout,max_response=12*1024*1024)
    if res.get('schema')!='motion-webtoon-image-v1' or res.get('identity_digest')!=s.meta('identity_digest') or not isinstance(res.get('layers'),list) or not 1<=len(res['layers'])<=6:raise ValueError('Invalid provider image response/provenance')
    layers=[];seen_subjects=[];backgrounds=0;composites=0
    for item in res['layers']:
        if not isinstance(item,dict) or item.get('kind') not in ('background','character','accessory','composite','ambient') or not isinstance(item.get('png_base64'),str):raise ValueError('Invalid image provider layer')
        try:data=base64.b64decode(item['png_base64'],validate=True)
        except Exception as e:raise ValueError('Invalid image provider base64') from e
        if len(data)>8*1024*1024 or item.get('sha256')!=sha(data):raise ValueError('Provider PNG size/hash mismatch')
        try:
            with Image.open(io.BytesIO(data)) as im:
                if im.format!='PNG' or im.size!=(W,H):raise ValueError('Provider PNG dimensions/format must match exact layer canvas')
                im.load();alpha=im.convert('RGBA').getchannel('A').getextrema()
        except OSError as e:raise ValueError('Provider raster decode failed') from e
        key=sha(data)[:24];path='assets/render/'+sha(data)+'.png';atomic(s.root/path,data)
        layer={'asset_id':key,'version':'v1','motion':'drift' if item['kind']=='background' else 'breathe' if item['kind']=='character' else 'glow','alt':item['kind']}
        ref={'file':path,'sha256':sha(data),'version':'v1','type':item['kind'],'provenance':'configured-local-image-provider'}
        if item['kind']=='composite':
            if alpha!=(255,255) or len(res['layers'])!=2 or res['layers'][0]['kind']!='composite' or res['layers'][1]['kind']!='ambient' or item.get('character_refs')!={cid:characters[cid]['version'] for cid in subjects}:raise ValueError('Composite image lacks exact reference identities')
            if not isinstance(item.get('reference_receipt'),str) or not re.fullmatch(r'[0-9a-f]{64}',item['reference_receipt']):raise ValueError('Composite image needs reference receipt')
            provenance=res.get('provenance')
            if not isinstance(provenance,dict) or provenance.get('identity_digest')!=s.meta('identity_digest') or provenance.get('reference_receipt')!=item['reference_receipt'] or provenance.get('visual_qa_required') is not True:raise ValueError('Composite reference provenance mismatch')
            reference_rows=provenance.get('references')
            expected_refs=[{'character_id':cid,'version':characters[cid]['version'],'views':[characters[cid][v]['sha256'] for v in ('front','side','back')]} for cid in sorted(subjects)] # requests are sent with sorted keys, so the worker lists people in that order
            if not isinstance(reference_rows,list) or len(reference_rows)!=len(expected_refs)+1 or reference_rows[:-1]!=expected_refs:raise ValueError('Reference provenance changed approved identities')
            scene_row=reference_rows[-1]
            if not isinstance(scene_row,dict) or scene_row.get('scene')!=panel['scene'] or not isinstance(scene_row.get('version'),str) or not re.fullmatch(r'[0-9a-f]{64}',scene_row.get('sha256','')):raise ValueError('Missing exact scene reference provenance')
            if provenance.get('model')!=MODEL_ID or provenance.get('revision')!=REVISION:raise ValueError('Wrong pinned reference model/revision')
            if not isinstance(scene_manifest,dict) or sha(canonical(scene_manifest))!=scene_digest or provenance.get('scene_manifest')!=scene_digest:raise ValueError('Missing or changed reviewed scene manifest pin')
            expected_scene=scene_manifest.get('scenes',{}).get(panel['scene'],{})
            if scene_row!={'scene':panel['scene'],'version':expected_scene.get('version'),'sha256':expected_scene.get('sha256')}:raise ValueError('Wrong reviewed scene version/hash')
            evidence={k:provenance[k] for k in ('model','revision','references','scene_manifest','identity_digest')}
            if sha(canonical(evidence))!=item['reference_receipt']:raise ValueError('Composite reference receipt mismatch')
            composites+=1;layer['motion']='none';layer['alt']='Reference-conditioned illustrated scene';ref.update(reference_receipt=item['reference_receipt'],reference_model=MODEL_ID,reference_revision=REVISION,scene_manifest_sha256=scene_digest,reference_records=reference_rows,clothing_version='outfit-v1',accessory_version='accessory-v1',lighting_version='scene-light-v1')
            if subjects:layer['character_refs']=item['character_refs'];ref['character_refs']=item['character_refs']
        elif item['kind']=='background':
            if alpha!=(255,255):raise ValueError('Background must be opaque')
            backgrounds+=1
        else:
            if alpha[0]!=0 or alpha[1]==0:raise ValueError('Character/accessory layers must have real transparent and nontransparent pixels')
            if item['kind']=='ambient':
                if not composites:raise ValueError('Ambient layer must follow reference composite')
                layer['motion']='drift';layer['alt']=''
            if item['kind']=='character':
                cid=item.get('character_id')
                if cid not in subjects or item.get('character_version')!=characters[cid]['version']:raise ValueError('Provider changed character identity reference')
                seen_subjects.append(cid);layer.update(character_id=cid,character_version=characters[cid]['version'],alt=characters[cid]['name']);ref.update(character_id=cid,character_version=characters[cid]['version'],clothing_version='outfit-v1',accessory_version='accessory-v1',lighting_version='scene-light-v1')
        layers.append((layer,ref))
    if not composites and (backgrounds!=1 or res['layers'][0]['kind']!='background' or sorted(seen_subjects)!=sorted(subjects)):raise ValueError('Missing/duplicate background or character layer')
    if fresh:atomic(saved,canonical(res)) # only answers that passed every check above are kept
    return layers,(subjects[-1] if subjects else prior)

def design_claim(s,seconds=300):
    token=uuid.uuid4().hex;now=time.time();s.db.execute('BEGIN IMMEDIATE')
    try:
        if float(s.meta('design_expiry','0'))>now:raise ValueError('Another designer owns this project; wait for design lease expiry')
        s.setmeta('design_token',token);s.setmeta('design_expiry',now+seconds);s.db.execute('COMMIT');return token
    except BaseException:s.db.execute('ROLLBACK');raise

def design_refresh(s,token,release=False,seconds=300):
    s.db.execute('BEGIN IMMEDIATE')
    try:
        if s.meta('design_token')!=token:raise ValueError('Design lease lost')
        now=time.time()
        if not release and float(s.meta('design_expiry','0'))<=now:raise ValueError('Design lease expired; reclaim required')
        s.setmeta('design_expiry',0 if release else now+seconds)
        if release:s.setmeta('design_token','')
        s.db.execute('COMMIT')
    except BaseException:s.db.execute('ROLLBACK');raise

RUBRIC=('identity','source_fidelity','continuity','vertical_composition','dialogue','action_choreography','color_light','motion_accessibility')

def immutable_json(path,value):
    content=canonical(value)
    if path.exists():
        if path.is_symlink() or path.read_bytes()!=content:raise ValueError('Immutable candidate artifact changed')
    else:atomic(path,content)

def independent_endpoint(image_url,text_url,qa_url,qa_id):
    if not qa_url:return
    qp=urlsplit(validate_worker_url(qa_url))
    if not isinstance(qa_id,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,80}',qa_id):raise ValueError('Explicit independent QA worker ID required')
    for other in (image_url,text_url):
        if other and urlsplit(validate_worker_url(other)).port==qp.port:raise ValueError('QA worker must use a distinct configured loopback port')

def prepare_auto_chapter(s,chapter,worker_url=None,layout=None,calibration=None,image_worker_url=None,qa_worker_url=None,image_timeout=120,qa_worker_id=None,scene_manifest=None,scene_digest=None):
    if not 1<=image_timeout<=600:raise ValueError('Image timeout outside 1–600 seconds')
    independent_endpoint(image_worker_url,worker_url,qa_worker_url,qa_worker_id)
    token=design_claim(s,seconds=max(300,image_timeout+120))
    try:return _prepare_auto_chapter(s,chapter,token,worker_url,layout,calibration,image_worker_url,qa_worker_url,image_timeout,qa_worker_id,scene_manifest,scene_digest)
    finally:
        if s.meta('design_token')==token:design_refresh(s,token,release=True)

def storyboard_beats(s,chapter,body,characters):
    """Split the text with the cast known when the storyboard was made, so later characters cannot shift its scenes."""
    path=s.root/'storyboards'/f'{chapter:04}.json'
    if path.exists():
        cast=json.loads(path.read_text(encoding='utf-8')).get('cast')
        if cast is not None:
            if not isinstance(cast,list) or any(c not in characters for c in cast):raise ValueError(f'Storyboard for chapter {chapter} names characters that are not approved yet')
            characters={c:characters[c] for c in cast}
    return source_beats(body,characters)

class SceneRefused(ValueError):
    """One picture was refused; the rest of the chapter is saved."""
    def __init__(self,scene,why):super().__init__(f'Scene {scene}: {why}');self.scene=scene

def read_storyboard(s,chapter,count,characters,scene_manifest):
    """Optional art direction per scene. It chooses pictures only; story text always comes from the book."""
    path=s.root/'storyboards'/f'{chapter:04}.json'
    if not path.exists():return None
    from mood import MOODS
    board=json.loads(path.read_text(encoding='utf-8'));scenes=board.get('scenes') if isinstance(board,dict) else None;places=(scene_manifest or {}).get('scenes',{})
    if not isinstance(scenes,list) or len(scenes)!=count:raise ValueError(f'Storyboard for chapter {chapter} needs exactly {count} scenes')
    for i,x in enumerate(scenes,1):
        if not isinstance(x,dict) or set(x)-{'take','speakers','any_light'}!={'location','characters','direction','camera','mood'} or type(x.get('take',0))!=int or not 0<=x.get('take',0)<=99:raise ValueError(f'Storyboard scene {i} needs location, characters, direction, camera and mood')
        if x['location'] not in places:raise ValueError(f'Storyboard scene {i}: unknown location')
        if not isinstance(x['characters'],list) or len(x['characters'])>2 or len(set(x['characters']))!=len(x['characters']) or any(c not in characters for c in x['characters']):raise ValueError(f'Storyboard scene {i}: use up to 2 known characters')
        if x['camera'] not in CAMERAS or x['mood'] not in MOODS:raise ValueError(f'Storyboard scene {i}: unknown camera or mood')
        if 'speakers' in x and (not isinstance(x['speakers'],list) or any(c!='' and c not in characters for c in x['speakers'])):raise ValueError(f'Storyboard scene {i}: unknown speaker')
        if not isinstance(x['direction'],str) or not 1<=len(x['direction'])<=500:raise ValueError(f'Storyboard scene {i}: direction must be 1-500 characters')
    return scenes

def spoken_by(beats,speakers):
    """Give each unnamed line the speaker the storyboard found; the words themselves never change."""
    unnamed=[b for b in beats if b['speaker']=='voice']
    if not speakers:return beats
    if len(speakers)!=len(unnamed):raise ValueError('Storyboard speakers do not match the lines in the scene')
    who=iter(speakers);return [{**b,'speaker':next(who) or 'voice'} if b['speaker']=='voice' else b for b in beats]

def _prepare_auto_chapter(s,chapter,token,worker_url=None,layout=None,calibration=None,image_worker_url=None,qa_worker_url=None,image_timeout=120,qa_worker_id=None,scene_manifest=None,scene_digest=None):
    data=identity(s);characters=data['characters'];state=s.db.execute('SELECT title,body,state,approved_digest,candidate_digest,qa_digest FROM chapters WHERE id=?',(chapter,)).fetchone()
    if not state or state['state'] in ('working','done'):raise ValueError('Chapter unavailable for automatic design')
    if state['approved_digest']:raise ValueError('An approved plan already exists; not overwriting')
    if state['state']=='blocked':raise ValueError('Blocked chapter needs deliberate correction/unblock before automatic design')
    source_hash=sha(canonical([state['title'],state['body']]));beats=storyboard_beats(s,chapter,state['body'],characters) if image_worker_url else source_beats(state['body'],characters)
    engine='explicit-local-image-provider-v1' if image_worker_url else 'procedural-ink-v1'
    configuration={'text_worker_url':worker_url,'image_worker_url':image_worker_url,'scene_manifest_sha256':scene_digest,'calibration_sha256':sha(canonical(calibration)) if calibration is not None else None}
    boardfile=s.root/'storyboards'/f'{chapter:04}.json'
    if image_worker_url and boardfile.exists():configuration['storyboard_sha256']=sha(boardfile.read_bytes())
    if state['candidate_digest']:
        digest=state['candidate_digest']
        path=s.root/'candidates'/f'{chapter:04}-{digest}.json'
        if path.is_symlink():raise ValueError('Unexpected candidate symlink')
        candidate=json.loads(path.read_text(encoding='utf-8'))
        if sha(canonical(candidate))!=digest or candidate.get('design_configuration')!=configuration or candidate.get('story_sha256')!=source_hash or candidate.get('render_source')!=engine:raise ValueError('Existing immutable candidate or configuration changed; deliberate review required')
        registrypath=s.root/candidate['registry_file']
        if registrypath.is_symlink():raise ValueError('Unexpected registry symlink')
        registry=json.loads(registrypath.read_text(encoding='utf-8'))
    else:
        if (s.root/'candidates'/f'{chapter:04}.json').exists():raise ValueError('Existing manual candidate; review rather than overwrite')
        panels=validate_layout(layout,len(beats)) if layout is not None else local_layout(beats,worker_url) if worker_url else rule_layout(beats)
        changes=[]
        if calibration is not None:
            from learn_layout import apply_feedback
            panels,changes=apply_feedback(calibration,beats,panels)
        from mood import moods_for
        assets={};pages=[];prior=None;context=''
        if s.meta('scenes_per_chapter'):
            from scenes import group_scenes
            jobs=[({**panels[g['at']],'camera':g['camera']},g['key'],g['mood'],g['beats']) for g in group_scenes(beats,int(s.meta('scenes_per_chapter')))]
        else:jobs=[(panel,{'speaker':'narrator','text':'Someone is speaking.'} if beat['speaker']=='voice' else beat,mood,[beat]) for panel,beat,mood in zip(panels,beats,moods_for(beats))]
        board=read_storyboard(s,chapter,len(jobs),characters,scene_manifest) if image_worker_url else None
        if board:jobs=[({**job[0],'scene':x['location'],'camera':x['camera'],'take':x.get('take',0),'any_light':x.get('any_light') is True},{'speaker':'narrator','text':x['direction']},x['mood'],spoken_by(job[3],x.get('speakers')),x['characters']) for job,x in zip(jobs,board)]
        else:jobs=[(*job,None) for job in jobs]
        for number,(panel,beat,mood,dialogue,cast) in enumerate(jobs,1):
            design_refresh(s,token,seconds=max(300,image_timeout+120))
            if s.meta('paused')=='1':raise ValueError('Deliberate pause before design publication')
            try:pairs,prior=(provider_panel(s,image_worker_url,beat,panel,characters,prior,timeout=image_timeout,scene_manifest=scene_manifest,scene_digest=scene_digest,context='' if board else context,mood=mood,cast=cast,chapter=chapter) if image_worker_url else panel_layer(s,panel['scene'],beat,panel,characters,source_hash,prior))
            except ValueError as e:raise SceneRefused(number,str(e)) from e
            design_refresh(s,token,seconds=max(300,image_timeout+120))
            if s.meta('paused')=='1':raise ValueError('Deliberate pause after panel inference; candidate not published')
            context=next((b['text'] for b in reversed(dialogue) if b['speaker']=='narrator'),context)
            for layer,ref in pairs:assets[layer['asset_id']]=ref
            pages.append({'continuity':{'timeline':f'chapter-{chapter}-beat-{panel["beat"]}','clothing':'outfit-v1','accessories':'accessory-v1','scenery':panel['scene']+'-v1','lighting':'scene-light-v1'},'layers':[l for l,r in pairs],'dialogue':dialogue})
        registry={'characters':characters,'assets':assets,'identity_digest':s.meta('identity_digest'),'render_engine':engine}
        rdigest=sha(canonical(registry));rfile=f'assets/registries/{chapter:04}-{rdigest}.json'
        candidate={'chapter':chapter,'approved':False,'registry_file':rfile,'registry_sha256':rdigest,'story_sha256':source_hash,'pages':pages,'layout_source':'strict-local-model' if layout is not None or worker_url else 'rule-based','render_source':engine,'layout_feedback':changes,'design_configuration':configuration}
        digest=sha(canonical(candidate));path=s.root/'candidates'/f'{chapter:04}-{digest}.json'
        design_refresh(s,token,seconds=max(300,image_timeout+120))
        if s.meta('paused')=='1':raise ValueError('Deliberate pause before candidate staging')
        immutable_json(s.root/rfile,registry);immutable_json(path,candidate)
        # Validate exact content before recording publication checkpoint; interrupted pre-commit
        # leaves only harmless unreferenced immutable files, never a modified global registry.
        s._prepare(chapter,{**candidate,'approved':True})
        s.db.execute('BEGIN IMMEDIATE')
        try:
            if s.meta('design_token')!=token or s.meta('paused')=='1' or float(s.meta('design_expiry','0'))<=time.time():raise ValueError('Design lease lost or paused')
            changed=s.db.execute("UPDATE chapters SET candidate_digest=? WHERE id=? AND state='queued' AND candidate_digest IS NULL AND approved_digest IS NULL",(digest,chapter)).rowcount
            if changed!=1:raise ValueError('Candidate checkpoint conflict')
            s.db.execute('COMMIT')
        except BaseException:s.db.execute('ROLLBACK');raise
    if sha(canonical(registry))!=candidate['registry_sha256'] or registry.get('identity_digest')!=s.meta('identity_digest'):raise ValueError('Registry or identity changed')
    _,_,files,_=s._prepare(chapter,{**candidate,'approved':True})
    qa_receipt=None
    if image_worker_url:
        if not qa_worker_url:raise ValueError('Provider art generated as immutable candidate; independent visual QA not configured; review and approve or configure QA')
        binding={'schema':'motion-webtoon-qa-v2','identity_digest':s.meta('identity_digest'),'candidate_sha256':digest,'registry_sha256':candidate['registry_sha256'],'asset_manifest_sha256':sha(canonical(sorted(files))),'reviewer_id':qa_worker_id,'reviewer_endpoint':qa_worker_url,'required_rubric':list(RUBRIC)}
        qa_checkpoint=s.db.execute('SELECT qa_digest FROM chapters WHERE id=? AND candidate_digest=?',(chapter,digest)).fetchone()[0]
        if qa_checkpoint:
            if not re.fullmatch(r'[0-9a-f]{64}',qa_checkpoint):raise ValueError('Invalid QA checkpoint')
            qa_path=s.root/'candidates'/f'{chapter:04}-{digest}-qa-{qa_checkpoint}.json'
            if qa_path.is_symlink():raise ValueError('Unexpected QA receipt symlink')
            checked=json.loads(qa_path.read_text(encoding='utf-8'))
            if sha(canonical(checked))!=qa_checkpoint:raise ValueError('QA receipt differs from trusted checkpoint')
            nonce=checked.get('nonce');result=checked.get('result')
        else:
            nonce=uuid.uuid4().hex
            request={**binding,'nonce':nonce,'project_asset_root':str(s.root/'assets'),'source_beats':beats,'candidate':candidate,'registry':registry}
            design_refresh(s,token,seconds=max(300,image_timeout+120))
            result=request_local_json(qa_worker_url,request,timeout=120)
        if not isinstance(nonce,str) or not re.fullmatch(r'[0-9a-f]{32}',nonce) or not isinstance(result,dict):raise ValueError('Invalid QA receipt')
        request={**binding,'nonce':nonce,'project_asset_root':str(s.root/'assets'),'source_beats':beats,'candidate':candidate,'registry':registry}
        expected={**binding,'nonce':nonce,'request_sha256':sha(canonical(request))}
        scores=result.get('scores');critical=('identity','source_fidelity','dialogue','motion_accessibility')
        passed=all(result.get(k)==v for k,v in expected.items()) and isinstance(scores,dict) and set(scores)==set(RUBRIC) and all(type(x)==int and 1<=x<=2 for x in scores.values()) and sum(scores.values())>=14 and all(scores[k]==2 for k in critical)
        if not passed:raise ValueError('Independent QA did not bind exact candidate/registry/assets/reviewer/nonce or failed rubric; candidate held')
        checked={'nonce':nonce,'result':result}
        design_refresh(s,token,seconds=max(300,image_timeout+120))
        if s.meta('paused')=='1':raise ValueError('Deliberate pause before QA approval')
        qa_receipt=sha(canonical(checked))
        qa_path=s.root/'candidates'/f'{chapter:04}-{digest}-qa-{qa_receipt}.json'
        immutable_json(qa_path,checked)
        if not qa_checkpoint:
            s.db.execute('BEGIN IMMEDIATE')
            try:
                if s.meta('design_token')!=token or s.meta('paused')=='1' or float(s.meta('design_expiry','0'))<=time.time():raise ValueError('QA publication lease lost or paused')
                if s.db.execute("UPDATE chapters SET qa_digest=? WHERE id=? AND candidate_digest=? AND qa_digest IS NULL AND approved_digest IS NULL AND state='queued'",(qa_receipt,chapter,digest)).rowcount!=1:raise ValueError('QA checkpoint conflict')
                s.db.execute('COMMIT')
            except BaseException:s.db.execute('ROLLBACK');raise
    design_refresh(s,token,seconds=max(300,image_timeout+120))
    if s.meta('paused')=='1':raise ValueError('Deliberate pause before approval')
    s.approve_plan(chapter,expected_candidate_digest=digest,qa_receipt=qa_receipt,design_token=token);return candidate

def auto_run(s,worker_url=None,once=False,min_disk_gb=2,min_ram_gb=3,allow_battery=False,calibration=None,image_worker_url=None,wait_resources=False,qa_worker_url=None,image_timeout=120,qa_worker_id=None,scene_manifest=None,scene_digest=None):
    while True:
        if s.meta('paused')=='1':return 'paused'
        ram=memory_available_gb();ac=ac_connected()
        guard='low-ram' if ram is not None and ram<min_ram_gb or sys.platform=='win32' and ram is None else 'battery' if sys.platform=='win32' and not allow_battery and ac is not True else 'low-disk' if shutil.disk_usage(s.root).free<min_disk_gb*1024**3 else None
        if guard:
            if wait_resources and not once:print(guard,flush=True);time.sleep(30);continue
            return guard
        identity(s)
        s.export_ready()
        r=s.db.execute("SELECT id,state,approved_digest FROM chapters WHERE state!='done' ORDER BY id LIMIT 1").fetchone()
        if not r:return 'idle'
        if r['state']=='blocked':return 'blocked'
        if not r['approved_digest'] and r['state']=='queued':
            try:prepare_auto_chapter(s,r['id'],worker_url=worker_url,calibration=calibration,image_worker_url=image_worker_url,qa_worker_url=qa_worker_url,image_timeout=image_timeout,qa_worker_id=qa_worker_id,scene_manifest=scene_manifest,scene_digest=scene_digest)
            except (ValueError,OSError,KeyError,TypeError) as e:
                if s.meta('paused')=='1':return 'paused'
                if 'Another designer owns' in str(e):time.sleep(5);continue
                s.db.execute("UPDATE chapters SET state='blocked',reason=? WHERE id=? AND state='queued'",(str(e)[:500],r['id']));return 'blocked'
        result=s.run_once(min_disk_gb=min_disk_gb)
        print(result,flush=True)
        if once or result not in ('done','busy'):return result
        if result=='busy':time.sleep(5)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True);sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('identity');q.add_argument('spec');q=sub.add_parser('lock-identity');q.add_argument('--reviewed',action='store_true');q=sub.add_parser('auto-run');q.add_argument('--procedural',action='store_true');q.add_argument('--text-worker-url');q.add_argument('--image-worker-url');q.add_argument('--qa-worker-url');q.add_argument('--qa-worker-id');q.add_argument('--scene-manifest');q.add_argument('--scene-sha256');q.add_argument('--image-timeout-seconds',type=int,default=240);q.add_argument('--layout-calibration');q.add_argument('--wait-resources',action='store_true');q.add_argument('--approve-local-worker',action='store_true');q.add_argument('--once',action='store_true');q.add_argument('--min-disk-gb',type=float,default=2);q.add_argument('--min-ram-gb',type=float,default=3);q.add_argument('--allow-battery',action='store_true')
    a=p.parse_args(argv);s=Studio(a.project)
    try:
        if a.cmd=='identity':create_identity(s,json.loads(Path(a.spec).read_text(encoding='utf-8')));print('Original reference sheets prepared. Review identity images before lock.')
        elif a.cmd=='lock-identity':
            if not a.reviewed:raise ValueError('Explicit reference-sheet review required')
            print('Locked identity:',lock_identity(s))
        elif a.cmd=='auto-run':
            if a.procedural==bool(a.image_worker_url):raise ValueError('Choose exactly one: --procedural or --image-worker-url; no image AI model bundled')
            if (a.text_worker_url or a.image_worker_url or a.qa_worker_url) and not a.approve_local_worker:raise ValueError('Explicit --approve-local-worker required')
            if min(a.min_disk_gb,a.min_ram_gb)<0:raise ValueError('Invalid resource guard')
            calibration=None
            if a.layout_calibration:
                c=json.loads(Path(a.layout_calibration).read_text(encoding='utf-8'));calibration=c.get('model',c)
                if calibration.get('model_type')!='event-camera-frequency-v1':raise ValueError('Unknown calibration model')
            scene_manifest=None
            if a.scene_manifest:
                scene_manifest=json.loads(Path(a.scene_manifest).read_text(encoding='utf-8'))
                if sha(canonical(scene_manifest))!=a.scene_sha256:raise ValueError('Reviewed scene manifest digest mismatch')
            elif a.scene_sha256:raise ValueError('Scene manifest file required with digest')
            independent_endpoint(a.image_worker_url,a.text_worker_url,a.qa_worker_url,a.qa_worker_id)
            with s.exclusive_worker():print(auto_run(s,worker_url=a.text_worker_url,once=a.once,min_disk_gb=a.min_disk_gb,min_ram_gb=a.min_ram_gb,allow_battery=a.allow_battery,calibration=calibration,image_worker_url=a.image_worker_url,wait_resources=a.wait_resources,qa_worker_url=a.qa_worker_url,image_timeout=a.image_timeout_seconds,qa_worker_id=a.qa_worker_id,scene_manifest=scene_manifest,scene_digest=a.scene_sha256))
    except (OSError,ValueError,KeyError,TypeError) as e:print('Held:',e,file=sys.stderr);return 2
    except KeyboardInterrupt:return 130
    finally:s.close()
    return 0
if __name__=='__main__':utf8_console();raise SystemExit(main())
