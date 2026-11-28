"""Evaluate a checkpoint on detector_v1 (val = held-out split) and list model-vs-label disagreements for MANUAL review.

Run: datasets\\.venv-cv\\Scripts\\python.exe -I datasets\\phase11\\evaluate.py --run datasets\\shelf_v1\\detector_v1\\runs\\baseline1
Never modifies annotations. Metrics: COCO-style AP (101-point) at IoU 0.5 and 0.5:0.95, precision/recall/F1 at fixed score
thresholds (greedy one-to-one matching at IoU>=0.5), and count errors (predicted - labelled boxes per image)."""
import argparse, csv, json, os, sys, collections
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DS = os.path.dirname(HERE)
ROOT = os.path.join(DS, 'shelf_v1', 'detector_v1')


def iou_matrix(a, b):
    if len(a) == 0 or len(b) == 0: return np.zeros((len(a), len(b)))
    ix = np.maximum(0, np.minimum(a[:, None, 2], b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0]))
    iy = np.maximum(0, np.minimum(a[:, None, 3], b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1]))
    inter = ix * iy
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-9)


def match_image(pred, scores, gt, thr):
    """Greedy by score; returns tp flags aligned with pred (sorted by score desc) and matched gt indices."""
    order = np.argsort(-scores); pred, scores = pred[order], scores[order]
    ious = iou_matrix(pred, gt); used = set(); tp = np.zeros(len(pred), bool); mg = {}
    for i in range(len(pred)):
        if ious.shape[1] == 0: break
        j = int(np.argmax(np.where([k in used for k in range(ious.shape[1])], -1, ious[i])))
        if ious[i, j] >= thr and j not in used: tp[i] = True; used.add(j); mg[i] = j
    return order, tp, mg


def average_precision(preds, gts, thr):
    allscore, alltp, ngt = [], [], sum(len(g) for g in gts.values())
    for k, (p, s) in preds.items():
        if len(p) == 0: continue
        order, tp, _ = match_image(p, s, gts[k], thr)
        allscore.append(s[order]); alltp.append(tp)
    if not allscore or ngt == 0: return 0.0
    sc = np.concatenate(allscore); tp = np.concatenate(alltp); o = np.argsort(-sc, kind='stable'); tp = tp[o]
    ctp = np.cumsum(tp); cfp = np.cumsum(~tp); rec = ctp / ngt; prec = ctp / np.maximum(ctp + cfp, 1)
    for i in range(len(prec) - 2, -1, -1): prec[i] = max(prec[i], prec[i + 1])
    pts = np.linspace(0, 1, 101); ap = 0.0
    for r in pts:
        idx = np.searchsorted(rec, r, side='left')
        ap += prec[idx] if idx < len(prec) else 0.0
    return ap / 101


def prf(preds, gts, score_thr, iou_thr=0.5):
    tp = fp = 0; ngt = sum(len(g) for g in gts.values())
    for k, (p, s) in preds.items():
        m = s >= score_thr; p, s = p[m], s[m]
        if len(p) == 0: continue
        _, t, _ = match_image(p, s, gts[k], iou_thr); tp += int(t.sum()); fp += int((~t).sum())
    fn = ngt - tp
    P = tp / (tp + fp) if tp + fp else 0.0; R = tp / ngt if ngt else 0.0
    return {'score_thr': score_thr, 'tp': tp, 'fp': fp, 'fn': fn, 'precision': round(P, 4), 'recall': round(R, 4), 'f1': round(2 * P * R / (P + R), 4) if P + R else 0.0}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--run', required=True); ap.add_argument('--ckpt', default='final.pt'); ap.add_argument('--tag', default='')
    a = ap.parse_args()
    from tv_frcnn import TorchvisionFasterRCNN
    det = TorchvisionFasterRCNN(os.path.join(a.run, a.ckpt))
    mapping = {r['batch_file']: r for r in csv.DictReader(open(os.path.join(ROOT, 'mapping.csv'), encoding='utf-8'))}
    out = {}; flags = []
    for split in ('val', 'train'):
        coco = json.load(open(os.path.join(ROOT, 'coco_%s.json' % split)))
        by = collections.defaultdict(list)
        for an in coco['annotations']:
            x, y, w, h = an['bbox']; by[an['image_id']].append([x, y, x + w, y + h])
        preds, gts, fix = {}, {}, {}
        for im in coco['images']:
            fn = im['file_name']
            d = det.detect(Image.open(os.path.join(ROOT, 'images', split, fn)), score_threshold=0.05)
            preds[fn] = (np.array([[t.x0, t.y0, t.x1, t.y1] for t in d], dtype=np.float32).reshape(-1, 4), np.array([t.score for t in d], dtype=np.float32))
            gts[fn] = np.array(by[im['id']], dtype=np.float32).reshape(-1, 4); fix[fn] = mapping[fn]['fixture']
        res = {'images': len(gts), 'gt_boxes': int(sum(len(g) for g in gts.values())),
               'AP50': round(average_precision(preds, gts, 0.5), 4),
               'AP50_95': round(float(np.mean([average_precision(preds, gts, t) for t in np.arange(0.5, 0.96, 0.05)])), 4),
               'AP75': round(average_precision(preds, gts, 0.75), 4),
               'prf': [prf(preds, gts, t) for t in (0.3, 0.5, 0.7, 0.9)]}
        best = max((prf(preds, gts, t) for t in np.arange(0.05, 0.96, 0.05)), key=lambda r: r['f1']); res['best_f1_threshold_OPTIMISTIC'] = best
        # count error at score >= 0.5
        errs = []; per = []
        for fn in gts:
            n_p = int((preds[fn][1] >= 0.5).sum()); n_g = len(gts[fn]); errs.append(n_p - n_g)
            per.append({'file': fn, 'fixture': fix[fn], 'labelled': n_g, 'predicted@0.5': n_p, 'error': n_p - n_g})
        e = np.array(errs); tot = sum(len(g) for g in gts.values())
        res['count'] = {'mean_abs_error_per_image': round(float(np.abs(e).mean()), 2), 'mean_signed_error': round(float(e.mean()), 2),
                        'total_predicted': int(sum(p['predicted@0.5'] for p in per)), 'total_labelled': int(tot),
                        'total_pct_error': round(100 * (sum(p['predicted@0.5'] for p in per) - tot) / tot, 1),
                        'images_within_5pct': int(sum(abs(p['error']) <= 0.05 * max(p['labelled'], 1) for p in per)),
                        'images_within_10pct': int(sum(abs(p['error']) <= 0.1 * max(p['labelled'], 1) for p in per)),
                        'images_within_20pct': int(sum(abs(p['error']) <= 0.2 * max(p['labelled'], 1) for p in per)),
                        'count_bias_pct': round(100 * float(e.sum()) / max(tot, 1), 1), 'per_image': per}
        out[split] = res
        # disagreements for manual review
        for fn in gts:
            p, s = preds[fn]; g = gts[fn]
            m = s >= 0.6; ps = p[m]; ss = s[m]
            ious = iou_matrix(ps, g)
            for i in range(len(ps)):
                if len(g) == 0 or ious[i].max() < 0.2:
                    flags.append({'split': split, 'file': fn, 'kind': 'possible_missed_product', 'score': round(float(ss[i]), 2), 'box': [round(float(v)) for v in ps[i]]})
            ious2 = iou_matrix(g, p[s >= 0.2]) if len(p) else np.zeros((len(g), 0))
            for j in range(len(g)):
                if ious2.shape[1] == 0 or ious2[j].max() < 0.3:
                    flags.append({'split': split, 'file': fn, 'kind': 'label_not_supported_by_model', 'box': [round(float(v)) for v in g[j]]})
        json.dump({k: (v[0].tolist(), v[1].tolist()) for k, v in preds.items()}, open(os.path.join(a.run, 'predictions_%s%s.json' % (split, a.tag)), 'w'))
    json.dump(out, open(os.path.join(a.run, 'metrics%s.json' % a.tag), 'w'), indent=1)
    json.dump(flags, open(os.path.join(a.run, 'model_vs_label_flags%s.json' % a.tag), 'w'), indent=1)
    for s in out:
        r = out[s]; print(s, {k: r[k] for k in ('images', 'gt_boxes', 'AP50', 'AP50_95', 'AP75')}); [print('  ', x) for x in r['prf']]
        print('  best-F1 (optimistic):', r['best_f1_threshold_OPTIMISTIC']); print('  count:', {k: v for k, v in r['count'].items() if k != 'per_image'})
    print('flags:', collections.Counter((f['split'], f['kind']) for f in flags))


if __name__ == '__main__':
    main()
