"""Tests for embedding and upload logic with fake services (no Azure calls)."""

from types import SimpleNamespace

import pytest

from src.indexing import (
    IndexingError,
    batch_by_tokens,
    build_index,
    embed_chunks,
    sync_documents,
    to_search_document,
)


def make_chunk(number: int, tokens: int = 10, language: str = "en") -> dict:
    return {
        "id": f"{language}-article-{number}",
        "language": language,
        "articles": [number],
        "token_count": tokens,
        "text": f"text {number}",
    }


class FakeEmbedder:
    def __init__(self, fail_on_call: int | None = None, size: int = 2):
        self.calls: list[list[str]] = []
        self.fail_on_call = fail_on_call
        self.size = size

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        if len(self.calls) == self.fail_on_call:
            raise ConnectionError("network down")
        return [[float(text.split()[-1])] * self.size for text in texts]


class FakeSearchClient:
    def __init__(self, existing_ids: tuple[str, ...] = (), failing_id: str | None = None):
        self.ids = set(existing_ids)
        self.failing_id = failing_id

    def upload_documents(self, documents):
        self.ids |= {d["id"] for d in documents}
        return [
            SimpleNamespace(key=d["id"], succeeded=d["id"] != self.failing_id, error_message="bad")
            for d in documents
        ]

    def delete_documents(self, documents):
        self.ids -= {d["id"] for d in documents}
        return [SimpleNamespace(key=d["id"], succeeded=True, error_message=None) for d in documents]

    def search(self, **_):
        return [{"id": i} for i in sorted(self.ids)]


def embed(chunks, embedder, cache_path):
    return embed_chunks(chunks, embedder, "model", 2, cache_path, report=lambda _: None)


def test_batches_stay_under_the_token_limit_and_keep_order():
    chunks = [make_chunk(n, tokens) for n, tokens in enumerate([40, 50, 20, 150, 10], start=1)]
    batches = list(batch_by_tokens(chunks, max_tokens=100))
    assert [[c["articles"][0] for c in b] for b in batches] == [[1, 2], [3], [4], [5]]


def test_embeddings_match_their_chunks_and_are_cached(tmp_path):
    chunks = [make_chunk(1), make_chunk(2)]
    first, second = FakeEmbedder(), FakeEmbedder()
    assert embed(chunks, first, tmp_path / "cache.json") == [[1.0, 1.0], [2.0, 2.0]]
    # Reordered and extended: only the new chunk is paid for.
    result = embed([make_chunk(3), *reversed(chunks)], second, tmp_path / "cache.json")
    assert result == [[3.0, 3.0], [2.0, 2.0], [1.0, 1.0]]
    assert second.calls == [["text 3"]]


def test_interrupted_embedding_keeps_finished_batches(tmp_path):
    chunks = [make_chunk(1, 6000), make_chunk(2, 6000)]
    with pytest.raises(ConnectionError):
        embed(chunks, FakeEmbedder(fail_on_call=2), tmp_path / "cache.json")
    retry = FakeEmbedder()
    embed(chunks, retry, tmp_path / "cache.json")
    assert retry.calls == [["text 2"]]


def test_wrong_vector_size_raises(tmp_path):
    with pytest.raises(IndexingError, match="wrong number or size"):
        embed([make_chunk(1)], FakeEmbedder(size=3), tmp_path / "cache.json")


def test_chunk_over_model_limit_raises_before_paying(tmp_path):
    embedder = FakeEmbedder()
    with pytest.raises(IndexingError, match="en-article-1"):
        embed([make_chunk(1, tokens=9000)], embedder, tmp_path / "cache.json")
    assert embedder.calls == []


def test_text_goes_to_the_field_for_its_language():
    document = to_search_document(make_chunk(5, language="ar"), [0.1])
    assert document["text_ar"] == "text 5"
    assert "text" not in document
    assert "text_en" not in document
    assert document["articles"] == [5]


def test_sync_removes_documents_that_no_longer_exist():
    client = FakeSearchClient(existing_ids=("en-article-1", "old"))
    assert sync_documents(client, [make_chunk(1), make_chunk(2)]) == 1
    assert client.ids == {"en-article-1", "en-article-2"}


def test_failed_upload_is_reported():
    with pytest.raises(IndexingError, match="en-article-2"):
        sync_documents(FakeSearchClient(failing_id="en-article-2"), [make_chunk(1), make_chunk(2)])


def test_empty_upload_does_not_clear_the_index():
    client = FakeSearchClient(existing_ids=("en-article-1",))
    with pytest.raises(IndexingError, match="no chunks"):
        sync_documents(client, [])
    assert client.ids == {"en-article-1"}


def test_index_covers_every_chunk_field():
    fields = {field.name: field for field in build_index("test", 1536).fields}
    for name in ("language", "articles", "chapters", "source_file", "pages", "effective_date"):
        assert fields[name].filterable, name
    assert fields["text_ar"].analyzer_name == "ar.microsoft"
    assert fields["text_en"].analyzer_name == "en.microsoft"
    assert fields["embedding"].vector_search_dimensions == 1536
