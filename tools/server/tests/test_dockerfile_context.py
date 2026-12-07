"""Regression: the server Dockerfile must copy every local path dependency.

The root ``Cargo.toml`` patches ``whisper-rs-sys`` to the committed
``third_party/whisper-rs-sys`` copy. Cargo resolves that patch while loading
the workspace, before compiling anything, so a Docker build whose context
omits the directory fails immediately with::

    failed to load source for dependency `whisper-rs-sys`
    Unable to update /app/third_party/whisper-rs-sys

That is a build-context bug, not a code bug: keep the Dockerfile's ``COPY``
set in sync with ``[patch.crates-io]``. Hermetic — no Docker daemon needed.
"""
import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DOCKERFILE = REPO / "tools" / "server" / "Dockerfile"
CARGO = REPO / "Cargo.toml"

COPY = re.compile(r"^\s*COPY\s+(?!--from)(?P<sources>.+?)\s+(?P<dest>\S+)\s*$")
BUILDER_BASE = re.compile(r"^ARG BUILDER_BASE=rust:(?P<major>\d+)\.(?P<minor>\d+)\s*$", re.M)


def patch_paths():
    """Every local path declared under ``[patch.crates-io]``."""
    data = tomllib.loads(CARGO.read_text(encoding="utf-8"))
    patches = data.get("patch", {}).get("crates-io", {})
    paths = [
        value["path"]
        for value in patches.values()
        if isinstance(value, dict) and value.get("path")
    ]
    assert paths, "expected at least one local [patch.crates-io] path"
    return paths


def copy_sources():
    """COPY sources in build order (external ``--from`` copies excluded)."""
    sources = []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        match = COPY.match(line)
        if match:
            sources.extend(match.group("sources").split())
    return sources


def covers(source: str, path: str) -> bool:
    source = source.rstrip("/")
    path = path.rstrip("/")
    return path == source or path.startswith(source + "/")


def test_local_path_dependencies_are_copied_into_the_build_context():
    sources = copy_sources()
    for path in patch_paths():
        assert (REPO / path).exists(), "patch path does not exist: %s" % path
        assert any(covers(source, path) for source in sources), (
            "tools/server/Dockerfile never COPYs %r, so Cargo cannot resolve "
            "[patch.crates-io]; COPY the directory into the builder. "
            "COPY sources: %s" % (path, sources)
        )


def test_committed_build_manifests_are_copied():
    sources = copy_sources()
    for name in ("Cargo.toml", "Cargo.lock"):
        assert (REPO / name).is_file(), "missing committed %s" % name
        assert name in sources, (
            "tools/server/Dockerfile must COPY %s so the image resolves the "
            "same dependency graph as the lockfile; COPY sources: %s"
            % (name, sources)
        )


def test_cargo_build_is_locked():
    builds = [
        line for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
        if "cargo build" in line
    ]
    assert builds, "Dockerfile has no cargo build command"
    for line in builds:
        assert "--locked" in line, (
            "cargo build must pass --locked so a drifted lockfile fails the "
            "build instead of being silently rewritten: %s" % line.strip()
        )


def test_local_path_dependencies_are_copied_before_cargo_builds():
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    build_line = next(
        (index for index, line in enumerate(lines) if "cargo build" in line), None
    )
    assert build_line is not None, "Dockerfile has no cargo build command"

    copied = []
    for index, line in enumerate(lines[:build_line]):
        match = COPY.match(line)
        if match:
            copied.extend(match.group("sources").split())
    for path in patch_paths():
        assert any(covers(source, path) for source in copied), (
            "%r is not copied before the cargo build at line %d"
            % (path, build_line + 1)
        )


def test_default_builder_image_supports_local_crate_msrv():
    match = BUILDER_BASE.search(DOCKERFILE.read_text(encoding="utf-8"))
    assert match, (
        "Dockerfile must declare the default ARG BUILDER_BASE=rust:<major>.<minor>"
    )
    builder = (int(match.group("major")), int(match.group("minor")))

    manifests = [CARGO] + [REPO / path / "Cargo.toml" for path in patch_paths()]
    for manifest in manifests:
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        msrv = data.get("package", {}).get("rust-version")
        if not msrv:
            continue
        required = tuple(int(part) for part in msrv.split(".")[:2])
        assert builder >= required, (
            "Dockerfile BUILDER_BASE rust:%d.%d is older than %r's "
            "rust-version %s; bump the builder image"
            % (builder[0], builder[1], manifest.parent.name, msrv)
        )
