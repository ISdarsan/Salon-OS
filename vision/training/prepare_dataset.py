"""Phase 11 - batch 001: validate Label Studio annotations and build a reproducible detector dataset.

Reads the Label Studio SQLite database READ-ONLY (task + task_completion tables only), never writes to it.
Writes only under datasets/shelf_v1/detector_v1/ (git-ignored). Original images, manifests and annotations are untouched.

Run:  datasets\\.venv\\Scripts\\python.exe -I datasets\\phase11\\prepare_dataset.py
"""
import csv, json, os, shutil, sqlite3, hashlib, collections, datetime
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
DS = os.path.dirname(HERE)
BATCH = os.path.join(DS, 'shelf_v1', 'annotation_batch_001')
OUT = os.path.join(DS, 'shelf_v1', 'detector_v1')
DB = os.path.join(DS, 'label_studio', 'data', 'label_studio.sqlite3')
CLASS = 'product_unit'

con = sqlite3.connect('file:' + DB.replace('\\', '/') + '?mode=ro', uri=True)
tasks = {tid: json.loads(d) for tid, d in con.execute('select id, data from task')}
anns = collections.defaultdict(list)
for aid, tid, res, canc in con.execute('select id, task_id, result, was_cancelled from task_completion order by id'):
    anns[tid].append({'annotation_id': aid, 'cancelled': bool(canc), 'result': json.loads(res)})
con.close()

manifest = {r['batch_file']: r for r in csv.DictReader(open(os.path.join(BATCH, 'batch_manifest.csv'), encoding='utf-8'))}

# 1. immutable snapshot of the raw annotations (a copy; Label Studio data is left as is)
os.makedirs(os.path.join(OUT, 'raw'), exist_ok=True)
snap = {'taken': datetime.datetime.now().isoformat(timespec='seconds'), 'source': 'label_studio sqlite (read-only)',
        'tasks': [{'task_id': t, 'data': tasks[t], 'annotations': anns.get(t, [])} for t in sorted(tasks)]}
snap_path = os.path.join(OUT, 'raw', 'label_studio_batch001_snapshot.json')
json.dump(snap, open(snap_path, 'w', encoding='utf-8'), indent=1)

def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0, inter

problems = []      # hard problems (box excluded or file blocked)
suggestions = []   # manual-review suggestions (nothing is altered)
status = collections.Counter()
records, all_boxes = [], []
for split in ('train', 'val'):
    for sub in ('images', 'labels'):
        os.makedirs(os.path.join(OUT, sub, split), exist_ok=True)

for tid in sorted(tasks):
    d = tasks[tid]
    fn = d['filename']; m = manifest[fn]
    a_list = [a for a in anns.get(tid, []) if not a['cancelled']]
    skipped = [a for a in anns.get(tid, []) if a['cancelled']]
    if skipped: status['skipped'] += 1
    if len(a_list) == 0:
        status['no_annotation'] += 1; problems.append((fn, 'task has no submitted annotation')); continue
    if len(a_list) > 1: problems.append((fn, '%d submitted annotations; the newest is used' % len(a_list)))
    ann = a_list[-1]
    status['submitted'] += 1
    src = os.path.join(BATCH, 'images', fn)
    W, H = Image.open(src).size
    boxes = []
    for r in ann['result']:
        if r.get('type') != 'rectanglelabels':
            problems.append((fn, 'non-rectangle result %s ignored' % r.get('type'))); continue
        labs = r['value'].get('rectanglelabels', [])
        if labs != [CLASS]:
            problems.append((fn, 'unexpected label %s, box excluded' % labs)); continue
        if (r.get('original_width'), r.get('original_height')) != (W, H):
            problems.append((fn, 'annotation size %sx%s differs from image %sx%s' % (r.get('original_width'), r.get('original_height'), W, H)))
        v = r['value']
        if v.get('rotation', 0):
            problems.append((fn, 'rotated box excluded')); continue
        x0, y0 = v['x'] / 100 * W, v['y'] / 100 * H
        x1, y1 = x0 + v['width'] / 100 * W, y0 + v['height'] / 100 * H
        raw = (x0, y0, x1, y1)
        eps = 0.5
        if x0 < -eps or y0 < -eps or x1 > W + eps or y1 > H + eps:
            suggestions.append((fn, 'box extends outside image (clipped): %s' % [round(t) for t in raw]))
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        w, h = x1 - x0, y1 - y0
        if w < 2 or h < 2:
            problems.append((fn, 'zero/near-zero area box excluded (%.1fx%.1f px)' % (w, h))); continue
        boxes.append({'xyxy': (x0, y0, x1, y1), 'id': r['id']})
    # quality suggestions (nothing is modified)
    close = m['fixture'].startswith('closeup')
    for i, b in enumerate(boxes):
        x0, y0, x1, y1 = b['xyxy']; w, h = x1 - x0, y1 - y0
        area = w * h / (W * H)
        tag = '%s id=%s [%d,%d,%d,%d]' % (fn, b['id'], x0, y0, x1, y1)
        if min(w, h) < 12: suggestions.append((fn, 'very small box (%dx%d px) %s' % (w, h, b['id'])))
        if area > (0.6 if close else 0.12): suggestions.append((fn, 'implausibly large box %.0f%% of image %s' % (area * 100, b['id'])))
        ar = w / h
        if ar > 5 or ar < 0.15: suggestions.append((fn, 'extreme aspect ratio %.2f (shelf edge/structure?) %s' % (ar, b['id'])))
        if x0 <= 1 or y0 <= 1 or x1 >= W - 1 or y1 >= H - 1: suggestions.append((fn, 'touches image border (partial product?) %s' % b['id']))
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            o, inter = iou(boxes[i]['xyxy'], boxes[j]['xyxy'])
            ai = (boxes[i]['xyxy'][2] - boxes[i]['xyxy'][0]) * (boxes[i]['xyxy'][3] - boxes[i]['xyxy'][1])
            aj = (boxes[j]['xyxy'][2] - boxes[j]['xyxy'][0]) * (boxes[j]['xyxy'][3] - boxes[j]['xyxy'][1])
            if o > 0.8: suggestions.append((fn, 'near-duplicate boxes IoU %.2f (%s, %s)' % (o, boxes[i]['id'], boxes[j]['id'])))
            elif o > 0.45: suggestions.append((fn, 'heavy overlap IoU %.2f (%s, %s)' % (o, boxes[i]['id'], boxes[j]['id'])))
            elif inter / min(ai, aj) > 0.9: suggestions.append((fn, 'one box nested inside another (%s, %s)' % (boxes[i]['id'], boxes[j]['id'])))
    split = m['split']
    shutil.copy2(src, os.path.join(OUT, 'images', split, fn))
    lbl = os.path.join(OUT, 'labels', split, os.path.splitext(fn)[0] + '.txt')
    with open(lbl, 'w', newline='\n') as f:   # an empty file = explicit negative image (none occur in this batch)
        for b in boxes:
            x0, y0, x1, y1 = b['xyxy']
            f.write('0 %.6f %.6f %.6f %.6f\n' % ((x0 + x1) / 2 / W, (y0 + y1) / 2 / H, (x1 - x0) / W, (y1 - y0) / H))
    for b in boxes:
        x0, y0, x1, y1 = b['xyxy']
        all_boxes.append({'file': fn, 'split': split, 'fixture': m['fixture'], 'w': x1 - x0, 'h': y1 - y0, 'W': W, 'H': H})
    records.append({
        'batch_file': fn, 'original_filename': m['original_filename'], 'source_type': m['source_type'], 'source_video': m['source_video'],
        'frame_timestamp_s': m['frame_timestamp_s'], 'fixture': m['fixture'], 'split': split, 'label_studio_task_id': tid,
        'label_studio_annotation_id': ann['annotation_id'], 'width': W, 'height': H, 'n_boxes': len(boxes),
        'image_path': os.path.relpath(os.path.join(OUT, 'images', split, fn), DS), 'label_path': os.path.relpath(lbl, DS),
        'sha256': hashlib.sha256(open(src, 'rb').read()).hexdigest()})

with open(os.path.join(OUT, 'mapping.csv'), 'w', newline='', encoding='utf-8') as f:
    wr = csv.DictWriter(f, fieldnames=list(records[0])); wr.writeheader(); wr.writerows(records)

# COCO files (for the torchvision detector)
for split in ('train', 'val'):
    imgs, ann_out = [], []
    for r in [r for r in records if r['split'] == split]:
        iid = len(imgs) + 1
        imgs.append({'id': iid, 'file_name': r['batch_file'], 'width': r['width'], 'height': r['height']})
        for line in open(os.path.join(DS, r['label_path'])):
            _, cx, cy, w, h = map(float, line.split())
            bw, bh = w * r['width'], h * r['height']
            ann_out.append({'id': len(ann_out) + 1, 'image_id': iid, 'category_id': 1, 'iscrowd': 0,
                            'bbox': [round(cx * r['width'] - bw / 2, 2), round(cy * r['height'] - bh / 2, 2), round(bw, 2), round(bh, 2)],
                            'area': round(bw * bh, 2)})
    json.dump({'images': imgs, 'annotations': ann_out, 'categories': [{'id': 1, 'name': CLASS}]},
              open(os.path.join(OUT, 'coco_%s.json' % split), 'w'))

open(os.path.join(OUT, 'dataset.yaml'), 'w', newline='\n').write(
    'path: %s\ntrain: images/train\nval: images/val\nnames:\n  0: %s\n' % (OUT.replace('\\', '/'), CLASS))

# split integrity: no source video in both splits
vids = collections.defaultdict(set)
for r in records:
    if r['source_type'] == 'video': vids[r['source_video']].add(r['split'])
leak = {k: v for k, v in vids.items() if len(v) > 1}

# statistics
def stats(rows):
    if not rows: return {}
    a = sorted(r['w'] * r['h'] / (r['W'] * r['H']) * 100 for r in rows)
    hs = sorted(r['h'] / r['H'] * 100 for r in rows); ws = sorted(r['w'] / r['W'] * 100 for r in rows)
    q = lambda s, p: s[min(len(s) - 1, int(p * len(s)))]
    return {'boxes': len(rows), 'area_pct_median': round(q(a, .5), 2), 'area_pct_p05': round(q(a, .05), 3), 'area_pct_p95': round(q(a, .95), 2),
            'w_pct_median': round(q(ws, .5), 2), 'h_pct_median': round(q(hs, .5), 2)}
by_split = {s: stats([b for b in all_boxes if b['split'] == s]) for s in ('train', 'val')}
by_fix = {f: stats([b for b in all_boxes if b['fixture'] == f]) for f in sorted({b['fixture'] for b in all_boxes})}
img_by_split = collections.Counter(r['split'] for r in records)
fix_counts = collections.defaultdict(lambda: collections.Counter())
for r in records: fix_counts[r['fixture']][r['split']] += r['n_boxes']
sugg_kinds = collections.Counter(' '.join(s[1].split()[:2]) for s in suggestions)

report = {'status': dict(status), 'images': dict(img_by_split), 'boxes_total': len(all_boxes), 'problems': problems,
          'split_leak': {k: sorted(v) for k, v in leak.items()}, 'by_split': by_split, 'by_fixture': by_fix,
          'suggestion_kinds': dict(sugg_kinds), 'n_suggestions': len(suggestions)}
json.dump(report, open(os.path.join(OUT, 'validation_report.json'), 'w'), indent=1)
json.dump([{'file': f, 'note': n} for f, n in suggestions], open(os.path.join(OUT, 'review_suggestions.json'), 'w'), indent=1)
print(json.dumps(report, indent=1))
per_img = collections.Counter(s[0] for s in suggestions)
print('images with most suggestions:', per_img.most_common(8))
