# Audio Repair

De-bleed + noise cleanup orchestrator. Turns a single audio file into a
stage list - highpass 80 Hz -> de-ess -> RNNoise noise reduction -> optional
demucs vocal isolation - where every stage is an exact command plus a
one-line human explanation. Stdlib only.

## Quick start

```
python audio_repair.py check                              # detect ffmpeg/sox/rnnoise/demucs
python audio_repair.py plan take.wav --mode voice         # print the stage pipeline
python audio_repair.py plan take.wav --noise-profile room.rnnn
python audio_repair.py plan take.wav --duration 3         # sample 3s as the noise reference
python audio_repair.py repair take.wav --dry-run          # print, don't run
python audio_repair.py repair take.wav --mode voice --out take_clean.wav
python audio_repair.py profile take.wav 2 5               # sox noiseprof / ffmpeg snippet
```

## Stages

1. `highpass=f=80` - removes rumble, hum and sub-bass bleed
2. de-ess via a sibilance-band compressor - tames S/T harshness
3. `arnndn` RNNoise - `--noise-profile` gives an rnnn model directly;
   otherwise a `--duration` (default: first 5s, capped by the file length
   probed from ffprobe) is sampled as the noise reference
4. `demucs --two-stems=vocals` only when `--mode voice`

`repair` runs the chain stage-by-stage and stops on the first failure;
`--dry-run` prints it instead.

## Tests

```
python -m unittest discover -s tests -v
```

Network-free: `which`, probing and the exec runner are injected or mocked.
