"""Fine-tune the baseline detector on detector_v1 (27 train images). Local only; the final checkpoint is used (no model selection on val).

Run:  datasets\\.venv-cv\\Scripts\\python.exe -I datasets\\phase11\\train.py [--iters 1500] [--out datasets\\shelf_v1\\detector_v1\\runs\\baseline1]
"""
import argparse, json, math, os, random, sys, time
import numpy as np
import torch
from PIL import Image
from torchvision.transforms import ColorJitter
from torchvision.transforms.functional import to_tensor, hflip

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from tv_frcnn import build_model  # noqa: E402

DS = os.path.dirname(HERE)
ROOT = os.path.join(DS, 'shelf_v1', 'detector_v1')


def load_split(split):
    coco = json.load(open(os.path.join(ROOT, 'coco_%s.json' % split)))
    by = {}
    for a in coco['annotations']:
        x, y, w, h = a['bbox']; by.setdefault(a['image_id'], []).append([x, y, x + w, y + h])
    return [(os.path.join(ROOT, 'images', split, im['file_name']), np.array(by.get(im['id'], []), dtype=np.float32).reshape(-1, 4)) for im in coco['images']]


class CropSampler:
    """Random scale (0.6-1.3), horizontal flip, colour jitter and a 1024 px crop centred near a random box 70% of the time."""
    def __init__(self, items, crop=1024):
        self.items, self.crop = items, crop
        self.jitter = ColorJitter(0.3, 0.3, 0.3, 0.02)
        self.cache = {}

    def _img(self, p):
        if p not in self.cache: self.cache[p] = Image.open(p).convert('RGB')
        return self.cache[p]

    def sample(self, rng):
        p, boxes = rng.choice(self.items)
        img = self._img(p)
        s = rng.uniform(0.6, 1.3)
        W, H = int(img.width * s), int(img.height * s)
        img = img.resize((W, H), Image.BILINEAR)
        bx = boxes * s
        if rng.random() < 0.5:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
            bx = bx.copy(); bx[:, [0, 2]] = W - bx[:, [2, 0]]
        c = self.crop
        if len(bx) and rng.random() < 0.7:
            b = bx[rng.randrange(len(bx))]
            cx, cy = (b[0] + b[2]) / 2 + rng.uniform(-c / 3, c / 3), (b[1] + b[3]) / 2 + rng.uniform(-c / 3, c / 3)
            x0, y0 = int(cx - c / 2), int(cy - c / 2)
        else:
            x0, y0 = rng.randint(0, max(0, W - c)), rng.randint(0, max(0, H - c))
        x0 = min(max(0, x0), max(0, W - c)); y0 = min(max(0, y0), max(0, H - c))
        img = img.crop((x0, y0, x0 + min(c, W), y0 + min(c, H)))
        area0 = (bx[:, 2] - bx[:, 0]) * (bx[:, 3] - bx[:, 1]) if len(bx) else np.zeros(0)
        nb = bx - np.array([x0, y0, x0, y0], dtype=np.float32)
        nb[:, [0, 2]] = nb[:, [0, 2]].clip(0, img.width); nb[:, [1, 3]] = nb[:, [1, 3]].clip(0, img.height)
        area1 = (nb[:, 2] - nb[:, 0]) * (nb[:, 3] - nb[:, 1]) if len(nb) else np.zeros(0)
        keep = (area1 >= 0.5 * area0) & ((nb[:, 2] - nb[:, 0]) >= 4) & ((nb[:, 3] - nb[:, 1]) >= 4) if len(nb) else np.zeros(0, bool)
        nb = nb[keep]
        img = self.jitter(img)
        return to_tensor(img), {'boxes': torch.as_tensor(nb, dtype=torch.float32).reshape(-1, 4), 'labels': torch.ones(len(nb), dtype=torch.int64)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--iters', type=int, default=1500)
    ap.add_argument('--bs', type=int, default=2)
    ap.add_argument('--lr', type=float, default=0.01)
    ap.add_argument('--seed', type=int, default=1337)
    ap.add_argument('--out', default=os.path.join(ROOT, 'runs', 'baseline1'))
    ap.add_argument('--crop', type=int, default=1024)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    rng = random.Random(a.seed)
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    model = build_model(pretrained=True).to(dev)
    model.train()
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.SGD(params, lr=a.lr, momentum=0.9, weight_decay=5e-4)
    warm = 100
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda i: min(1, (i + 1) / warm) * 0.5 * (1 + math.cos(math.pi * i / a.iters)))
    scaler = torch.amp.GradScaler(enabled=dev.type == 'cuda')
    sampler = CropSampler(load_split('train'), a.crop)
    log = open(os.path.join(a.out, 'train_log.jsonl'), 'w')
    cfg = vars(a) | {'device': str(dev), 'torch': str(torch.__version__), 'gpu': torch.cuda.get_device_name(0) if dev.type == 'cuda' else None}
    json.dump(cfg, open(os.path.join(a.out, 'config.json'), 'w'), indent=1)
    t0 = time.time(); run = {}
    for it in range(1, a.iters + 1):
        batch = [sampler.sample(rng) for _ in range(a.bs)]
        imgs = [b[0].to(dev) for b in batch]; tg = [{k: v.to(dev) for k, v in b[1].items()} for b in batch]
        with torch.autocast(dev.type, enabled=dev.type == 'cuda'):
            losses = model(imgs, tg)
            loss = sum(losses.values())
        if not torch.isfinite(loss): print('non-finite loss, skipping', it); opt.zero_grad(); continue
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.unscale_(opt); torch.nn.utils.clip_grad_norm_(params, 10.0)
        scaler.step(opt); scaler.update(); sched.step()
        for k, v in losses.items(): run[k] = run.get(k, 0) + float(v)
        run['total'] = run.get('total', 0) + float(loss)
        if it % 25 == 0:
            rec = {'iter': it, 'lr': opt.param_groups[0]['lr'], 'sec': round(time.time() - t0)} | {k: round(v / 25, 4) for k, v in run.items()}
            run = {}; log.write(json.dumps(rec) + '\n'); log.flush(); print(rec, flush=True)
    torch.save({'model': model.state_dict(), 'config': cfg}, os.path.join(a.out, 'final.pt'))
    print('saved', os.path.join(a.out, 'final.pt'), 'seconds', round(time.time() - t0))


if __name__ == '__main__':
    main()
