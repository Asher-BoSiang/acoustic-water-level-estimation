"""Check the direct runner without command-line arguments or exported data."""

import soundfile as sf
from test_water_level import synthetic_pour, SAMPLE_RATE
import run_prototype


def test_runner_reads_audio_and_only_saves_plot(tmp_path, monkeypatch, capsys):
    samples = synthetic_pour(duration=5, onset=1.1)
    source = tmp_path / "test.wav"
    sf.write(source, samples, SAMPLE_RATE)
    original = source.read_bytes()
    output = tmp_path / "output"
    monkeypatch.setattr(run_prototype, "AUDIO_DIRECTORY", tmp_path)
    monkeypatch.setattr(run_prototype, "AUDIO_FILENAME", source.name)
    monkeypatch.setattr(run_prototype, "OUTPUT_DIRECTORY", output)
    monkeypatch.setattr(run_prototype, "REALTIME", True)
    sleeps = []
    monkeypatch.setattr(run_prototype.time, "sleep", sleeps.append)
    rows = run_prototype.run()
    assert any(r.estimated_percent is not None for r in rows)
    assert rows[-1].time_s <= len(samples) / SAMPLE_RATE
    assert source.read_bytes() == original
    assert [p.name for p in output.iterdir()] == ["test_estimates.png"]
    assert "Tracking | approx." in capsys.readouterr().out
    assert sleeps and all(t >= 0 for t in sleeps)
