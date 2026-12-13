"""Find assertion suites, compile each referenced model once and run them."""

import fnmatch
from collections.abc import Iterable
from pathlib import Path

from kinforge.api import compile as compile_document
from kinforge.api import load
from kinforge.assertions.document import AssertionDocument, load_assertions
from kinforge.assertions.evaluate import evaluate_assertions
from kinforge.assertions.report import RunResult, SuiteResult, case_results
from kinforge.compiler.compiled import CompiledModel
from kinforge.errors import Diagnostic, KinforgeError

SUITE_SUFFIX = ".tests.json"


def collect(paths: Iterable[str | Path]) -> list[Path]:
    """Suite files in path order; a directory contributes its ``*.tests.json``."""
    found: set[Path] = set()
    for path in map(Path, paths):
        if path.is_dir():
            found.update(path.rglob(f"*{SUITE_SUFFIX}"))
        else:
            found.add(path)
    return sorted(found, key=Path.as_posix)


def matches(name: str, pattern: str | None) -> bool:
    """Case-insensitive substring match, or a glob when the pattern has wildcards."""
    if pattern is None:
        return True
    text, wanted = name.casefold(), pattern.casefold()
    if any(c in wanted for c in "*?["):
        return fnmatch.fnmatchcase(text, wanted)
    return wanted in text


def _select(document: AssertionDocument, pattern: str | None) -> AssertionDocument:
    if pattern is None:
        return document
    kept = [t for t in document.tests if matches(t.name, pattern)]
    return document.model_copy(update={"tests": kept})


def _errors(exc: KinforgeError) -> tuple[Diagnostic, ...]:
    return exc.diagnostics or (Diagnostic("", "KF103", str(exc)),)


def run_paths(
    paths: Iterable[str | Path],
    *,
    select: str | None = None,
    allow_unknown: bool = False,
    allow_empty: bool = False,
) -> RunResult:
    """Run every suite in sorted path order against its own model.

    A suite that cannot be loaded, or whose model does not compile, becomes one
    error entry; the other suites still run. Each distinct model is compiled
    once, and evaluation never modifies it.
    """
    models: dict[Path, CompiledModel | tuple[Diagnostic, ...]] = {}
    suites = []
    for path in collect(paths):
        try:
            document = load_assertions(path)
        except KinforgeError as exc:
            suites.append(SuiteResult(path.as_posix(), diagnostics=_errors(exc)))
            continue
        model_path = (path.parent / document.model).resolve()
        if model_path not in models:
            try:
                models[model_path] = compile_document(load(model_path))
            except KinforgeError as exc:
                models[model_path] = _errors(exc)
        model = models[model_path]
        if isinstance(model, tuple):
            suites.append(SuiteResult(path.as_posix(), diagnostics=model))
            continue
        chosen = _select(document, select)
        report = evaluate_assertions(model, chosen)
        cases = case_results(model, chosen, report)
        suites.append(SuiteResult(path.as_posix(), cases))
    return RunResult(tuple(suites), allow_unknown, allow_empty)
