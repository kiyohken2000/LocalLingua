"""Thin wrappers around the local LLM runtimes (mlx-lm and llama.cpp).

Imports are lazy so that the engine starts (and tests run) without them.
"""

from __future__ import annotations

import gc
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Sampling:
    temperature: float = 0.0
    top_p: float = 1.0
    top_k: int = 0
    repetition_penalty: float = 1.0
    max_tokens: int = 1024


def _cut_at_stop(text: str, stops: list[str]) -> tuple[str, bool]:
    best = None
    for s in stops:
        i = text.find(s)
        if i >= 0 and (best is None or i < best):
            best = i
    if best is None:
        return text, False
    return text[:best], True


class MLXBackend:
    name = "mlx"

    def __init__(self, path: Path, trust_remote_code: bool = False):
        self.path = path
        self.trust_remote_code = trust_remote_code
        self.model = None
        self.tokenizer = None

    def load(self) -> None:
        from mlx_lm import load

        if self.trust_remote_code:
            # Model-bundled code (e.g. PLaMo's tokenizer) from the local model folder only
            self.model, self.tokenizer = load(str(self.path), trust_remote_code=True,
                                              tokenizer_config={"trust_remote_code": True})
        else:
            self.model, self.tokenizer = load(str(self.path))

    def unload(self) -> None:
        self.model = None
        self.tokenizer = None
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:
            pass

    def has_chat_template(self) -> bool:
        return bool(getattr(self.tokenizer, "chat_template", None))

    def render_chat(self, messages: list[dict], **template_kwargs) -> str:
        return self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, **template_kwargs
        )

    def complete(self, prompt: str, sampling: Sampling, stops: list[str] | None = None) -> str:
        from mlx_lm import stream_generate
        from mlx_lm.sample_utils import make_logits_processors, make_sampler

        sampler = make_sampler(temp=sampling.temperature, top_p=sampling.top_p, top_k=sampling.top_k)
        procs = make_logits_processors(repetition_penalty=sampling.repetition_penalty
                                       if sampling.repetition_penalty != 1.0 else None)
        stops = stops or []
        text = ""
        for resp in stream_generate(self.model, self.tokenizer, prompt, max_tokens=sampling.max_tokens,
                                    sampler=sampler, logits_processors=procs):
            text += resp.text
            if stops:
                cut, hit = _cut_at_stop(text, stops)
                if hit:
                    return cut
        return _cut_at_stop(text, stops)[0]

    def chat(self, messages: list[dict], sampling: Sampling, stops: list[str] | None = None, **kw) -> str:
        return self.complete(self.render_chat(messages, **kw), sampling, stops)


class LlamaCppBackend:
    name = "llamacpp"

    def __init__(self, path: Path, n_ctx: int = 8192):
        self.path = path
        self.n_ctx = n_ctx
        self.llm = None

    def load(self) -> None:
        from llama_cpp import Llama

        self.llm = Llama(model_path=str(self.path), n_ctx=self.n_ctx, n_gpu_layers=-1, verbose=False)

    def unload(self) -> None:
        if self.llm is not None:
            try:
                self.llm.close()
            except Exception:
                pass
        self.llm = None
        gc.collect()

    def has_chat_template(self) -> bool:
        return True

    def complete(self, prompt: str, sampling: Sampling, stops: list[str] | None = None) -> str:
        r = self.llm.create_completion(
            prompt,
            max_tokens=sampling.max_tokens,
            temperature=sampling.temperature,
            top_p=sampling.top_p,
            top_k=sampling.top_k,
            repeat_penalty=sampling.repetition_penalty,
            stop=stops or None,
        )
        return r["choices"][0]["text"]

    def chat(self, messages: list[dict], sampling: Sampling, stops: list[str] | None = None, **kw) -> str:
        r = self.llm.create_chat_completion(
            messages=messages,
            max_tokens=sampling.max_tokens,
            temperature=sampling.temperature,
            top_p=sampling.top_p,
            top_k=sampling.top_k,
            repeat_penalty=sampling.repetition_penalty,
            stop=stops or None,
        )
        return r["choices"][0]["message"]["content"]


def find_gguf(directory: Path, quant: str) -> Path | None:
    if directory.is_file():
        return directory
    if not directory.is_dir():
        return None
    files = sorted(directory.rglob("*.gguf"))
    for f in files:
        if quant.lower() in f.name.lower():
            return f
    return files[0] if files else None
