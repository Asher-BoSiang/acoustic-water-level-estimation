"""Extract provided pouring clips and replay the same C++ models as Android.
Requires FFmpeg (or imageio-ffmpeg) and the built replay_audio native executable.
"""
import argparse
import csv
import json
import shutil
import subprocess
import wave
from pathlib import Path


def run(videos, output, replay, ffmpeg=None):
    if not ffmpeg:
        ffmpeg=shutil.which('ffmpeg')
    if not ffmpeg:
        import imageio_ffmpeg
        ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    summary=[]
    for video in videos:
        video=Path(video);folder=output/video.stem;folder.mkdir(exist_ok=True)
        kind='Tapered' if 'V杯' in video.stem else 'Cylinder'
        audio=folder/'audio.wav'
        subprocess.run([str(ffmpeg),'-hide_banner','-loglevel','error','-copyts','-start_at_zero','-i',str(video),
            '-map','0:a:0','-vn','-af','aresample=48000:async=1:first_pts=0','-ac','1','-ar','48000',
            '-c:a','pcm_s16le','-y',str(audio)],check=True)
        raw=folder/'input.pcm'
        with wave.open(str(audio),'rb') as f:
            duration=f.getnframes()/f.getframerate();raw.write_bytes(f.readframes(f.getnframes()))
        subprocess.run([str(replay),str(raw),kind,str(folder/'estimates.csv')],check=True)
        raw.unlink()
        with (folder/'estimates.csv').open(encoding='utf-8') as f:
            rows=list(csv.DictReader(f))
        available=[r for r in rows if r['estimated_percent']]
        events=[float(r['audio_time_s']) for r in rows if r['completion_event']=='1']
        meta=dict(source_video=str(video.resolve()),cup_type=kind,noise='quiet' if video.stem.startswith('安靜') else 'noisy',
            sample_rate=48000,opening_radius_m=.05,wall_angle_deg=97 if kind=='Tapered' else 90,
            note='C++ replay uses the same models but continues through the full clip after the warning; the live app stops at its warning. Verify video/audio time alignment before scoring.')
        (folder/'metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
        summary.append(dict(trial=video.stem,cup_type=kind,noise=meta['noise'],duration_s=duration,
            availability_percent=100*len(available)/max(1,len(rows)),
            first_estimate_s=float(available[0]['audio_time_s']) if available else '',
            last_available_percent=float(available[-1]['estimated_percent']) if available else '',
            first_warning_s=events[0] if events else ''))
        print(summary[-1],flush=True)
    with (output/'replay_summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(summary[0]));w.writeheader();w.writerows(summary)
    truth=output/'ground_truth_template.csv'
    if not truth.exists():
        with truth.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f);w.writerow(['trial','time_s','true_percent'])
            for s in summary:
                for percent in (20,40,60,80):w.writerow([s['trial'],'',percent])
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('videos',nargs='+');p.add_argument('--output',required=True);p.add_argument('--replay',required=True);p.add_argument('--ffmpeg')
    a=p.parse_args();run(a.videos,a.output,Path(a.replay).resolve(),a.ffmpeg)
