"""Carga el dataset de Olist en el esquema `olist` de PostgreSQL.

Uso (desde la carpeta backend/):
    uv run python scripts/load_olist.py                  # descarga de Kaggle con kagglehub
    uv run python scripts/load_olist.py --csv-dir RUTA   # usa CSV ya descargados

Es idempotente: borra y recrea las tablas en cada ejecución, todo en una transacción.
"""

from __future__ import annotations

import argparse
import io
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ROOT_DIR, get_settings

KAGGLE_DATASET = "olistbr/brazilian-ecommerce"
SQL_DIR = ROOT_DIR / "db" / "olist"

# tabla -> archivo CSV. El orden respeta las dependencias de las claves foráneas.
TABLES: dict[str, str] = {
    "customers": "olist_customers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "product_category_translation": "product_category_name_translation.csv",
    "products": "olist_products_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "order_payments": "olist_order_payments_dataset.csv",
    "order_reviews": "olist_order_reviews_dataset.csv",
}

CHUNK_SIZE = 1 << 20


def download_dataset() -> Path:
    try:
        import kagglehub
    except ImportError:
        sys.exit("Falta kagglehub. Ejecuta `uv sync` o usa --csv-dir con los CSV descargados.")

    print(f"Descargando {KAGGLE_DATASET} desde Kaggle…")
    try:
        path = Path(kagglehub.dataset_download(KAGGLE_DATASET))
    except Exception as exc:
        sys.exit(
            f"No se pudo descargar de Kaggle ({exc}).\n"
            "Descárgalo a mano desde https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce,\n"
            "descomprímelo y vuelve a ejecutar con --csv-dir RUTA."
        )
    return path


def check_files(csv_dir: Path) -> None:
    missing = [name for name in TABLES.values() if not (csv_dir / name).is_file()]
    if missing:
        sys.exit(f"Faltan archivos en {csv_dir}: {', '.join(missing)}")


def copy_csv(cur: psycopg.Cursor[TupleRow], table: str, path: Path) -> None:
    query = sql.SQL("COPY {} FROM STDIN WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')").format(
        sql.Identifier("olist", table)
    )
    with path.open("rb") as f, cur.copy(query) as copy:
        while chunk := f.read(CHUNK_SIZE):
            copy.write(chunk)


def load(csv_dir: Path) -> None:
    settings = get_settings()
    started = time.perf_counter()

    with psycopg.connect(settings.admin_dsn) as conn, conn.cursor() as cur:
        print("Creando tablas…")
        cur.execute((SQL_DIR / "01_tables.sql").read_text(encoding="utf-8").encode())

        for table, filename in TABLES.items():
            print(f"  · {table:<30}", end="", flush=True)
            copy_csv(cur, table, csv_dir / filename)
            cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("olist", table)))
            row = cur.fetchone()
            print(f"{row[0] if row else 0:>10,} filas")

        print("Creando claves foráneas e índices…")
        cur.execute((SQL_DIR / "02_constraints.sql").read_text(encoding="utf-8").encode())

        # Las tablas se recrean en cada carga: se vuelve a dar permiso al rol de solo lectura.
        cur.execute("GRANT SELECT ON ALL TABLES IN SCHEMA olist TO analyst_ro")
        conn.commit()

    # ANALYZE fuera de la transacción para que el planificador tenga estadísticas.
    with psycopg.connect(settings.admin_dsn, autocommit=True) as conn:
        conn.execute("ANALYZE")

    print(f"Listo en {time.perf_counter() - started:.1f} s.")


def main() -> None:
    # La consola de Windows no usa UTF-8 por defecto y los acentos salen rotos.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--csv-dir", type=Path, help="Carpeta con los 9 CSV de Olist")
    args = parser.parse_args()

    csv_dir: Path = args.csv_dir or download_dataset()
    check_files(csv_dir)
    load(csv_dir)


if __name__ == "__main__":
    main()
