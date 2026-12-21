# Windows GUI, one file. Do not collect the entire RapidOCR models directory.
from pathlib import Path
from importlib.util import find_spec

base = Path(SPECPATH)
src = base / 'server'
rapid = Path(find_spec('rapidocr').origin).parent
data = [(str(src/name), '.') for name in ('index.html','app.js','app.css')]
data += [(str(rapid/name), 'rapidocr') for name in ('config.yaml','default_models.yaml')]
# The recognition ONNX file carries its own character table in model metadata.
data += [(str(rapid/'models'/f'PP-OCRv6_{stage}_small.onnx'), 'rapidocr/models')
         for stage in ('det','rec')]
exclude = ['playwright','docx','lxml','PIL.AvifImagePlugin','PIL._avif',
           'PIL.WebPImagePlugin','PIL._webp','rapidocr.inference_engine.pytorch',
           'rapidocr.inference_engine.paddle','rapidocr.inference_engine.openvino',
           'rapidocr.inference_engine.tensorrt','rapidocr.inference_engine.mnn',
           'onnxruntime.tools','onnxruntime.quantization','onnxruntime.transformers']
a = Analysis([str(src/'main.pyw')],pathex=[str(src)],datas=data,
             hiddenimports=['onnxruntime','rapidocr.inference_engine.onnxruntime'],
             excludes=exclude)
# Only in-memory RGB input is used. OpenCV's optional video codec is unnecessary.
a.binaries = [e for e in a.binaries if 'opencv_videoio_ffmpeg' not in e[0].lower()]
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,a.binaries,a.datas,[],name='DirectorServer',console=False,upx=False)
