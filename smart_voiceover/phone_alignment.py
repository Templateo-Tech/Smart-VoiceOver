"""Local Mandarin CTC alignment. No implicit model downloads."""
from functools import lru_cache
import importlib.util
from pathlib import Path
import os,re,json
import numpy as np

def status() -> dict:
    """本地普通话 CTC 音素对齐模型就绪状态；未下载时如实报告并退回声学估计。"""
    home = os.environ.get("MANDARIN_CTC_HOME")
    path = Path(home).expanduser() if home else None
    weights_ready = bool(path and path.is_dir() and (path / "config.json").is_file()
                         and (path / "vocab.json").is_file())
    missing = [name for name in ("torch", "transformers", "pypinyin")
               if importlib.util.find_spec(name) is None]
    ready = weights_ready and not missing
    return {
        "available": ready,
        "configured": bool(home),
        "weights_ready": weights_ready,
        "dependencies_ready": not missing,
        "missing_dependencies": missing,
        "model_dir": str(path) if path else None,
        "fallback": "acoustic" if not ready else "ctc",
        "hint": ("" if ready else
                 "中文神经网络音素对齐模型未就绪；已退回音节核/声学估计（不隐式下载）"),
    }

def viterbi(logp,ids,blank=0):
    if not ids or len(logp)<len(ids):
        return []
    states=np.full(len(ids)*2+1,blank)
    states[1::2]=ids
    prev=np.full(len(states),-np.inf)
    prev[0]=0
    back=np.zeros((len(logp),len(states)),np.int8)
    skip=(states!=blank)&(states!=np.roll(states,2))
    skip[:2]=False
    for i,row in enumerate(logp):
        options=np.stack([prev,np.r_[-np.inf,prev[:-1]],np.where(skip,np.roll(prev,2),-np.inf)])
        back[i]=options.argmax(axis=0)
        prev=options.max(axis=0)+row[states]
    if not np.isfinite(prev[-2:]).any():
        return []
    k=len(prev)-2+int(prev[-1]>prev[-2])
    path=np.empty(len(logp),int)
    for i in reversed(range(len(logp))):
        path[i]=k
        k-=back[i,k]
    spans=[]
    for i,idx in enumerate(ids):
        frames=np.flatnonzero(path==2*i+1)
        if not len(frames):return []
        spans.append((int(frames[0]),int(frames[-1]+1),float(np.exp(logp[frames,idx]).mean())))
    return spans

@lru_cache(maxsize=1)
def model(home):
    from transformers import Wav2Vec2ForCTC
    network=Wav2Vec2ForCTC.from_pretrained(home,local_files_only=True,use_safetensors=True).eval()
    return network,json.loads((Path(home)/"vocab.json").read_text("utf8"))

def align(samples,text):
    if len(samples)<960:
        return []
    try:
        return _align(samples,text)
    except (OSError,ValueError,ImportError,RuntimeError,IndexError,KeyError,TypeError):
        import logging
        logging.getLogger(__name__).warning("CTC unavailable, using acoustic boundaries",exc_info=True)
        return []


def _align(samples,text):
    home=os.environ.get("MANDARIN_CTC_HOME")
    if not home:return []
    from pypinyin import lazy_pinyin,Style
    import torch
    chars=re.sub(r"[^一-鿿]","",text)
    if not chars or re.search("[a-zA-Z0-9]",text):return []
    net,vocab=model(home)
    phones=[]
    for i,(initial,final) in enumerate(zip(lazy_pinyin(chars,style=Style.INITIALS,strict=False),lazy_pinyin(chars,style=Style.FINALS,strict=False))):
        for kind,token in [("initial",initial),("final",final)]:
            if not token:continue
            if token not in vocab:return []
            phones.append((i,kind,token))
    x=torch.tensor(samples,dtype=torch.float32)
    x=torch.nn.functional.interpolate(x[None,None],size=len(x)*2//3,mode="linear",align_corners=False).flatten()
    with torch.inference_mode():
        y=net(((x-x.mean())/(x.std()+1e-6))[None]).logits[0].log_softmax(-1).numpy()
    spans=viterbi(y,[vocab[t] for _,_,t in phones],net.config.pad_token_id or 0)
    scale=len(samples)/len(y)
    return [dict(index=i,kind=k,phone=t,start=round(a*scale),end=round(b*scale),confidence=round(c,3))
            for (i,k,t),(a,b,c) in zip(phones,spans)]


def assess(samples, marks):
    """Compare stressed nuclei to audible speech only. Exclude silence and outliers."""
    x=np.asarray(samples,dtype=float)
    def frames(y):
        y=y[:len(y)//240*240]
        return np.sqrt(np.mean(y.reshape(-1,240)**2,axis=1))
    rms=frames(x)
    active=rms[rms>100]
    if not len(active):
        return dict(cost=100.,valid=False,words=[],seconds=0.)
    reference=float(np.percentile(active,65))
    score=0.
    words=[]
    for a,b,gain,word in marks:
        if not 0<=a<b<=len(x)/24000+.025 or b-a<.04:
            continue
        local=frames(x[round(a*24000):round(b*24000)])
        if not len(local):
            continue
        level=float(np.percentile(local,75))
        db=20*np.log10((level+1)/(reference+1))
        penalty=max(0.,-2-db if gain>0 else db-3)
        score+=penalty
        words.append(dict(word=word,role="strong" if gain>0 else "weak",
                          relative_db=round(float(db),2),deviation=round(float(penalty),2)))
    return dict(cost=round(float(score),2),valid=True,words=words,seconds=len(active)/100)


def prefer(original, candidate):
    from collections import Counter
    def coverage(report):
        return Counter((w["word"],w["role"]) for w in report["words"])
    return (candidate["valid"] and coverage(candidate)>=coverage(original)
            and .72*original["seconds"]<=candidate["seconds"]<=1.38*original["seconds"]
            and candidate["cost"]+.5<original["cost"])


def mismatch(samples,segment,marks):
    return assess(samples,marks)["cost"]
