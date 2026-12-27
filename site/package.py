"""Export the checked course to a reproducible ZIP or a Windows kit directory."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from check_course import chapters, examples


GENERATED = {'index.html', 'practice.html', 'coding.html', 'lab.html', 'course.html', 'compiler.html', 'comparison.html',
             'reference.html', 'benchmarks.html', 'checkout.html', 'release.html', 'search.js', 'lab/lab.js', '.nojekyll'}
STATIC = ('app.js', 'style.css', 'workshop.png', 'lab/lab.css', 'projects/checkout.md', 'projects/release.md')
PLAY_GENERATED = {'play.html', 'demos/search.html', 'demos/sync.html', 'play/frontend.js', 'play/clang.js',
                  'play/editor.js', 'play/editor-NOTICES.txt'}
PLAY_STATIC = ('play/editor.css', 'play/clang-NOTICES.txt', 'play/frontend-NOTICES.txt')
ASSETS = ('assets/sakust-avatar.svg', 'assets/sakust-social-preview.png')


def reports():
    base = ROOT / 'benchmarks/results'
    article = (ROOT / 'docs/comparison.ru.md').read_text('utf-8')
    revision = re.search(r'\[Сборка ([0-9a-f]{7})\]', article)[1]
    manifest = json.loads((base / 'runs.json').read_bytes())[revision]['sha256']
    files = {}
    for name, digest in manifest.items():
        if not re.fullmatch(r'[a-z]+-(linux|windows)\.json', name):
            raise ValueError('Unexpected report name')
        path = base / revision / name
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Report SHA-256 mismatch for ' + name)
        files['reports/' + name] = path
    return files


def inventory(site, solutions):
    # Use the chapter sources as a third reference. A truncated export must not
    # agree with an equally incomplete copy of the site.
    pages = chapters()
    programs = {label + '.sak': code.encode() for page in pages for label, code, _, _ in examples(page)}
    if not programs or programs.keys() != {p.name for p in solutions.glob('*.sak')}:
        raise ValueError('Missing or unexpected solutions in check_course.py --export')
    sources = {name: ROOT / 'site' / name for name in STATIC}
    sources.update({name: ROOT / name for name in ASSETS})
    sources.update(reports())
    for folder in ('lab', 'lab/answers'):
        sources.update({folder + '/' + p.name: p for p in (ROOT / 'site' / folder).glob('*.sak')})
    sources.update({'solutions/' + name: solutions / name for name in programs})
    has_editor = (site / 'play.html').is_file()
    if has_editor:
        sources.update({name: ROOT / 'site' / name for name in PLAY_STATIC})
    names = GENERATED | {p.stem + '.html' for p in pages} | sources.keys()
    if has_editor:
        names |= PLAY_GENERATED
    actual = {p.relative_to(site).as_posix() for p in site.rglob('*') if p.is_file()}
    actual -= {'.sakust-site', 'lab/fragment.html'}
    if names != actual:
        raise ValueError(f'Unexpected or missing course assets: {sorted(actual ^ names)}')
    root = site.resolve(strict=True)
    for name in sorted(names):
        path = site / name
        if not path.resolve(strict=True).is_relative_to(root) or path.is_symlink():
            raise ValueError('Asset outside the generated course: ' + name)
        if name in PLAY_GENERATED and not path.stat().st_size:
            raise ValueError('Empty editor asset: ' + name)
        if name in sources and path.read_bytes() != sources[name].read_bytes():
            raise ValueError('Changed course asset: ' + name)
        if name.startswith('solutions/') and path.read_bytes() != programs[path.name]:
            raise ValueError('Solution differs from the chapter: ' + name)
    return sorted(names)


def package(site, solutions, destination, *, directory=False):
    if any(destination.resolve().is_relative_to(folder.resolve()) for folder in (site, solutions)):
        raise ValueError('Choose a new path outside the course and solution directories')
    names = inventory(site, solutions)
    if directory:
        destination.mkdir(parents=True, exist_ok=False)
        for name in names:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((site / name).read_bytes())
        if inventory(destination, solutions) != names or any(
                (site / n).read_bytes() != (destination / n).read_bytes() for n in names):
            raise ValueError('Export verification failed')
        print('PASS unpacked course:', len(names), 'files')
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    # The source and generated files have different timestamps on each checkout.
    with ZipFile(destination, 'x') as archive:
        for name in names:
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, (site / name).read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(destination) as archive:
        if archive.namelist() != names or any(archive.read(n) != (site / n).read_bytes() for n in names):
            raise ValueError('Archive verification failed')
    print('PASS course ZIP:', len(names), 'files, sha256', sha256(destination.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site', type=Path, help='new full output from site/build.mjs')
    parser.add_argument('solutions', type=Path, help='output from tools/check_course.py --export')
    parser.add_argument('destination', type=Path, help='new path outside the input directories')
    parser.add_argument('--directory', action='store_true', help='export an unpacked copy instead of a ZIP')
    args = parser.parse_args()
    package(args.site, args.solutions, args.destination, directory=args.directory)
