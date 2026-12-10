"""起動前のスモークチェック

- 全モジュールが import できるか
- バージョン表記（pyproject.toml / __init__.py）が一致するか

CI / リリース前の自動テストから呼び出す。ユニットテストは tests/ 側で実行する。
終了コード 0 = OK, 1 = NG
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

# Windows の CI（cp1252 コンソール）でも日本語を出力できるようにする
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

MODULES = (
    "onoff",
    "onoff.__main__",
    "onoff.app",
    "onoff.credentials",
    "onoff.dialogs",
    "onoff.models",
    "onoff.settings",
    "onoff.storage",
    "onoff.targets",
    "onoff.vault",
    "onoff.providers",
    "onoff.providers.aws_sdk",
    "onoff.providers.azure_sdk",
    "onoff.providers.base",
    "onoff.providers.factory",
    "onoff.providers.gcp_sdk",
)


def main() -> int:
    errors: list[str] = []
    skipped: list[str] = []

    for name in MODULES:
        try:
            __import__(name)
        except ModuleNotFoundError as e:
            # Linux の開発環境には tkinter が入っていないことがある。
            # Windows（CI / リリース）では必須なので、そこではエラーにする。
            if e.name == "tkinter" and sys.platform != "win32":
                skipped.append(name)
                continue
            errors.append(f"import 失敗: {name}: {type(e).__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"import 失敗: {name}: {type(e).__name__}: {e}")

    if errors:
        for line in errors:
            print(f"NG: {line}")
        return 1

    import onoff

    project_version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    if onoff.__version__ != project_version:
        print(
            f"NG: バージョン不一致: __init__.py={onoff.__version__} pyproject.toml={project_version}"
        )
        return 1

    note = f"（tkinter が無いため {len(skipped)} 件はスキップ）" if skipped else ""
    print(f"OK: {len(MODULES) - len(skipped)} モジュールを import できました (v{onoff.__version__}){note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
