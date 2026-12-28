"""Context-aware Edge synthesis, word-boundary splitting and acoustic prosody shaping."""
from __future__ import annotations

import math
import re
import wave
from pathlib import Path

from . import voice_delivery as delivery



def _spoken(text):
    return "".join(c for c in text.casefold() if c.isalnum())


def split_context(path, texts, cues, work):
    """Partition a continuous take only at verified word boundaries in quiet gaps."""
    import numpy as np
    if len(texts) == 1:
        return [(path, cues)]
    if not isinstance(cues, (list, tuple)) or not cues:
        return None
    words = [_spoken(str(c.get("word") or "")) for c in cues]
    expected = [_spoken(t) for t in texts]
    if not all(words) or not all(expected) or "".join(words) != "".join(expected):
        return None
    if not all(isinstance(c.get("start"), (int, float)) and isinstance(c.get("end"), (int, float))
               and math.isfinite(c["start"]) and math.isfinite(c["end"])
               for c in cues):
        return None
    with wave.open(str(path), "rb") as f:
        if f.getsampwidth() != 2 or f.getnchannels() != 1:
            return None
        rate = f.getframerate()
        data = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")
    ends = np.cumsum([len(w) for w in words]).tolist()
    cuts = [(0, 0)]
    for boundary in np.cumsum([len(t) for t in expected[:-1]]):
        if boundary not in ends:
            return None
        idx = ends.index(boundary)+1
        lo = round(cues[idx-1]["end"]*rate)
        hi = round(cues[idx]["start"]*rate)
        width = rate//100
        if not cuts[-1][1] < lo < hi <= len(data) or hi-lo < width:
            return None
        # Search the silence, not the middle of the last voiced vowel.
        gap = data[lo:lo+((hi-lo)//width)*width].astype(float).reshape(-1, width)
        energy = np.mean(gap**2, axis=1)
        quiet = np.flatnonzero(energy < 110**2)
        if not len(quiet):
            return None
        at = min(quiet, key=lambda j: abs(j+.5-len(gap)/2))
        cuts.append((idx, int(lo+at*width+width//2)))
    cuts.append((len(cues), len(data)))
    parts = []
    for (i, start), (j, end) in zip(cuts, cuts[1:]):
        part = str(Path(work)/f"phrase_{i}.wav")
        with wave.open(part, "wb") as w:
            w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            w.writeframes(data[start:end].tobytes())
        parts.append((part, [dict(c, start=c["start"]-start/rate,
                                  end=c["end"]-start/rate) for c in cues[i:j]]))
    return parts


def neural_take(texts, segments, voice, speed, work):
    """Retain cross-clause context and use local tempo control for the final read."""
    from . import providers as tts_providers
    paths, cues, factors = [], [], []
    fallback = False
    def record(first, stop):
        nonlocal fallback
        path = str(Path(work)/f"take_{first}_{stop}.wav")
        result = tts_providers.edge_tts_synthesize("".join(texts[first:stop]), path, voice=voice,
                                               speed=speed, word_only=True)
        if not result.get("ok"):
            raise RuntimeError(result.get("reason") or "在线口播不可用")
        folder = Path(work)/f"parts_{first}_{stop}"
        folder.mkdir()
        parts = split_context(path, texts[first:stop], result["word_times"], folder)
        if parts is None:
            fallback = True
            for j in range(first, stop):
                record(j, j+1)
            return
        for j, (file, marks) in enumerate(parts, first):
            from .phone_alignment import assess, prefer
            if segments[j].emphasis or segments[j].weak:
                original = assess(delivery.read(file), list(_accents(segments[j],marks)))
                if original["valid"] and original["cost"] > 1.5:
                    other = str(Path(work)/f"retry_{j}.wav")
                    try:
                        alt = tts_providers.edge_tts_synthesize(texts[j], other, voice=voice,
                                            speed=max(.5, speed*.95), word_only=True)
                        if alt.get("ok"):
                            candidate = alt.get("word_times") or []
                            complete = _spoken("".join(c.get("word","") for c in candidate))
                            if complete and complete == _spoken(texts[j]):
                                new = assess(delivery.read(other),list(_accents(segments[j],candidate)))
                                if prefer(original,new):
                                    file, marks = other, candidate
                    except (OSError, wave.Error, EOFError, ValueError, RuntimeError):
                        # A failed optional retry must not destroy the first usable take.
                        pass
            paths.append(file)
            cues.append(marks)
            factors.append(segments[j].speed)
    first = 0
    for i, text in enumerate(texts):
        if (i+1 == len(texts) or re.search(r"[。！？!?؟.]$", text.strip())
                or len("".join(texts[first:i+1])) >= 110):
            record(first, i+1)
            first = i+1
    return paths, cues, factors, fallback


def _accents(item, cues):
    """Only shape whole, aligned words. Never guess a time from character count."""
    clean = _spoken
    transcript = clean(item.text)
    aligned = {}
    cursor = 0
    for cue in cues:
        word = clean(str(cue.get("word", "")))
        start, end = cue.get("start"), cue.get("end")
        if not word or not isinstance(start, (float, int)) or not isinstance(end, (float, int)):
            continue
        at = transcript.find(word, cursor)
        if at < 0 or not 0 <= start < end <= 3600:
            continue
        cursor = at + len(word)
        aligned[at] = (cursor, start, end)
    used = set()
    for words, gain in ((item.emphasis, 2.2), (item.weak, -1.45)):
        for target in sorted(words, key=len, reverse=True):
            term = clean(target)
            if not term:
                continue
            for match in re.finditer(re.escape(term), transcript):
                pos = match.start()
                if pos not in aligned or used.intersection(range(pos, match.end())):
                    continue
                onset = aligned[pos][1]
                while pos in aligned and pos < match.end():
                    pos, _, offset = aligned[pos]
                if pos == match.end() and .035 < offset-onset < 3:
                    used.update(range(match.start(), pos))
                    yield onset, offset, gain, target
                    if gain > 0:
                        break


def _apply_accents(path, accents, strength):
    import numpy as np
    with wave.open(path, 'rb') as f:
        rate = f.getframerate()
        data = np.frombuffer(f.readframes(f.getnframes()), dtype='<i2').astype(float)
    for start, end, gain, _ in accents:
        fragment = data[round(start*rate):round(end*rate)]
        # Smooth attack/release protects consonants and adjacent syllables.
        envelope = np.sin(np.linspace(0, np.pi, len(fragment))) ** .8
        fragment *= 10 ** (gain*strength*envelope/20)
    data *= min(1., 32000/max(1., float(np.abs(data).max())))
    with wave.open(path, 'wb') as f:
        f.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        f.writeframes(data.astype('<i2').tobytes())


def _acoustic_filter(source, contour, strength, accents=(), phones=(), rhythm=None):
    """Measure speech boundaries before removing redundant provider tail silence."""
    import numpy as np
    with wave.open(source, 'rb') as wav:
        rate = wav.getframerate()
        raw = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(float)
        raw = raw.reshape(-1, wav.getnchannels()).mean(axis=1)
    duration = len(raw) / rate
    step = max(1, rate // 100)
    count = len(raw) // step
    if not count:
        return [], duration
    energy = np.sqrt(np.mean(raw[:count*step].reshape(count, step)**2, axis=1))
    active = np.flatnonzero(energy > max(100, float(energy.max()) * .025))
    if not len(active):
        return [], duration
    start = max(0, active[0] * .01 - .055)
    voiced_end = min(duration, (active[-1]+1) * .01)
    end = min(duration, voiced_end + .075)
    filters = [f'atrim=start={start:.5f}:end={end:.5f}', 'asetpts=PTS-STARTPTS']
    length = end-start
    vowels = [(m["vowel_ms"]/1000-start,m["end_ms"]/1000-start,m["gain_db"])
              for m in phones if m["gain_db"] and m["end_ms"]-m["vowel_ms"]>=65]
    if strength and (contour in ('rise','fall') or accents or vowels or rhythm) and voiced_end-start > .45:
        span = min(.42, (voiced_end-start)*.3)
        begin = voiced_end-start-span
        tail = {"rise": 95, "fall": -65}.get(contour, 0)
        points = {begin+span*i/8 for i in range(9)} if tail else set()
        for a, b, _, _ in accents:
            points.update(a-start+(b-a)*i/6 for i in range(7))
        for a,b,_ in vowels:
            points.update((a,(a+b)/2,b))
        if rhythm:
            points.update(np.linspace(0,voiced_end-start,13))
        commands = []
        for t in sorted(points):
            if not 0 <= t <= length:
                continue
            cents = tail * min(1., max(0., (t-begin)/span))
            for a, b, gain, _ in accents:
                if a < t+start < b:
                    cents += (42 if gain > 0 else -18)*np.sin(np.pi*(t+start-a)/(b-a))
            # Preserve lexical tones. Lengthen voiced nuclei, not plosives or word gaps.
            tempo = float(np.interp(t/(voiced_end-start),[0,.5,1],rhythm)) if rhythm else 1.
            for a,b,gain in vowels:
                if a<t<b:
                    tempo += (-.065 if gain>0 else .075)*strength*np.sin(np.pi*(t-a)/(b-a))
            if vowels or rhythm:
                commands.append(f'{t:.4f} rubberband@intonation tempo {tempo:.6f}')
            pitch = 2 ** (strength*cents/1200)
            commands.append(f'{t:.4f} rubberband@intonation pitch {pitch:.6f}')
        if not commands:
            return filters, length
        filters.append("asetnsamples=n=240:p=0")
        filters.extend(["asendcmd=c='"+';'.join(commands)+"'",
                        'rubberband@intonation=pitch=1:formant=preserved:pitchq=quality'])
    # Avoid clicks at provider joins without truncating the final phoneme.
    if not vowels and not rhythm:
        filters.append(f'afade=t=out:st={max(0,length-.012):.5f}:d=0.012')
    return filters, length
