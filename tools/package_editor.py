"""Create the portable editor source ZIP without session data or caches."""
from pathlib import Path
import json
import zipfile
import hashlib

ROOT=Path(__file__).resolve().parents[1]

def package():
    paths=[ROOT/'Start Skin Editor.cmd',ROOT/'docs/skin-metadata.md',ROOT/'tools/validate_editor_layers.py']
    paths.extend(ROOT/'editor'/name for name in
        ('__init__.py','app.py','model.py','preview.py','launch.py','requirements.txt','README.md','test_model.py','test_preview.py'))
    output=ROOT/'dist/3dskins-editor.zip'
    output.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path,path.relative_to(ROOT).as_posix())
        example=ROOT/'test-skins/WarpedStem-custom.png'
        if example.exists():
            archive.write(example,'examples/WarpedStem-custom.png')
        outline=ROOT/'test-skins/WarpedStem-outline.png'
        if outline.exists():
            archive.write(outline,'examples/WarpedStem-outline.png')
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        for path in paths:
            assert archive.read(path.relative_to(ROOT).as_posix())==path.read_bytes()
    print(json.dumps({'archive':str(output.relative_to(ROOT)),
        'sha256':hashlib.sha256(output.read_bytes()).hexdigest()},indent=2))

if __name__=='__main__':
    package()
