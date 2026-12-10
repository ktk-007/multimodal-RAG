from app.ingest.common import chunk_text, table_to_html, table_to_markdown


def test_chunk_sizes_and_overlap():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 60 for i in range(20))
    chunks = chunk_text(text, 500, 100)
    assert len(chunks) > 5
    assert all(len(c) <= 700 for c in chunks)
    assert "Paragraph 19" in chunks[-1]


def test_short_text_single_chunk():
    assert chunk_text("hello world", 500, 50) == ["hello world"]


def test_table_render():
    rows = [["a", "b"], ["1", "x|y"]]
    md = table_to_markdown(rows)
    assert md.splitlines()[0] == "| a | b |" and "x\\|y" in md
    assert table_to_html(rows).startswith("<table><thead><tr><th>a</th>")
