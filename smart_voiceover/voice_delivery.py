"""Mandarin rhythm, respiratory budget and local signal checks for Smart VoiceOver."""
import math
import re
import wave

import numpy as np

RATE = 24000


def contextualize(plan):
    """Carry expression across clauses, preserving authored and model-directed plans."""
    if plan.planner != "rule":
        return plan
    load = 0.
    previous = None
    for i, seg in enumerate(plan.segments):
        text = seg.text.strip()
        connected = previous and not re.search(r"[。！？!?]$", previous.text.strip())
        if connected:
            if seg.intonation == "level" and "谨慎" not in seg.emotion:
                seg.speed = round(.78*seg.speed + .22*previous.speed, 3)
                if "谨慎" in previous.emotion and not text.startswith(("但是","不过","然而")):
                    seg.emotion = "延续提醒，耐心解释"
                    seg.speed = min(.98, seg.speed)
            if (len(text) <= 7 or text.startswith(("以及","并且","还有","再把"))) and not previous.breath:
                previous.pause_ms = min(previous.pause_ms, 90)
            if text.startswith(("但是","不过","而是","然而")):
                previous.pause_ms = max(previous.pause_ms, 240)
        units = len(re.findall(r"[一-鿿]|[A-Za-z]+|[0-9]+", text))
        load += units/(5.3*seg.speed) * (1.07 if seg.emphasis else 1.)
        if i+1 < len(plan.segments):
            need = load >= 5.3 or (load >= 3 and text.endswith(("。","！","？")))
            if need:
                seg.breath = True
                seg.pause_ms = max(seg.pause_ms, min(360, round(145+load*17)))
            if seg.breath:
                load = 0.
            else:
                load = max(0., load-seg.pause_ms/300)
        previous = seg
    return plan


def read(path):
    with wave.open(str(path), "rb") as src:
        if (src.getframerate(),src.getnchannels(),src.getsampwidth()) != (RATE,1,2):
            raise ValueError("口播后处理需要 24kHz 单声道 PCM")
        return np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(float)


def write(path, samples):
    with wave.open(str(path), "wb") as out:
        out.setparams((1,2,RATE,0,"NONE","not compressed"))
        out.writeframes(np.rint(np.clip(samples,-32767,32767)).astype("<i2").tobytes())


def energy(samples):
    size = RATE//100
    return np.sqrt(np.mean(samples[:len(samples)//size*size].reshape(-1,size)**2, axis=1))


def vowel_start(fragment):
    """Locate first periodic vowel after an unvoiced onset, in 5 ms steps."""
    for pos in range(0, min(len(fragment)//2+1, 2400, len(fragment)-720), 120):
        frame = fragment[pos:pos+720:3]
        frame = frame-frame.mean()
        if np.std(frame) < 90:
            continue
        corr = np.correlate(frame, frame, mode="full")[len(frame)-1:]
        if corr[18:105].max() > .38*corr[0]:
            return pos
    return None


def shape_syllables(path, seg, cues, strength):
    """Estimate initial/final boundaries, never weaken the consonant attack."""
    if not strength:
        return []
    from . import alignment as align
    try:
        from pypinyin import lazy_pinyin, Style
    except ImportError:
        return []
    samples = read(path)
    from .phone_alignment import align as forced
    phones = forced(samples,seg.text)
    finals = [p for p in phones if p["kind"]=="final" and p["confidence"]>=.55]
    chars = re.sub(r"[^一-鿿]","",seg.text)
    if finals and len(finals)==len(chars):
        marks=[]
        for p in finals:
            i=p["index"]
            strong=any(m.start()<=i<m.end() for word in seg.emphasis for m in re.finditer(re.escape(word),chars))
            gain=(.9 if strong else -1.2 if chars[i] in seg.weak else 0)*strength
            x=samples[p["start"]:p["end"]]
            x*=10**(gain*np.sin(np.linspace(0,np.pi,len(x)))**2/20)
            marks.append(dict(phone=p["phone"],vowel_ms=p["start"]/24,end_ms=p["end"]/24,gain_db=gain,source="ctc"))
        write(path,samples)
        return marks
    marks = []
    if not cues:
        cues = [{"word":seg.text.strip("，。！？、； "), "start":0,"end":len(samples)/RATE}]
    for cue in cues:
        word = cue.get("word","")
        if not re.fullmatch(r"[一-鿿]{1,36}",word) or word not in seg.text:
            continue
        start, end = cue.get("start"),cue.get("end")
        if not isinstance(start,(int,float)) or not isinstance(end,(int,float)) or not 0 <= start < end <= len(samples)/RATE+.01:
            continue
        lo, hi = round(start*RATE),round(end*RATE)
        if len(word)==1:
            spans = [(lo, hi)]
        else:
            from array import array
            pcm = array("h",samples[lo:hi].astype("<i2").tobytes())
            aligned = align.align_segment_samples(word,pcm,RATE,0,len(pcm)/RATE)
            if aligned["precision"]!="syllable" or len(aligned["chars"])!=len(word):
                continue
            spans = [(lo+round(t["s"]*RATE),lo+round(t["e"]*RATE)) for t in aligned["chars"]]
        phones = lazy_pinyin(word,style=Style.TONE3,neutral_tone_with_five=True)
        for char,phone,(a,b) in zip(word,phones,spans):
            if not 1200 <= b-a <= 18000:
                continue
            onset = vowel_start(samples[a:b])
            if onset is None:
                continue
            nucleus = samples[a+onset:b]
            weak = phone.endswith("5") or (char in seg.weak and len(word)==1)
            focus = any((word in hit or hit in word and char in hit) for hit in seg.emphasis)
            gain = .85 if focus else -1.2 if weak else 0
            if gain:
                curve = np.sin(np.linspace(0,np.pi,len(nucleus)))**2
                nucleus *= 10**(gain*strength*curve/20)
            marks.append({"phone":phone,"vowel_ms":round((a+onset)/24),
                          "end_ms":round(b/24),"gain_db":round(gain*strength,2)})
    if marks:
        samples *= min(1.,31600/max(1.,np.max(abs(samples))))
        write(path,samples)
    return marks


def finish_part(path, duration, padding, inhale, previous_db, strength, recorded=None):
    """Guard joins and loudness, and repair signal defects without rewriting speech."""
    data = read(path)
    speech = data[:round(duration*RATE)]
    rms = energy(speech)
    active = rms[rms>110]
    report = {"issues":[], "repairs":[], "breath_ms":0}
    if not len(active):
        report["issues"].append("未检测到有效人声能量")
        if not inhale or not len(speech):
            return report, previous_db
    level_ref = float(np.median(active)) if len(active) else 1300.
    db = 20*math.log10(level_ref/32768)
    if previous_db is not None and abs(db-previous_db)>4:
        change = max(-4.,min(4.,(previous_db-db)*.65))
        speech *= 10**(change/20)
        db += change
        report["repairs"].append("平衡相邻片段响度")
    if np.max(abs(speech))>31600:
        speech *= 31000/np.max(abs(speech))
        report["repairs"].append("预留峰值余量")
    if len(speech)>480:
        speech[:120] *= np.linspace(0,1,120)
        speech[-240:] *= np.linspace(1,0,240)
    gaps = np.flatnonzero(rms>110)
    if len(gaps)>1 and max(np.diff(gaps))>85:
        report["issues"].append("句内长静音，请复听")
    if inhale and padding>=.15 and strength:
        # Turbulent flow shaped by a changing airway, with a quieter release.
        n = min(round((padding-.045)*RATE),round(.22*RATE),len(data)-len(speech)-480)
        if n>240:
            u = np.linspace(0,1,n)
            white = np.random.default_rng(len(data)).normal(size=n)
            def band(width):
                return np.convolve(white,np.ones(width)/width,mode="same")
            flow = (band(5)-band(28))*(1-u)+(band(3)-band(15))*u
            env = u**1.5*(1-u)**2.7
            level = min(380.,level_ref*.105)*min(1.25,strength)
            if recorded is not None:
                n = min(n,len(recorded))
                center = int(np.argmax(abs(recorded)))
                start = max(0, min(center-n//2,len(recorded)-n))
                window = recorded[start:start+n]
                shaped = window/max(1.,abs(window).max())*np.sin(np.linspace(0,np.pi,n))**.6
            else:
                shaped = flow*env/env.max()
            data[len(speech)+240:len(speech)+240+n] += shaped*level
            report["breath_ms"] = round(n/24)
    write(path,data)
    report["pitch"] = pitch_summary(speech)
    if duration>2.5 and report["pitch"].get("range_semitones", 99)<1:
        report["issues"].append("基频变化偏小，请复听语气")
    report["speech_db"] = round(db,1)
    return report,db

def compress_gaps(path, minimum=.85, keep=.38):
    """Remove excess silence only between detected sounds, never across a voiced frame."""
    data = read(path)
    levels = energy(data)
    indices = np.flatnonzero(levels > 45)
    cuts = np.flatnonzero(np.diff(indices) > minimum*100)
    if not len(cuts):
        return 0
    pieces, cursor = [], 0
    for i in cuts:
        mid = int((indices[i]+indices[i+1])*120)
        remove = int((indices[i+1]-indices[i]-keep*100)*120)
        left, right = mid-remove, mid+remove
        if left<=cursor+120 or right>=len(data)-120:
            continue
        data[left-120:left] *= np.linspace(1,0,120)
        data[right:right+120] *= np.linspace(0,1,120)
        pieces.append(data[cursor:left])
        cursor = right
    pieces.append(data[cursor:])
    write(path,np.concatenate(pieces))
    return len(pieces)-1


def pitch_summary(data):
    """Periodic voiced frames only. Mandarin lexical tones preclude a single F0 target."""
    values = []
    for i in range(0,len(data)-960,480):
        x = data[i:i+960:3].astype(float)
        x -= x.mean()
        if x.std()<130:
            continue
        c = np.correlate(x,x,mode="full")[len(x)-1:]
        peaks = np.flatnonzero((c[20:116]>c[19:115]) & (c[20:116]>=c[21:117]))+20
        if not len(peaks):
            continue
        lag = peaks[np.argmax(c[peaks])]
        if c[lag]>.43*c[0]:
            values.append(8000/lag)
    if len(values)<8:
        return {}
    lo,median,hi = np.percentile(values,[10,50,90])
    return {"median_hz":round(float(median),1),
            "range_semitones":round(float(12*np.log2(hi/lo)),2)}


def reconcile_pauses(parts, timings):
    """Count silence already present on both sides of each join against its budget."""
    shifted = 0
    previous = None
    for i,path in enumerate(parts):
        row = timings[i]
        duration = row["end"]-row["start"]
        samples = read(path)
        levels = energy(samples[:round(duration*RATE)])
        indices = np.flatnonzero(levels>80)
        if previous is not None and len(indices):
            prev,tail = previous
            report = timings[i-1]["review"]
            padding = report["padding_ms"]
            natural = int(indices[0])*10+tail
            reserve = report["breath_ms"]+30 if report["breath_ms"] else 0
            remove = min(natural,max(0,padding-reserve))
            if remove:
                write(parts[i-1],prev[:-remove*24])
                shifted += remove
            report.update(natural_silence_ms=natural,removed_padding_ms=remove,
                          measured_gap_ms=natural+padding-remove)
        row["start"] = round(row["start"]-shifted/1000,3)
        row["end"] = round(row["end"]-shifted/1000,3)
        previous = (samples, max(0,round(duration*1000)-(int(indices[-1])+1)*10)) if len(indices) else None
