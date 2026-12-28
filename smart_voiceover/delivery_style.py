"""Local style analysis. Only coarse delivery statistics survive an upload."""
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
from . import ffmpeg as ff, voice_delivery as vd


def measure(samples):
    rms = vd.energy(samples)
    if len(rms)<300 or len(rms)>12000:
        raise ValueError("请上传 3 至 120 秒的单人干声")
    levels = np.convolve(rms,np.ones(7)/7,mode="same")
    active = levels > max(90,np.percentile(levels,95)*.075)
    if active.sum()<150:
        raise ValueError("有效讲话时间不足，请换一段清晰口播")
    gaps = np.diff(np.flatnonzero(active))-1
    pauses = gaps[(gaps>=9)&(gaps<=85)]
    peak = np.flatnonzero((levels[1:-1]>levels[:-2])&(levels[1:-1]>=levels[2:]))+1
    peaks=[]
    for i in peak:
        if active[i] and (not peaks or i-peaks[-1]>=11):
            if min(levels[max(0,i-9):i+1])<levels[i]*.84:
                peaks.append(i)
    spread=20*np.log10(np.percentile(levels[active],85)/np.percentile(levels[active],25))
    # Relative syllabic density within breath groups. Do not retain pitch or audio.
    groups = np.split(np.flatnonzero(active), np.flatnonzero(gaps>=16)+1)
    curves=[]
    for group in groups:
        if len(group)<135:
            continue
        positions=np.searchsorted(group,[p for p in peaks if group[0]<=p<=group[-1]])
        if len(positions)<6:
            continue
        counts=np.histogram(positions,bins=3,range=(0,len(group)))[0]
        curves.append((counts+3)/(counts.mean()+3))
    curve=np.median(curves,axis=0) if curves else np.ones(3)
    def gap(values,baseline):
        return round(float(np.clip(np.median(values)/baseline,.7,1.3)),2) if len(values) else 1.
    return dict(opening=round(float(np.clip(curve[0],.9,1.1)),2),
                middle=round(float(np.clip(curve[1],.9,1.1)),2),
                closing=round(float(np.clip(curve[2],.9,1.1)),2),
                short_gap=gap(pauses[pauses<25],16),long_gap=gap(pauses[pauses>=25],38),
                pace=round(float(np.clip(len(peaks)*100/active.sum()/4.7,.88,1.14)),2),
                # Use 300 ms as the overall neutral pause.
                # Shrink sparse observations towards neutral and avoid a hard ceiling.
                pause=round(float(1+.35*np.tanh(np.log(np.median(pauses)/30)*len(pauses)/(len(pauses)+2))),3) if len(pauses) else 1.,
                emphasis=round(float(np.clip(spread/10,.78,1.22)),2))


def upload(file, directory):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        source=Path(tmp)/"input"
        target=Path(tmp)/"speech.wav"
        with source.open("wb") as out:
            while chunk:=file.read(65536):
                if out.tell()+len(chunk)>30*1024*1024:
                    raise ValueError("音频不能超过 30 MB")
                out.write(chunk)
        code,_=ff.run(["-y","-protocol_whitelist","file,pipe","-format_whitelist","wav,mp3,flac,ogg,mov,matroska,webm,aac","-i",str(source),"-t","121","-vn","-ac","1","-ar","24000",str(target)],timeout=35)
        if code:
            raise ValueError("音频无法解码，请使用 WAV、MP3 或 M4A")
        return measure(vd.read(target))


def apply(direction,segments):
    style=direction.delivery_style
    if direction.style_samples:
        from .planner import _scene
        scene=_scene("".join(s.text for s in segments),direction)
        samples=[s.profile for s in direction.style_samples if s.scene==scene]
        samples=samples or [s.profile for s in direction.style_samples if s.scene=="auto"]
        if samples:
            style=samples[0].model_copy(update={k:float(np.median([getattr(s,k) for s in samples]))
                                                for k in type(samples[0]).model_fields})
    if not style or not direction.style_mix:
        return direction,segments
    def factor(value):
        return 1+(value-1)*direction.style_mix
    adjusted=direction.model_copy(update={"delivery_style":style,
        "pause_scale":max(.5,min(1.5,direction.pause_scale*factor(style.pause))),
        "expression":min(1.5,direction.expression*factor(style.emphasis))})
    result=[]
    for s in segments:
        gap=style.long_gap if s.breath or s.pause_ms>=250 else style.short_gap
        result.append(s.model_copy(update={"speed":round(max(.75,min(1.3,s.speed*factor(style.pace))),3),
                                           "pause_ms":min(600,round(s.pause_ms*factor(gap)))}))
    return adjusted,result


def curve(direction):
    s=direction.delivery_style
    if not s or not direction.style_mix:
        return None
    values=tuple(1+(v-1)*direction.style_mix for v in (s.opening,s.middle,s.closing))
    return values if any(abs(v-1)>.001 for v in values) else None
