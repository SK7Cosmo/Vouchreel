"""Explicit provider resolution for Vouchreel extension seams.

Providers are resolved only from objects supplied directly by the caller or
from explicit import specifications such as ``module:attribute`` or
``module.attribute``. There is no plugin discovery, entry-point lookup,
configuration-based selection or environment scanning. Resolving an import
specification imports and executes code with the caller's privileges, so only
trusted specifications should be supplied.
"""

from __future__ import annotations

import importlib
import inspect
from typing import Any

from .interfaces import (
    CaptureProvider,
    NarrationProvider,
    Renderer,
    VerificationCapture,
)


class ProviderError(RuntimeError):
    """Raised when an explicitly supplied provider cannot be resolved."""


def _valid_dotted_name(value: str) -> bool:
    return bool(value) and all(part.isidentifier() for part in value.split("."))


def _invalid_specification(label: str, text: str) -> ProviderError:
    return ProviderError(
        f"invalid {label} import specification {text!r}: "
        "expected 'module:attribute' or 'module.attribute'"
    )


def _parse_import_spec(spec: str, *, label: str) -> tuple[str, str]:
    text = spec.strip()
    if not text:
        raise ProviderError(f"A {label} import path is required.")
    if any(character.isspace() for character in text):
        raise _invalid_specification(label, text)
    if ":" in text:
        if text.count(":") != 1:
            raise _invalid_specification(label, text)
        module_name, attribute = text.split(":", 1)
        if not _valid_dotted_name(module_name) or not _valid_dotted_name(attribute):
            raise _invalid_specification(label, text)
        return module_name, attribute
    if "." in text:
        module_name, _, attribute = text.rpartition(".")
        if not _valid_dotted_name(module_name) or not _valid_dotted_name(attribute):
            raise _invalid_specification(label, text)
        return module_name, attribute
    if not _valid_dotted_name(text):
        raise _invalid_specification(label, text)
    return text, ""


def validate_provider(
    provider: Any,
    *,
    method: str,
    label: str = "provider",
    spec: str | None = None,
) -> Any:
    """Validate that a provider instance exposes the required callable method."""
    if (
        provider is not None
        and not inspect.isclass(provider)
        and callable(getattr(provider, method, None))
    ):
        return provider
    if spec is not None:
        raise ProviderError(
            f"{label} {spec!r} does not implement required callable method {method!r}"
        )
    raise ProviderError(
        f"invalid {label} object: {type(provider).__name__} does not implement "
        f"required callable method {method!r}"
    )


def _resolve_object(
    obj: Any,
    *,
    method: str,
    label: str,
    spec: str | None,
) -> Any:
    if spec is not None:
        target = f"{label} {spec!r}"
    else:
        name = getattr(obj, "__name__", None)
        target = f"{label} {name!r}" if isinstance(name, str) else f"{label} object"

    if inspect.isclass(obj):
        try:
            obj = obj()
        except Exception as error:
            raise ProviderError(
                f"cannot create {target}: constructor failed: {error}"
            ) from error
    elif not callable(getattr(obj, method, None)) and callable(obj):
        try:
            obj = obj()
        except Exception as error:
            raise ProviderError(
                f"cannot create {target}: factory failed: {error}"
            ) from error

    return validate_provider(obj, method=method, label=label, spec=spec)


def resolve_provider(
    spec: Any,
    *,
    method: str,
    label: str = "provider",
) -> Any:
    """Resolve a provider from an instance or an explicit import specification.

    A string specification may name a provider instance, a no-argument class
    or a no-argument callable factory. Bare module specifications also accept a
    module-level ``provider`` attribute when the module does not itself satisfy
    the required method. Existing provider instances, classes and callable
    factories may also be passed directly.
    """
    if not isinstance(spec, str):
        return _resolve_object(spec, method=method, label=label, spec=None)

    text = spec.strip()
    module_name, attribute = _parse_import_spec(text, label=label)
    try:
        module = importlib.import_module(module_name)
    except Exception as error:
        raise ProviderError(
            f"cannot import {label} module {module_name!r}: {error}"
        ) from error

    obj: Any = module
    if attribute:
        for part in attribute.split("."):
            try:
                obj = getattr(obj, part)
            except AttributeError as error:
                raise ProviderError(f"{label} {text!r} was not found") from error
    elif not callable(getattr(obj, method, None)):
        candidate = getattr(obj, "provider", None)
        if candidate is not None:
            obj = candidate

    return _resolve_object(obj, method=method, label=label, spec=text)


def resolve_narration_provider(spec: Any) -> NarrationProvider:
    return resolve_provider(spec, method="synthesize", label="narration provider")


def resolve_capture_provider(spec: Any) -> CaptureProvider:
    return resolve_provider(spec, method="capture", label="capture provider")


def resolve_verification_capture_provider(spec: Any) -> VerificationCapture:
    return resolve_provider(
        spec, method="capture", label="verification capture provider"
    )


def resolve_renderer(spec: Any) -> Renderer:
    return resolve_provider(spec, method="render", label="renderer")
