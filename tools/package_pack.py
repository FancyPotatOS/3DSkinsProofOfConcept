"""Package only runtime assets and instructions, leaving research/backups local."""
import argparse
from pathlib import Path
import hashlib
import json
import tempfile
import zipfile

if __package__:
    from .outer_fit import outer_fit_glsl, read_outer_padding
else:
    from outer_fit import outer_fit_glsl, read_outer_padding

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT/'dist'
DEFAULT_OUTPUT = DIST/'3dskins-26.3-poc.zip'
FITTED_OUTPUT = DIST/'3D-Skins-Fresh-Animations-Fit.zip'
OUTER_FIT = 'assets/skins3d/shaders/include/outer-fit.glsl'


def package(player_model=None, output=None):
    destination = Path(output or (FITTED_OUTPUT if player_model else DEFAULT_OUTPUT)).resolve()
    if destination.suffix.lower() != '.zip':
        raise ValueError('The output filename must end in .zip')
    if player_model and destination == player_model.resolve():
        raise ValueError('The output cannot overwrite the player model ZIP')
    padding = read_outer_padding(player_model) if player_model else None
    files = sorted((ROOT/'assets').rglob('*'))
    files = [p for p in files if p.is_file()]
    files += [ROOT/'pack.mcmeta', ROOT/'README.md', ROOT/'THIRD_PARTY_NOTICES.md',
              ROOT/'docs/skin-metadata.md']
    if (ROOT/'pack.png').exists():
        files.append(ROOT/'pack.png')
    runtime_files = [path.relative_to(ROOT).as_posix() for path in files]
    overrides = {OUTER_FIT: outer_fit_glsl(padding)} if padding is not None else {}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.zip', delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
            for path, name in zip(files, runtime_files):
                if name in overrides:
                    entry = zipfile.ZipInfo(name)
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(entry, overrides[name])
                else:
                    archive.write(path, name)
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None or set(runtime_files) != set(archive.namelist()):
                raise ValueError('Generated archive verification failed')
            for path, name in zip(files, runtime_files):
                expected = overrides[name] if name in overrides else path.read_bytes()
                if archive.read(name) != expected:
                    raise ValueError(f'Archive bytes differ from {name}')
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    report = {'archive':destination.name, 'files':len(files),
              'sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),
              'runtime_files':runtime_files}
    if padding is not None:
        report['outer_padding'] = padding
    elif destination == DEFAULT_OUTPUT:
        (DIST/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--player-model', type=Path, help='Read outer-layer padding from an EMF player ZIP')
    parser.add_argument('--output', type=Path, help='Destination ZIP path')
    args = parser.parse_args()
    try:
        report = package(args.player_model, args.output)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        parser.exit(1, f'Could not build 3D Skins: {error}\n')
    print(json.dumps({key:value for key,value in report.items() if key!='runtime_files'},indent=2))

if __name__=='__main__':
    main()
