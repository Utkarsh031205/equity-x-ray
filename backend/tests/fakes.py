"""A fake of the google-genai SDK surface used by GeminiClient (models.generate_content / embed_content)."""
from __future__ import annotations

import json
from types import SimpleNamespace


def usage(inp=100, out=50):
    return SimpleNamespace(prompt_token_count=inp, candidates_token_count=out, thoughts_token_count=0,
                           total_token_count=inp + out)


class FakeResp:
    def __init__(self, text=None, function_calls=None, inp=100, out=50):
        self.text = text
        self.function_calls = [SimpleNamespace(name=c["name"], args=c.get("args", {}), id=c.get("id"))
                               for c in (function_calls or [])] or None
        parts = [SimpleNamespace(text=text)] if text else []
        self.candidates = [SimpleNamespace(content=SimpleNamespace(role="model", parts=parts,
                                                                   function_calls=self.function_calls))]
        self.usage_metadata = usage(inp, out)


def json_resp(obj, **kw) -> FakeResp:
    return FakeResp(text=json.dumps(obj), **kw)


class FakeModels:
    def __init__(self, handler=None, script=None, dim=768):
        self.handler, self.script, self.dim = handler, list(script or []), dim
        self.calls: list[dict] = []
        self.embed_calls = 0

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.script:
            item = self.script.pop(0)
        else:
            item = self.handler(model, contents, config)
        if isinstance(item, Exception):
            raise item
        return item

    def embed_content(self, model, contents, config):
        self.embed_calls += 1
        out = []
        for text in contents:
            # deterministic pseudo-embedding: bag of hashed words, so similar text -> similar vectors
            v = [0.0] * self.dim
            for w in str(text).lower().split():
                v[hash(w) % self.dim] += 1.0
            n = sum(x * x for x in v) ** 0.5 or 1.0
            out.append(SimpleNamespace(values=[x / n for x in v]))
        return SimpleNamespace(embeddings=out, usage_metadata=None)


class FakeSDK:
    def __init__(self, handler=None, script=None):
        self.models = FakeModels(handler, script)


def make_client(handler=None, script=None, **settings_overrides):
    from app.core.config import get_settings
    from app.llm.gemini_client import GeminiClient

    s = get_settings().model_copy(update={"llm_requests_per_minute": 10_000,
                                          "embedding_requests_per_minute": 10_000, **settings_overrides})
    sdk = FakeSDK(handler, script)
    return GeminiClient(settings=s, sdk_client=sdk, sleep=lambda _s: None), sdk
