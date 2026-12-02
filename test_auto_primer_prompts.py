import auto_primer_prompts
from auto_primer_prompts import PROMPTS


def test_pool_has_500_unique_nonempty():
    assert len(PROMPTS) == 500
    assert len(set(PROMPTS)) == 500
    assert all(p.strip() == p and p for p in PROMPTS)


def test_pool_keeps_original_five_first():
    assert PROMPTS[:5] == (
        "Write a hello world program in Python",
        "What is 2+2?",
        "Tell me a programmer joke",
        "What is the capital of France?",
        "Explain recursion in one sentence",
    )


def test_module_carries_mit_notice():
    with open(auto_primer_prompts.__file__, encoding="utf-8") as fh:
        src = fh.read()
    for needle in ("MIT License", "Copyright (c) 2025 snipeship & tombii",
                   "tombii/better-ccflare", "152c664"):
        assert needle in src
