"""Write the API's OpenAPI schema to backend/openapi.json (input of `npm run gen:types`).

    python scripts/export_openapi.py
"""

import _bootstrap  # noqa: F401

import json

from _bootstrap import BACKEND_DIR

from api.main import app


def main() -> None:
    target = BACKEND_DIR / "openapi.json"
    schema = json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(schema + "\n")
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
