"""Build a local visual QA report for manually reviewing batch 001 labels. READ-ONLY on all inputs.

Inputs (all existing): detector_v1/raw snapshot, review_suggestions.json, runs/<run>/predictions_*.json + model_vs_label_flags.json,
mapping.csv, shelf_v1/manifest.csv. Output only under detector_v1/label_review/. Never touches Label Studio, labels, images or the split.

Run: datasets\\.venv\\Scripts\\python.exe -I datasets\\phase11\\review_report.py [--run datasets\\shelf_v1\\detector_v1\\runs\\baseline1]
"""
import argparse, csv, html, json, os, re, collections
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
DS = os.path.dirname(HERE)
ROOT = os.path.join(DS, 'shelf_v1', 'detector_v1')
ap = argparse.ArgumentParser(); ap.add_argument('--run', default=os.path.join(ROOT, 'runs', 'baseline1')); a = ap.parse_args()
OUT = os.path.join(ROOT, 'label_review'); IM = os.path.join(OUT, 'images'); CR = os.path.join(OUT, 'crops')
for d in (OUT, IM, CR): os.makedirs(d, exist_ok=True)
LS = 'http://127.0.0.1:8080/projects/1/data?task='

GREEN, BLUE, RED, ORANGE, MAGENTA, YELLOW = (40, 200, 70), (50, 120, 255), (235, 30, 30), (255, 150, 0), (230, 40, 200), (255, 230, 0)
try: FONT = ImageFont.truetype('arial.ttf', 22)
except Exception: FONT = ImageFont.load_default()

mapping = {r['batch_file']: r for r in csv.DictReader(open(os.path.join(ROOT, 'mapping.csv'), encoding='utf-8'))}
manifest = {r['output_file']: r for r in csv.DictReader(open(os.path.join(DS, 'shelf_v1', 'manifest.csv'), encoding='utf-8'))}
snap = json.load(open(os.path.join(ROOT, 'raw', 'label_studio_batch001_snapshot.json')))
idbox, gt = {}, collections.defaultdict(list)     # LS region id -> (file, xyxy); file -> [xyxy]
for t in snap['tasks']:
    fn = t['data']['filename']; ann = t['annotations'][-1]
    for r in ann['result']:
        v = r['value']; W, H = r['original_width'], r['original_height']
        b = [v['x'] / 100 * W, v['y'] / 100 * H, (v['x'] + v['width']) / 100 * W, (v['y'] + v['height']) / 100 * H]
        idbox[r['id']] = (fn, b); gt[fn].append(b)
preds = {}
for s in ('train', 'val'):
    for k, (b, sc) in json.load(open(os.path.join(a.run, 'predictions_%s.json' % s))).items(): preds[k] = (b, sc)
model_flags = json.load(open(os.path.join(a.run, 'model_vs_label_flags.json')))
geo = json.load(open(os.path.join(ROOT, 'review_suggestions.json')))

# ---- collect flags: dict(file) -> list of {kind, box(es), note}
flags = collections.defaultdict(list)
for f in model_flags:
    if f['kind'] == 'possible_missed_product':
        flags[f['file']].append({'kind': 'missed', 'box': f['box'], 'note': 'model confident (%.2f), no label here' % f['score']})
    else:
        flags[f['file']].append({'kind': 'unsupported', 'box': f['box'], 'note': 'label with no model support'})
KIND = {'extreme': 'extreme_aspect', 'very': 'tiny', 'touches': 'border', 'heavy': 'overlap', 'one': 'nested', 'implausibly': 'large', 'near-duplicate': 'duplicate'}
for g in geo:
    ids = [t for t in re.findall(r'[A-Za-z0-9_-]{10}', g['note']) if t in idbox]
    kind = KIND.get(g['note'].split()[0], 'other')
    if not ids: continue
    boxes = [idbox[i][1] for i in ids]
    x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes); x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
    flags[g['file']].append({'kind': kind, 'box': [x0, y0, x1, y1], 'note': g['note'].rsplit(' ', 1)[0] if len(ids) == 1 else g['note']})

WEIGHT = {'missed': 2.0, 'unsupported': 2.0, 'overlap': 2.0, 'nested': 2.0, 'duplicate': 3.0, 'large': 2.0, 'extreme_aspect': 1.0, 'tiny': 0.5, 'border': 0.5, 'other': 0.5}
LABEL = {'missed': 'Possible missed product', 'unsupported': 'Label the model does not support', 'overlap': 'Heavily overlapping boxes', 'nested': 'Box nested inside another',
         'extreme_aspect': 'Extreme aspect ratio (shelf edge or upright?)', 'tiny': 'Very small box', 'border': 'Box touches image border (partial product?)',
         'large': 'Implausibly large box', 'duplicate': 'Near-duplicate boxes', 'other': 'Other'}
COLOR = {'missed': RED, 'unsupported': ORANGE, 'overlap': MAGENTA, 'nested': MAGENTA, 'duplicate': MAGENTA, 'large': MAGENTA, 'extreme_aspect': YELLOW, 'tiny': YELLOW, 'border': YELLOW, 'other': YELLOW}
INSPECT = {'missed': 'Is there a real product in the red box? If yes, add a box; if it is a reflection, sign or shelf, leave it.',
           'unsupported': 'Is the orange box really a product, and tight on it? Delete or fix it if it is a shelf, sign, gap or very blurry.',
           'overlap': 'Two boxes cover mostly the same area. Keep one box per product; delete the duplicate or resize both.',
           'nested': 'One box lies inside another. Usually the big box is wrong (a group) or the small one is extra.',
           'extreme_aspect': 'A very thin box is often a shelf upright or edge. Delete it unless it is a real product seen edge-on.',
           'tiny': 'Box under 12 px. Delete if no product is visible, or enlarge to the visible product.',
           'border': 'Box at the image edge. Keep it if at least about a quarter of the unit shows and the box ends at the edge; delete if almost nothing shows.',
           'large': 'Very large box. It should surround one product only.', 'duplicate': 'Same box drawn twice. Delete one.', 'other': 'Check this box.'}

def scale_for(img): return min(1.0, 1800 / max(img.size))

def draw_box(d, b, col, w, s=1.0):
    d.rectangle([b[0] * s, b[1] * s, b[2] * s, b[3] * s], outline=col, width=w)

def overlay(fn, mode):
    img = Image.open(os.path.join(ROOT, 'images', mapping[fn]['split'], fn)).convert('RGB')
    s = scale_for(img)
    if s < 1: img = img.resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    if mode == 'model':
        for b, sc in zip(*preds[fn]):
            if sc >= 0.5: draw_box(d, b, BLUE, 2, s)
    for b in gt[fn]: draw_box(d, b, GREEN, 2, s)
    n = 0
    for f in sorted(flags[fn], key=lambda f: -WEIGHT[f['kind']]):
        n += 1
        if mode == 'labels' and f['kind'] in ('missed', 'unsupported'): continue
        if mode == 'model' and f['kind'] not in ('missed', 'unsupported'): continue
        draw_box(d, f['box'], COLOR[f['kind']], 5, s)
        d.text((f['box'][0] * s + 3, max(0, f['box'][1] * s - 24)), str(n), fill=COLOR[f['kind']], font=FONT, stroke_width=2, stroke_fill=(0, 0, 0))
    p = os.path.join(IM, '%s_%s.jpg' % (os.path.splitext(fn)[0], mode)); img.save(p, quality=85)
    return os.path.relpath(p, OUT).replace('\\', '/')

def crop(fn, n, f):
    img = Image.open(os.path.join(ROOT, 'images', mapping[fn]['split'], fn)).convert('RGB')
    b = f['box']; w, h = b[2] - b[0], b[3] - b[1]; pad = max(60, 1.2 * max(w, h))
    cx0, cy0, cx1, cy1 = max(0, b[0] - pad), max(0, b[1] - pad), min(img.width, b[2] + pad), min(img.height, b[3] + pad)
    c = img.crop((int(cx0), int(cy0), int(cx1), int(cy1)))
    z = max(1.0, min(4.0, 480 / max(c.size)))
    c = c.resize((int(c.width * z), int(c.height * z)), Image.LANCZOS); d = ImageDraw.Draw(c)
    sh = lambda bb: [(bb[0] - cx0) * z, (bb[1] - cy0) * z, (bb[2] - cx0) * z, (bb[3] - cy0) * z]
    for bb, sc in zip(*preds[fn]):
        if sc >= 0.5 and bb[2] > cx0 and bb[0] < cx1 and bb[3] > cy0 and bb[1] < cy1: d.rectangle(sh(bb), outline=BLUE, width=2)
    for bb in gt[fn]:
        if bb[2] > cx0 and bb[0] < cx1 and bb[3] > cy0 and bb[1] < cy1: d.rectangle(sh(bb), outline=GREEN, width=2)
    d.rectangle(sh(b), outline=COLOR[f['kind']], width=4)
    p = os.path.join(CR, '%s_%02d.jpg' % (os.path.splitext(fn)[0], n)); c.save(p, quality=88)
    return os.path.relpath(p, OUT).replace('\\', '/')

# ---- rank
rows = []
for fn, fl in flags.items():
    kinds = collections.Counter(f['kind'] for f in fl)
    score = sum(WEIGHT[k] * c for k, c in kinds.items()) + (2 if mapping[fn]['split'] == 'val' else 0)
    rows.append((score, fn, kinds))
rows.sort(key=lambda r: (-r[0], r[1]))
pm = {k: v for k, v in manifest.items()}

checklist = []; sections = []
for rank, (score, fn, kinds) in enumerate(rows, 1):
    m = mapping[fn]; ls = LS + m['label_studio_task_id']
    lab_img, mod_img = overlay(fn, 'labels'), overlay(fn, 'model')
    items = []
    for n, f in enumerate(sorted(flags[fn], key=lambda f: -WEIGHT[f['kind']]), 1):
        items.append((n, f, crop(fn, n, f)))
    why = '; '.join('%d x %s' % (c, LABEL[k].lower()) for k, c in kinds.most_common())
    look = ' / '.join(dict.fromkeys(INSPECT[k] for k, _ in kinds.most_common(3)))
    checklist.append({'priority': rank, 'filename': fn, 'split': m['split'], 'label_studio_task_id': m['label_studio_task_id'], 'fixture': m['fixture'],
                      'labelled_boxes': m['n_boxes'], 'flags': sum(kinds.values()), 'reason': why, 'inspect': look, 'open_in_label_studio': ls})
    sec = ['<section id="i%d"><h2>#%d %s <small>%s &middot; %s &middot; task %s &middot; %s boxes</small></h2>' % (rank, rank, html.escape(fn), m['split'].upper(), html.escape(m['fixture']), m['label_studio_task_id'], m['n_boxes']),
           '<p><b>Why:</b> %s<br><b>Inspect:</b> %s<br><a href="%s" target="_blank">Open task %s in Label Studio</a></p>' % (html.escape(why), html.escape(look), ls, m['label_studio_task_id']),
           '<div class="pair"><figure><img loading="lazy" src="%s"><figcaption>Your labels (green) + geometry flags (magenta/yellow). Numbers match the list below.</figcaption></figure>' % lab_img,
           '<figure><img loading="lazy" src="%s"><figcaption>Labels (green) vs model &ge;0.5 (blue). Red = model sees a product, no label. Orange = label model does not support.</figcaption></figure></div>' % mod_img,
           '<div class="crops">']
    for n, f, c in items:
        sec.append('<figure><img loading="lazy" src="%s"><figcaption><b>%d</b> %s<br>%s</figcaption></figure>' % (c, n, html.escape(LABEL[f['kind']]), html.escape(f['note'])))
    sec.append('</div></section>'); sections.append('\n'.join(sec))

with open(os.path.join(OUT, 'checklist.csv'), 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=list(checklist[0])); w.writeheader(); w.writerows(checklist)

md = ['# Label review checklist — batch 001 (generated; suggestions only)', '',
      'Tick each image after you have looked at it in Label Studio. Open `index.html` in this folder for overlays and zoomed crops. Colours: green = your label, blue = model, red = model sees a product with no label, orange = label the model does not support, magenta = overlap/nested, yellow = tiny/thin/border.', '',
      '| Done | # | Image | Split | Task | Why review | What to inspect |', '|---|---|---|---|---|---|---|']
for c in checklist:
    md.append('| [ ] | %d | %s | %s | [%s](%s) | %s | %s |' % (c['priority'], c['filename'], c['split'], c['label_studio_task_id'], c['open_in_label_studio'], c['reason'], c['inspect'].replace('|', '/')))
open(os.path.join(OUT, 'REVIEW_CHECKLIST.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')

toc = ''.join('<li><a href="#i%d">#%d %s</a> <span class="%s">%s</span> &ndash; %d flags</li>' % (c['priority'], c['priority'], html.escape(c['filename']), c['split'], c['split'], c['flags']) for c in checklist)
page = '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Batch 001 label review</title>
<style>body{font:15px system-ui,sans-serif;margin:16px;background:#fafafa;color:#222}img{max-width:100%%}.pair{display:flex;gap:12px;flex-wrap:wrap}.pair figure{flex:1 1 45%%;margin:0}
.crops{display:flex;gap:10px;flex-wrap:wrap;margin-top:8px}.crops figure{margin:0;width:240px;font-size:12px}section{background:#fff;border:1px solid #ddd;border-radius:8px;padding:12px;margin:18px 0}
small{color:#666;font-weight:400}.val{color:#b45309}.train{color:#166534}figcaption{font-size:12px;color:#555}</style></head><body>
<h1>Batch 001 label review</h1><p>Local only. Suggestions only: nothing here changes your annotations. %d images flagged, ranked by priority (validation images get a bonus because their labels decide the honest score). Model: baseline1 (trained on the train split only).</p>
<ol>%s</ol>%s</body></html>''' % (len(checklist), toc, '\n'.join(sections))
open(os.path.join(OUT, 'index.html'), 'w', encoding='utf-8').write(page)
print('flagged images:', len(checklist), 'val:', sum(c['split'] == 'val' for c in checklist), 'train:', sum(c['split'] == 'train' for c in checklist))
print('flag totals:', dict(collections.Counter(f['kind'] for fl in flags.values() for f in fl)))
for c in checklist[:10]: print(c['priority'], c['filename'], c['split'], c['flags'], c['reason'])
