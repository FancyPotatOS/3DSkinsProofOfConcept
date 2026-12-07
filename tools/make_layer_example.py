"""Create a separate outline demo without replacing either input skin."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from editor.model import Document, FACES, face_size


def main():
    source = ROOT/'test-skins/WarpedStem-custom.png'
    document = Document.load_png(source)
    document.set_hollow_layers('body', False, True)
    for face in FACES:
        width, height = face_size('body', face, document.slim)
        for y in range(height):
            for x in range(width):
                document.paint_color('body', face, x, y, (16, 52, 56), outer=True)
    # Ordinary trouser cuffs demonstrate that visible outer artwork coexists
    # with the original head/arm voxel edits and the torso outline.
    for part in ('right_leg', 'left_leg'):
        document.set_mode(part, 'normal')
        for face in ('front', 'back', 'right', 'left'):
            width, height = face_size(part, face, document.slim)
            for y in range(height-2, height):
                for x in range(width):
                    document.paint_color(part, face, x, y, (60, 100, 104), outer=True)
    destination = ROOT/'test-skins/WarpedStem-outline.png'
    document.export_png(destination)
    print(destination.relative_to(ROOT))


if __name__ == '__main__':
    main()
