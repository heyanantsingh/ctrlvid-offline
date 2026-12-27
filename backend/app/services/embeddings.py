"""Turns text into vectors whose closeness reflects similar meaning.

Runs on this machine: no text is sent anywhere.
"""

import platform
import re
from collections.abc import Sequence
from pathlib import Path
from threading import Lock

import numpy as np
import onnxruntime
from tokenizers import Tokenizer


MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
# Imports nothing of the app, so that the Dockerfile only has to download the
# model again if this file changes.
MODEL_DIR = Path(__file__).resolve().parents[3] / ".models" / MODEL_NAME
TOKENIZER_FILE = "tokenizer.json"
# The same weights, stored for the instructions each processor has.
MODEL_FILE = (
    "model_qint8_arm64.onnx"
    if platform.machine().lower() in {"arm64", "aarch64"}
    else "model_quint8_avx2.onnx"
)
DESCRIPTION_LENGTH = 300
LINKS_AND_TAGS = re.compile(r"https?://\S+|[#@]\S+")


class ModelMissingError(Exception):
    """The model files haven't been downloaded."""


class Embedder:
    def __init__(self, directory: Path = MODEL_DIR) -> None:
        model, tokenizer = directory / MODEL_FILE, directory / TOKENIZER_FILE

        if not (model.exists() and tokenizer.exists()):
            raise ModelMissingError(
                "Run: python -m scripts.download_model"
            )

        # The file also sets padding and the 128-token limit the model was
        # trained with; anything after that is ignored.
        self._tokenizer = Tokenizer.from_file(str(tokenizer)).compile()

        options = onnxruntime.SessionOptions()
        # Leave most of the processor for everything else.
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            str(model), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {item.name for item in self._session.get_inputs()}

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        """Return one unit-length vector per text. Blocks while computing."""
        encoded = self._tokenizer.encode_batch(list(texts))
        ids = np.array([item.ids for item in encoded], dtype=np.int64)
        mask = np.array(
            [item.attention_mask for item in encoded], dtype=np.int64
        )
        feeds = {
            "input_ids": ids,
            "attention_mask": mask,
            "token_type_ids": np.zeros_like(ids),
        }
        tokens = self._session.run(
            None, {k: v for k, v in feeds.items() if k in self._inputs}
        )[0]

        # The model's own recipe: average the words, ignoring padding.
        weights = mask[..., None].astype(np.float32)
        vectors = (tokens * weights).sum(axis=1) / weights.sum(axis=1)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


_embedder: Embedder | None = None
_loading = Lock()


def get_embedder() -> Embedder:
    """Load the model once. It takes a moment and about 700 MB of memory."""
    global _embedder

    with _loading:
        if _embedder is None:
            _embedder = Embedder()

    return _embedder


def embed_query(query: str) -> np.ndarray:
    return get_embedder().embed([query])[0]


def embed_videos(videos: Sequence[tuple[str, str | None]]) -> np.ndarray:
    """Return one vector per (title, description).

    Titles say what a video is about; descriptions add the plot, but also a
    lot of clutter. Averaging the title's vector with one of both together
    found more of the right videos than either did alone.
    """
    embedder = get_embedder()
    titles = embedder.embed([title for title, _ in videos])
    full = embedder.embed(
        [f"{title}. {_clean(text)}" for title, text in videos]
    )
    vectors = titles + full
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def embed_passages(texts: Sequence[str]) -> np.ndarray:
    """Return one vector per transcript passage.

    Adding the video's title, or splitting passages further, found no more of
    the right ones.
    """
    return get_embedder().embed(texts)


def _clean(description: str | None) -> str:
    """Keep the opening of a description, without links and hashtags."""
    text = LINKS_AND_TAGS.sub("", description or "")
    return " ".join(text.split())[:DESCRIPTION_LENGTH]
