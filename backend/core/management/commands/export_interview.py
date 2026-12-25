import json
from pathlib import Path

import numpy as np
import soundfile as sf
from django.core.management.base import BaseCommand, CommandError

from core.models import Interview


class Command(BaseCommand):
    help = ("Export one scored interview for the public start page: transcript, scores and audio, without names, contact "
            "details, resume, pictures or integrity data. Only use an interview whose participant agreed to it.")

    def add_arguments(self, p):
        p.add_argument('interview_id')
        p.add_argument('directory', help='for example ../frontend/public/interview')

    def handle(self, *a, interview_id, directory, **o):
        i = Interview.objects.filter(pk=interview_id).select_related('scorecard').first()
        if i is None or not hasattr(i, 'scorecard') or i.scorecard.status != 'ready':
            raise CommandError('That interview does not exist or has no scorecard yet.')
        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        for old in out.glob('*.ogg'):
            old.unlink()
        parts, tracks = [], []
        for r in i.recordings.all():
            with r.file.open('rb') as f:
                (out / f'{r.id}.ogg').write_bytes(f.read())
            tracks.append((r.offset_ms, *sf.read(out / f'{r.id}.ogg', dtype='float32')))
            parts.append({'id': str(r.id), 'offset_ms': r.offset_ms, 'duration_ms': r.duration_ms, 'size': r.size})
        card = i.scorecard
        (out / 'interview.json').write_text(json.dumps({
            'job': (i.plan.get('job') or {}).get('title', ''), 'summary': card.summary, 'recordings': parts,
            'competencies': i.plan.get('competencies', []), 'turns': list(i.turns.values('seq', 'speaker', 'text', 'offset_ms')),
            'peaks': _loudness(tracks),
            'scores': list(card.scores.values('competency', 'weight', 'score', 'rationale', 'evidence')),
        }, ensure_ascii=False, indent=1), encoding='utf-8')
        self.stdout.write(f'exported {len(parts)} recording(s) to {out}')


def _loudness(tracks, buckets: int = 420) -> list[list[float]]:
    """[[candidate, interviewer], ...] over the whole interview, for drawing the two voices."""
    total = max(offset / 1000 + len(x) / rate for offset, x, rate in tracks)
    out = np.zeros((buckets, 2))
    for offset, x, rate in tracks:
        at = np.minimum(buckets - 1, ((offset / 1000 + np.arange(len(x)) / rate) / total * buckets).astype(int))
        n = np.maximum(1, np.bincount(at, minlength=buckets))
        for side in (0, 1):
            out[:, side] = np.maximum(out[:, side], np.sqrt(np.bincount(at, weights=x[:, side] ** 2, minlength=buckets) / n))
    return out.round(3).tolist()
