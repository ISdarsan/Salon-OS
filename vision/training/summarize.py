import json, collections, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
run = sys.argv[1]
m = json.load(open(run + '/metrics.json')); fl = json.load(open(run + '/model_vs_label_flags.json'))
print('VAL per image:')
for p in m['val']['count']['per_image']: print('  ', p['file'][:40].ljust(40), p['fixture'].ljust(20), p['labelled'], p['predicted@0.5'], p['error'])
c = collections.Counter((f['split'], f['kind'], f['file']) for f in fl)
print('flags per file (val):'); [print('  ', k[1], k[2][:38], v) for k, v in sorted(c.items(), key=lambda x: -x[1]) if k[0] == 'val'][:20]
print('flags per file (train, top):'); [print('  ', k[1], k[2][:38], v) for k, v in sorted(c.items(), key=lambda x: -x[1])[:0]]
print('train top'); [print('  ', k[1], k[2][:38], v) for k, v in sorted(((k, v) for k, v in c.items() if k[0] == 'train'), key=lambda x: -x[1])[:8]]
# interface smoke test through the registry
import detector_api, tv_frcnn
from PIL import Image
d = detector_api.create('torchvision-fasterrcnn', checkpoint=run + '/final.pt')
img = Image.open('shelf_v1/detector_v1/images/val/' + m['val']['count']['per_image'][0]['file'])
out = d.detect(img, 0.5)
print('registry detector ok:', d.info.name, len(out), 'detections; first:', out[0])
