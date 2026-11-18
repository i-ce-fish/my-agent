"""本机向量编码（DEC-07）。

模型不可用时抛 EmbedError，由调用方显式降级为纯词法并打 `embed_degraded`，
不允许静默回退。
"""

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
DIM = 512

_model = None


class EmbedError(Exception):
    """模型加载或编码失败。"""


def available():
    """模型能否加载。导入缺失或权重下载失败都算不可用。"""
    try:
        _load()
    except EmbedError:
        return False
    return True


def _load():
    global _model
    if _model is not None:
        return _model
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        raise EmbedError("未安装 sentence-transformers") from None
    try:
        _model = SentenceTransformer(MODEL_NAME, device="cpu")
    except Exception as exc:  # 权重下载失败、缓存损坏等
        raise EmbedError(f"加载 {MODEL_NAME} 失败：{exc}") from None
    return _model


def encode(texts):
    """批量编码，返回 L2 归一化后的向量（list[list[float]]）。"""
    if not texts:
        return []
    model = _load()
    try:
        vectors = model.encode(list(texts), normalize_embeddings=True, batch_size=16)
    except Exception as exc:
        raise EmbedError(f"编码失败：{exc}") from None
    return [list(map(float, vector)) for vector in vectors]
