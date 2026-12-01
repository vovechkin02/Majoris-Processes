"""Check declaration-adjacent documentation in handwritten Vala, Python, and focused C."""

import ast
from pathlib import Path
import re
import sys


# Tokenize comments and literals before scanning explicit declaration modifiers.
TOKEN = re.compile(
    r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|\w+|[^\s]',
    re.DOTALL,
)
MODIFIERS = {"public", "private", "protected", "internal"}


def check_vala(path: Path) -> tuple[int, list[str]]:
    """Check explicit Vala declarations and the unmodified top-level main function."""
    source = path.read_text(encoding="utf-8")
    tokens = list(TOKEN.finditer(source))
    missing = []
    count = 0
    for index, token in enumerate(tokens):
        word = token.group()
        line_start = source.rfind("\n", 0, token.start()) + 1
        if source[line_start:token.start()].strip():
            continue
        is_main = word == "int" and index + 1 < len(tokens) and (
            tokens[index + 1].group() == "main"
        )
        if word not in MODIFIERS and not is_main:
            continue
        count += 1
        previous = index - 1
        # Annotations can intervene between Valadoc and the declaration.
        while previous >= 0 and tokens[previous].group() == "]":
            depth = 1
            previous -= 1
            while previous >= 0 and depth:
                value = tokens[previous].group()
                if value == "]":
                    depth += 1
                elif value == "[":
                    depth -= 1
                previous -= 1
        comment = tokens[previous].group() if previous >= 0 else ""
        if not comment.startswith("/**") or not re.search(r"[A-Za-z]{3}", comment):
            line = source.count("\n", 0, token.start()) + 1
            missing.append(f"{path}:{line}: missing Valadoc summary")
    return count, missing


def check_python(path: Path) -> tuple[int, list[str]]:
    """Check module, class, and function docstrings with the Python AST."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    declarations = [
        node for node in ast.walk(tree)
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
    ]
    missing = [
        f"{path}:{getattr(node, 'lineno', 1)}: missing docstring"
        for node in declarations if not ast.get_docstring(node)
    ]
    return len(declarations), missing


def check_c(path: Path) -> tuple[int, list[str]]:
    """Conservatively check native function declarations and definitions in this project."""
    source = path.read_text(encoding="utf-8")
    declarations = re.compile(
        r"^(?:static\s+)?(?:int|long|unsigned int|char\s*\*)\s*"
        r"(\w+)\s*\([^;{}]*?\)\s*[;{]", re.MULTILINE
    )
    failures = []
    count = 0
    for match in declarations.finditer(source):
        count += 1
        preceding = source[:match.start()].rstrip()
        comment = re.search(r"/\*\*(?:(?!\*/).)*\*/$", preceding, re.DOTALL)
        if not comment or (path.suffix == ".h" and f"{match.group(1)}:" not in comment[0]):
            failures.append(f"{path}:{source.count(chr(10), 0, match.start()) + 1}: missing C documentation")
    return count, failures


def main(argv: list[str]) -> int:
    """Report source coverage and fail if any supported declaration is undocumented."""
    root = Path(argv[0]).resolve() if argv else Path(__file__).resolve().parents[1]
    total = 0
    failures = []
    for directory in ("src", "native", "tests", "tools"):
        paths = sorted((root / directory).rglob("*"))
        for path in paths:
            if path.suffix == ".vala" or path.name.endswith(".vala.in"):
                count, missing = check_vala(path)
            elif path.suffix in (".c", ".h"):
                count, missing = check_c(path)
            elif path.suffix == ".py":
                count, missing = check_python(path)
            else:
                continue
            total += count
            failures.extend(missing)
            print(f"{path.relative_to(root)}: {count - len(missing)}/{count}")
    for failure in failures:
        print(failure, file=sys.stderr)
    print(f"Documented declarations: {total - len(failures)}/{total}")
    return int(bool(failures) or total == 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
