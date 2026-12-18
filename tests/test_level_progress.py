import mirrorgen.levels as L


def test_progress_counts_across_draws(monkeypatch):
    calls = []

    def fake_generate(config, seed, progress):
        progress(1, 200, "why")
        raise L.GenerationFailed("no", {"why": 1})

    monkeypatch.setattr(L, "generate", fake_generate)
    try:
        L.generate_level("Hard", "Normal", 4, 1, lambda *a: calls.append(a))
    except L.GenerationFailed:
        pass
    assert calls[0] == (1, L.DRAWS * 200, "why")
    assert calls[1] == (201, L.DRAWS * 200, "why")
