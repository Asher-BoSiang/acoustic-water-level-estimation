"""Score exported Android/native replay trials against independent timed labels.

python evaluate_accuracy.py --trials PATH --truth ground_truth.csv --output scores
ground_truth.csv columns: trial,time_s,true_percent (optional status/note columns ignored).
Times refer to each trial's audio.wav; align external video first. Never infer labels
from predicted percentages or assume that the end of a recording is 100 percent.
"""
import argparse
import bisect
import csv
import json
import math
from pathlib import Path


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def load_trials(root):
    trials = {}
    for path in Path(root).rglob('estimates.csv'):
        with path.open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        rows = [r for r in rows if number(r.get('audio_time_s')) is not None]
        rows.sort(key=lambda r: float(r['audio_time_s']))
        trials[path.parent.name] = rows
    return trials


def evaluate(root, truth_path, output, tolerance=.05):
    if tolerance < 0:
        raise ValueError('Time tolerance must be nonnegative')
    trials = load_trials(root)
    with Path(truth_path).open(encoding='utf-8-sig', newline='') as f:
        labels = list(csv.DictReader(f))
    if not labels:
        raise ValueError('No measured ground-truth labels were provided')
    scores, measured = [], {}
    for line, label in enumerate(labels, 2):
        trial = label.get('trial', '').strip()
        t, actual = number(label.get('time_s')), number(label.get('true_percent'))
        if t is None or actual is None:
            continue  # Blank template rows are deliberately unscored.
        if t < 0 or not 0 <= actual <= 100:
            raise ValueError(f'Invalid measured label on line {line}')
        if trial not in trials:
            raise ValueError(f'Unknown trial on line {line}: {trial}')
        measured.setdefault(trial, []).append((t, actual))
        rows = trials[trial]
        times = [float(r['audio_time_s']) for r in rows]
        where = bisect.bisect_left(times, t)
        candidates = [i for i in (where-1, where) if 0 <= i < len(rows)]
        nearest = min(candidates, key=lambda i: abs(times[i]-t)) if candidates else None
        row = rows[nearest] if nearest is not None and abs(times[nearest]-t) <= tolerance else None
        estimate = number(row.get('estimated_percent')) if row else None
        error = estimate-actual if estimate is not None else None
        scores.append(dict(trial=trial,time_s=t,true_percent=actual,
            matched_time_s=times[nearest] if row else '',status=row.get('status','') if row else 'Unavailable',
            estimated_percent=estimate if estimate is not None else '',
            error_pp=error if error is not None else '',
            absolute_error_pp=abs(error) if error is not None else '',
            within_10_pp=abs(error)<=10 if error is not None else False))
    if not scores:
        raise ValueError('The ground-truth file contains only blank times; fill measured times before scoring')
    errors = [r['error_pp'] for r in scores if r['error_pp'] != '']
    warnings = []
    for trial, points in measured.items():
        events = [float(r['audio_time_s']) for r in trials[trial] if r.get('completion_event') == '1']
        # No interpolation across labels that decrease in volume or share a time.
        points.sort()
        if any(t1 <= t0 or p1 < p0 for (t0,p0),(t1,p1) in zip(points,points[1:])):
            raise ValueError(f'Ground-truth labels are not increasing in time/volume: {trial}')
        t = events[0] if events else None
        actual = None
        method = 'missing_warning' if t is None else 'unverified'
        if t is not None:
            for tp, pp in points:
                if abs(t-tp) <= 1e-9:
                    actual, method = pp, 'measured_at_event'
                    break
            if actual is None:
                for (t0,p0),(t1,p1) in zip(points,points[1:]):
                    if t0 <= t <= t1:
                        actual = p0+(p1-p0)*(t-t0)/(t1-t0)
                        method = 'interpolated_constant_flow_assumption'
                        break
        warnings.append(dict(trial=trial,first_warning_s=t,true_fill_at_warning=actual,
            method=method,inside_85_95=85<=actual<=95 if actual is not None else None))
    summary = dict(scored_checkpoints=len(scores),available_checkpoints=len(errors),
        unavailable_checkpoints=len(scores)-len(errors),
        availability_percent=100*len(errors)/len(scores),
        mae_pp=sum(abs(e) for e in errors)/len(errors) if errors else None,
        signed_bias_pp=sum(errors)/len(errors) if errors else None,
        max_absolute_error_pp=max(map(abs,errors)) if errors else None,
        checkpoints_within_10_pp=sum(bool(r['within_10_pp']) for r in scores),
        warnings=warnings,
        note='Errors are percentage points, not relative percent. Missing estimates are not successes. Interpolated warning labels require independently justified constant flow; unbracketed events are unverified.')
    output = Path(output); output.mkdir(parents=True,exist_ok=True)
    with (output/'checkpoint_errors.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(scores[0]));writer.writeheader();writer.writerows(scores)
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    return summary


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trials',required=True)
    parser.add_argument('--truth',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--tolerance',type=float,default=.05)
    args=parser.parse_args()
    print(json.dumps(evaluate(args.trials,args.truth,args.output,args.tolerance),ensure_ascii=False,indent=2))
