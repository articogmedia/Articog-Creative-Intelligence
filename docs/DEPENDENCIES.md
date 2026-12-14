# Local media and OCR dependencies

License and compatibility checks recorded on 2026-12-14, before installation. These components run inference in the local worker; they do not call a paid inference API. First use downloads public model files into the local model cache. Keep that cache on private storage and pre-download the files during deployment if workers have no outbound network access.

## Runtime libraries

| Library | Version | License | Purpose | Source |
|---|---:|---|---|---|
| PySceneDetect (`scenedetect`) | 0.7.4 | BSD-3-Clause | Detect shot boundaries locally and select timestamped review frames. No model weights. | [PyPI metadata](https://pypi.org/project/scenedetect/0.7.4/), [license](https://github.com/Breakthrough/PySceneDetect/blob/main/LICENSE) |
| Faster Whisper (`faster-whisper`) | 1.2.1 | MIT | Run timestamped, multilingual speech transcription locally via CTranslate2. | [PyPI metadata](https://pypi.org/project/faster-whisper/1.2.1/), [license](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE) |
| PaddleOCR (`paddleocr`) | 3.8.0 | Apache-2.0 | Detect and recognize text locally, returning text polygons for placement checks. | [PyPI metadata](https://pypi.org/project/paddleocr/3.8.0/), [license](https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE) |
| PaddlePaddle (`paddlepaddle`, CPU) | 3.3.1 | Apache-2.0 | Local inference runtime required by PaddleOCR. PyPI publishes a Windows CPython 3.13 wheel. | [PyPI metadata and wheels](https://pypi.org/project/paddlepaddle/3.3.1/), [license](https://github.com/PaddlePaddle/Paddle/blob/develop/LICENSE) |

## Model files

Model repositories and immutable revisions inspected during the pre-install license audit. The license listed is the model repository's declared license, not a separate legal opinion.

| Model | Revision/version | License | Purpose | Source |
|---|---|---|---|---|
| `Systran/faster-whisper-small` | `536b0662742c02347bc0e980a01041f333bce120` | MIT | Multilingual speech transcription, including Hindi (`hi`) and Telugu (`te`); use the `small` model with CPU int8 inference. | [Model card and license](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) |
| `PaddlePaddle/PP-OCRv5_mobile_det` | `0d63e78e2b680928f6b1747d76a08db6e645efb7` | Apache-2.0 | Locate text polygons in sampled frames. | [Model card and license](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det/tree/0d63e78e2b680928f6b1747d76a08db6e645efb7) |
| `PaddlePaddle/PP-OCRv5_mobile_rec` | `682f20538d8c086cb2128e5cfac775e6c4904e85` | Apache-2.0 | Recognize the default English/Chinese/Japanese text path. | [Model card and license](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_rec/tree/682f20538d8c086cb2128e5cfac775e6c4904e85) |
| `PaddlePaddle/devanagari_PP-OCRv5_mobile_rec` | `99dcce6d196bd4aaf268c7a5c72c3cc9f3ea4932` | Apache-2.0 | Recognize Devanagari text for Hindi-language projects. | [Model card and license](https://huggingface.co/PaddlePaddle/devanagari_PP-OCRv5_mobile_rec/tree/99dcce6d196bd4aaf268c7a5c72c3cc9f3ea4932) |
| `PaddlePaddle/te_PP-OCRv5_mobile_rec` | `151ab3b1c2f2a058f07a944416b92e9eaec6bf36` | Apache-2.0 | Recognize Telugu text for Telugu-language projects. | [Model card and license](https://huggingface.co/PaddlePaddle/te_PP-OCRv5_mobile_rec/tree/151ab3b1c2f2a058f07a944416b92e9eaec6bf36) |

Runtime selections: Faster Whisper loads the `small` multilingual model; PaddleOCR selects the `PP-OCRv5_mobile_det` detector and English/default, Devanagari, or Telugu recognizer aliases according to the project language. These aliases download into their package-managed local caches on first use. The immutable Hugging Face revisions above document the models reviewed for licensing; package-managed aliases are not currently constrained to those exact revisions. Pre-warm/cache the models before deploying an offline worker, and re-check the upstream model card/license before changing the model family, alias, or package version.

PaddleOCR model-family and language references: [PP-OCRv5 multilingual models](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.en.md). Local model inference failures are recorded as incomplete checks; they are never converted into successful empty results.
