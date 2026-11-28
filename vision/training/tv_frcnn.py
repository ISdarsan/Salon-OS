"""torchvision Faster R-CNN (ResNet-50 FPN v2) implementation of detector_api.Detector.

Code licence: torchvision is BSD-3-Clause. Weights: COCO-pretrained starting point from torchvision, then fine-tuned here
on the 27 train images of batch 001 (see PHASE11_BASELINE_REPORT.md for the licence note)."""
from __future__ import annotations

import torch
import torchvision
from torchvision.models.detection import fasterrcnn_resnet50_fpn_v2, FasterRCNN_ResNet50_FPN_V2_Weights
from torchvision.models.detection.faster_rcnn import FastRCNNPredictor
from torchvision.models.detection.rpn import AnchorGenerator
from torchvision.models.detection.transform import GeneralizedRCNNTransform
from torchvision.transforms.functional import to_tensor

from detector_api import Detection, DetectorInfo, register


class NoResizeTransform(GeneralizedRCNNTransform):
    """Normalise and batch only: the model sees pixels at the scale they are given (training crops and full photos alike)."""

    def resize(self, image, target=None):
        return image, target


def build_model(pretrained: bool = True, detections_per_img: int = 300) -> torch.nn.Module:
    weights = FasterRCNN_ResNet50_FPN_V2_Weights.COCO_V1 if pretrained else None
    model = fasterrcnn_resnet50_fpn_v2(weights=weights, weights_backbone=None,
                                       box_detections_per_img=detections_per_img, box_score_thresh=0.05,
                                       rpn_post_nms_top_n_test=1500, rpn_pre_nms_top_n_test=2000,
                                       box_batch_size_per_image=256)
    # smaller anchors: many product units are only ~15-60 px wide in the 2048 px frames (same anchors-per-location, so the pretrained RPN head loads)
    model.rpn.anchor_generator = AnchorGenerator(sizes=((16,), (32,), (64,), (128,), (256,)), aspect_ratios=((0.5, 1.0, 2.0),) * 5)
    in_feat = model.roi_heads.box_predictor.cls_score.in_features
    model.roi_heads.box_predictor = FastRCNNPredictor(in_feat, 2)  # background + product_unit
    t = model.transform
    model.transform = NoResizeTransform(t.min_size[0], t.max_size, t.image_mean, t.image_std)
    return model


class TorchvisionFasterRCNN:
    def __init__(self, checkpoint: str, device: str | None = None):
        self.device = torch.device(device or ('cuda' if torch.cuda.is_available() else 'cpu'))
        self.model = build_model(pretrained=False)
        with torch.serialization.safe_globals([torch.torch_version.TorchVersion]):  # our own checkpoint stores torch.__version__ in its config
            state = torch.load(checkpoint, map_location='cpu', weights_only=True)
        self.model.load_state_dict(state['model'] if 'model' in state else state)
        self.model.to(self.device).eval()
        self.info = DetectorInfo(name='torchvision-fasterrcnn-resnet50-fpn-v2', version=str(checkpoint),
                                 code_license='BSD-3-Clause (torchvision)',
                                 weights_license='COCO-pretrained torchvision weights fine-tuned locally; see baseline report')

    @torch.inference_mode()
    def detect(self, image, score_threshold: float = 0.5):
        x = to_tensor(image.convert('RGB')).to(self.device)
        out = self.model([x])[0]
        keep = out['scores'] >= score_threshold
        return [Detection(*map(float, b), float(s)) for b, s in zip(out['boxes'][keep].cpu(), out['scores'][keep].cpu())]


@register('torchvision-fasterrcnn')
def _factory(checkpoint: str, device: str | None = None):
    return TorchvisionFasterRCNN(checkpoint, device)
