"""Offline OCR. The two sessions are loaded once and used by the host's serial queue."""
import hashlib
import io
import sys
import threading
from pathlib import Path

from PIL import Image

MODELS = {
    'Det': ('PP-OCRv6_det_small.onnx', '090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f'),
    'Rec': ('PP-OCRv6_rec_small.onnx', '6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884'),
}


def assets():
    if hasattr(sys, '_MEIPASS'):
        return Path(sys._MEIPASS) / 'rapidocr'
    import rapidocr
    return Path(rapidocr.__file__).resolve().parent


def deny_download(*args, **kwargs):
    raise RuntimeError('离线 OCR 已禁止下载，请检查服务端内嵌资源')


def load_engine():
    root = assets()
    params = {
        'Global.use_cls': False,
        'Global.log_level': 'error',
        'Global.return_word_box': True,
        'EngineConfig.onnxruntime.intra_op_num_threads': 4,
        'EngineConfig.onnxruntime.use_cuda': False,
        'EngineConfig.onnxruntime.use_dml': False,
    }
    for stage, (filename, expected) in MODELS.items():
        path = root / 'models' / filename
        with path.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != expected:
                raise ValueError('离线模型校验失败 ' + filename)
        params[stage + '.model_path'] = str(path)
    for name in ('config.yaml', 'default_models.yaml'):
        if not (root / name).is_file():
            raise FileNotFoundError(name)

    # RapidOCR 3.10.1 routes all model, dictionary and visualization downloads
    # through this entry. Refuse them even if a future config requests a fallback.
    from rapidocr.utils.download_file import DownloadFile
    DownloadFile.run = staticmethod(deny_download)
    from rapidocr.main import RapidOCR
    import onnxruntime as ort
    ort.disable_telemetry_events()
    engine = RapidOCR(config_path=str(root / 'config.yaml'), params=params)
    det, rec = engine._load_det_model(), engine._load_rec_model()
    if any(model.session.session.get_providers() != ['CPUExecutionProvider'] for model in (det, rec)):
        raise RuntimeError('需要 ONNX Runtime CPU 执行器')
    if not rec.session.have_key() or not rec.session.get_character_list():
        raise RuntimeError('识别模型缺少内嵌字符表')
    return engine


def bounds(text, polygon):
    xs, ys = zip(*polygon)
    left, right = float(min(xs)), float(max(xs))
    return dict(text=text, x=left, cx=(left+right)/2, y=float(min(ys)), width=right-left)


def compact(text):
    return ''.join(text.split())


def make_lines(result):
    lines = []
    texts = result.txts or ()
    groups = getattr(result, 'word_results', None) or ()
    for i, raw in enumerate(texts):
        text = raw.strip()
        if not text:
            continue
        line = bounds(text, result.boxes[i])
        words = []
        if len(groups) == len(texts) and groups[i]:
            for item in groups[i]:
                if not isinstance(item, (tuple, list)) or len(item) != 3:
                    continue
                token, _, poly = item
                if token.strip() and poly is not None:
                    words.append(bounds(token.strip(), poly))
        # Never lose an anchor if character alignment dropped punctuation.
        if compact(''.join(w['text'] for w in words)) != compact(text):
            words = [line.copy()]
        lines.append(dict(**line, words=words))
    return sorted(lines, key=lambda p: (p['y'], p['x']))


class RapidOcrWorker:
    language = 'RapidOCR (PP-OCRv6 CPU)'

    def __init__(self):
        self.engine = None
        self.lock = threading.RLock()

    def start(self):
        with self.lock:
            if self.engine is None:
                self.engine = load_engine()

    def recognize_bytes(self, image_bytes):
        with self.lock:
            self.start()
            import numpy as np
            try:
                with Image.open(io.BytesIO(image_bytes)) as source:
                    rgb = source.convert('RGB')
            except (ValueError, OSError) as exc:
                return dict(ok=False, width=0, height=0, text='', lines=[], error=str(exc))
            if rgb.width > 1280:
                size = (1280, max(1, round(1280 * rgb.height / rgb.width)))
                rgb = rgb.resize(size, Image.Resampling.LANCZOS)
            result = self.engine(np.asarray(rgb), use_cls=False)
            lines = make_lines(result)
            return dict(ok=True, width=rgb.width, height=rgb.height,
                        text='\n'.join(line['text'] for line in lines), lines=lines)

    def close(self):
        with self.lock:
            self.engine = None
