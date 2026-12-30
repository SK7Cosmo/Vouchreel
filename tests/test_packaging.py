"""Release identity, packaging metadata and example delivery tests."""

import tomllib
from pathlib import Path

import vouchreel
from vouchreel.example import REQUIRED_EXAMPLE_FILES, example_directory


ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
SOURCE_EXAMPLE = ROOT / "examples"


def _pyproject():
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def test_package_version_matches_pyproject():
    project = _pyproject()["project"]
    assert project["version"] == vouchreel.__version__ == "0.2.0"


def test_package_identity_and_license_metadata():
    project = _pyproject()["project"]
    assert project["name"] == "vouchreel"
    assert project["description"] == "Evidence-first Workflow Intelligence"
    assert project["readme"] == "README.md"
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]
    assert project["requires-python"] == ">=3.12"
    assert project["authors"] == [
        {"name": "SK7Cosmo", "email": "skailash71998@gmail.com"},
    ]


def test_package_classifiers_and_urls():
    project = _pyproject()["project"]
    assert "Operating System :: Microsoft :: Windows" in project["classifiers"]
    assert "Programming Language :: Python :: 3.12" in project["classifiers"]
    assert project["urls"] == {
        "Homepage": "https://github.com/SK7Cosmo/Vouchreel",
        "Repository": "https://github.com/SK7Cosmo/Vouchreel",
        "Issues": "https://github.com/SK7Cosmo/Vouchreel/issues",
    }


def test_mit_license_file_present():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License\n")
    assert "Copyright (c) 2026 SK7Cosmo" in license_text
    assert "Permission is hereby granted, free of charge" in license_text
    assert 'THE SOFTWARE IS PROVIDED "AS IS"' in license_text


def test_console_entry_points_and_dependencies_retained():
    project = _pyproject()["project"]
    assert project["scripts"] == {
        "vouchreel": "vouchreel.cli:app",
        "vouchreel-gui": "vouchreel.app.__main__:main",
        "demoforge": "vouchreel.cli:app",
    }
    assert project["dependencies"] == [
        "playwright>=1.49",
        "pydantic>=2",
        "PyYAML>=6",
        "typer>=0.12",
        "Pillow>=10",
    ]
    assert project["optional-dependencies"] == {
        "ffmpeg": ["imageio-ffmpeg>=0.5"],
        "tts-sapi": ["pyttsx3>=2.99,<3"],
        "tts-sherpa": ["sherpa-onnx>=2.0.4,<3"],
        "gui": ["pywebview>=5"],
        "test": ["pytest>=8"],
    }


def test_sherpa_extra_is_optional_and_not_a_base_dependency():
    project = _pyproject()["project"]
    assert project["optional-dependencies"]["tts-sherpa"] == [
        "sherpa-onnx>=2.0.4,<3"
    ]
    assert all(
        "sherpa" not in dependency.lower()
        for dependency in project["dependencies"]
    )


_FORBIDDEN_MODEL_SUFFIXES = (
    ".onnx",
    ".bin",
    ".fst",
    ".pb",
    ".pt",
    ".pth",
    ".safetensors",
    ".gguf",
    ".tar",
    ".bz2",
    ".tgz",
    ".zip",
)
_FORBIDDEN_MODEL_NAMES = frozenset({"tokens.txt"})


def _is_model_asset(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in _FORBIDDEN_MODEL_NAMES
        or name.startswith("lexicon-")
        or name == "voices"
        or any(name.endswith(suffix) for suffix in _FORBIDDEN_MODEL_SUFFIXES)
    )


def test_model_assets_are_not_packaged_in_wheel_or_sdist_sources():
    setuptools = _pyproject()["tool"]["setuptools"]
    mapping = setuptools["package-dir"]
    package_data = setuptools["package-data"]

    for source_dir in mapping.values():
        package_root = ROOT / source_dir
        assert package_root.is_dir()
        for path in package_root.rglob("*"):
            if path.is_file():
                assert not _is_model_asset(path), (
                    f"TTS model asset must not be packaged: {path.relative_to(ROOT)}"
                )

    forbidden_pattern_tokens = (
        "onnx",
        "voices",
        "lexicon",
        "tokens",
        ".bin",
        ".fst",
        ".tar",
        ".bz2",
        ".zip",
    )
    for package, patterns in package_data.items():
        source_root = ROOT / mapping[package]
        for pattern in patterns:
            lowered = pattern.lower()
            assert not any(token in lowered for token in forbidden_pattern_tokens), (
                f"package-data must not include model assets: {package} {pattern!r}"
            )
            for path in source_root.glob(pattern):
                assert not _is_model_asset(path), (
                    f"package-data must not include model asset: "
                    f"{path.relative_to(ROOT)}"
                )

    manifest = ROOT / "MANIFEST.in"
    if manifest.is_file():
        manifest_text = manifest.read_text(encoding="utf-8").lower()
        for token in forbidden_pattern_tokens:
            assert token not in manifest_text, (
                f"MANIFEST.in must not include model assets: {token!r}"
            )


def test_example_packaging_mapping_uses_canonical_source():
    setuptools = _pyproject()["tool"]["setuptools"]
    assert setuptools["packages"] == [
        "vouchreel",
        "vouchreel.app",
        "vouchreel.examples",
        "vouchreel.examples.sample",
    ]
    assert setuptools["package-dir"] == {
        "vouchreel": "vouchreel",
        "vouchreel.app": "vouchreel/app",
        "vouchreel.examples": "examples",
        "vouchreel.examples.sample": "examples/sample",
    }
    assert setuptools["package-data"] == {
        "vouchreel.app": ["static/*", "static/assets/*"],
        "vouchreel.examples": ["*.yaml"],
        "vouchreel.examples.sample": ["*.html"],
    }
    assert not (ROOT / "vouchreel" / "examples").exists()


def test_packaged_example_matches_source_without_drift():
    setuptools = _pyproject()["tool"]["setuptools"]
    mapping = setuptools["package-dir"]
    package_data = setuptools["package-data"]
    packaged = {}
    for package, source_dir in mapping.items():
        if package in {"vouchreel", "vouchreel.app"}:
            continue
        for pattern in package_data[package]:
            for path in (ROOT / source_dir).glob(pattern):
                if path.is_file():
                    relative = path.relative_to(SOURCE_EXAMPLE).as_posix()
                    assert relative not in packaged
                    packaged[relative] = path

    assert sorted(packaged) == sorted(REQUIRED_EXAMPLE_FILES)
    directory = example_directory()
    assert directory.resolve() == SOURCE_EXAMPLE.resolve()
    for relative, source_path in packaged.items():
        packaged_path = directory / relative
        assert packaged_path.is_file()
        assert packaged_path.read_bytes() == source_path.read_bytes()
