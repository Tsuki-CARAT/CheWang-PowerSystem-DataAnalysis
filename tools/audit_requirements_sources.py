"""Read-only source extraction for the course requirement audit."""
from pathlib import Path
import hashlib
import json
import re
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT.parents[1]
OUT = ROOT / 'delivery/requirements-audit'
NS = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    names = ['任务书.md', '01-可视化大屏实践课程-扩展要求.txt', '车桩网充电服务运行监测大屏-P1~P4系统讲解.pptx', '01-数据/00-数据部分.md', '01-数据/数据字典.md']
    manifest = []
    for name in names:
        path = COURSE / name
        manifest.append({'file': name, 'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        if path.suffix != '.pptx':
            content = path.read_text(encoding='utf-8-sig')
            (OUT / (path.stem + '-逐行.txt')).write_text('\n'.join(f'{i:04d} {line}' for i, line in enumerate(content.splitlines(), 1)), encoding='utf-8')
    deck = COURSE / names[2]
    slides = []
    with zipfile.ZipFile(deck) as archive:
        paths = sorted((n for n in archive.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)), key=lambda n: int(re.search(r'slide(\d+)\.xml', n)[1]))
        for path in paths:
            i = int(re.search(r'slide(\d+)\.xml', path)[1])
            tree = ET.fromstring(archive.read(path))
            paragraphs = [''.join(p.itertext()) for p in []]
            def text_of(xml):
                return '\n'.join(''.join(t.text or '' for t in p.findall('.//a:t', NS)) for p in xml.findall('.//a:p', NS))
            note = f'ppt/notesSlides/notesSlide{i}.xml'
            slides.append({'slide': i, 'text': text_of(tree), 'notes': text_of(ET.fromstring(archive.read(note))) if note in archive.namelist() else '', 'pictures': sum(1 for e in tree.iter() if e.tag.endswith('}pic'))})
    (OUT / 'ppt-slides.json').write_text(json.dumps(slides, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'PPT逐页内容.txt').write_text('\n\n'.join(f"## 第 {s['slide']} 页\n{s['text']}\n[备注]\n{s['notes']}" for s in slides), encoding='utf-8')
    (OUT / 'source-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Extracted {len(slides)} slides and {len(manifest)} source manifests to {OUT}')

if __name__ == '__main__':
    main()
