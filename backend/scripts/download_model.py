"""Download the language model used for search by meaning (about 130 MB).

Usage: python -m scripts.download_model
"""

import hashlib
import sys

import httpx

from app.services.embeddings import MODEL_DIR, MODEL_FILE, TOKENIZER_FILE


# A fixed version, so every machine produces the same vectors.
SOURCE = (
    "https://huggingface.co/sentence-transformers/"
    "paraphrase-multilingual-MiniLM-L12-v2/resolve/"
    "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
)
SHA256 = {
    "model_qint8_arm64.onnx": (
        "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672"
    ),
    "model_quint8_avx2.onnx": (
        "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f"
    ),
    "tokenizer.json": (
        "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8"
    ),
}


def download(path: str, name: str) -> None:
    target = MODEL_DIR / name

    if target.exists():
        print(f"{name}: already downloaded")
        return

    partial = target.with_name(name + ".partial")
    digest = hashlib.sha256()

    with (
        httpx.stream(
            "GET", f"{SOURCE}/{path}", follow_redirects=True, timeout=60
        ) as response,
        partial.open("wb") as file,
    ):
        response.raise_for_status()
        for chunk in response.iter_bytes():
            digest.update(chunk)
            file.write(chunk)

    if digest.hexdigest() != SHA256[name]:
        partial.unlink()
        sys.exit(f"{name}: the download is damaged or has changed. Try again.")

    # Only a complete, checked file ever gets the real name.
    partial.replace(target)
    print(f"{name}: downloaded")


def main() -> None:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    download(TOKENIZER_FILE, TOKENIZER_FILE)
    download(f"onnx/{MODEL_FILE}", MODEL_FILE)


if __name__ == "__main__":
    main()
