import argparse
import json
import logging
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

from db import DB_PATH, get_connection, init_db

MAX_INTEGER = 2**63 - 1
MAX_PRICE = Decimal(MAX_INTEGER) / 100

UPSERT = """
    INSERT INTO products (
        external_id, name, category, price, stock, active, attributes
    ) VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(external_id) DO UPDATE SET
        name = excluded.name,
        category = excluded.category,
        price = excluded.price,
        stock = excluded.stock,
        active = excluded.active,
        attributes = excluded.attributes
"""


def parse_number(text):
    try:
        return Decimal(text) if any(c in text for c in ".eE") else int(text)
    except (InvalidOperation, ValueError):
        # Валидация отклонит запись, сохранив остальные товары снимка.
        return Decimal("NaN")


def load_catalog(path):
    try:
        with Path(path).open(encoding="utf-8-sig") as file:
            records = json.load(file, parse_float=parse_number, parse_int=parse_number)
    except UnicodeDecodeError as error:
        raise ValueError("ожидается файл в UTF-8") from error
    except json.JSONDecodeError as error:
        raise ValueError(
            f"ошибка JSON: строка {error.lineno}, столбец {error.colno}"
        ) from error
    if not isinstance(records, list):
        raise ValueError("корневой элемент JSON должен быть массивом")
    return records


def check_utf8(value, field):
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(
            f"некорректные символы Unicode в поле {field}"
        ) from error


def required_text(record, key):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key}: требуется непустая строка")
    if "\x00" in value:
        raise ValueError(f"{key}: недопустимый нулевой символ")
    check_utf8(value, key)
    return value.strip()


def price_in_kopecks(value):
    if type(value) not in (int, Decimal) or not Decimal(value).is_finite():
        raise ValueError("цена должна быть конечным числом")
    if value < 0:
        raise ValueError("отрицательная цена")
    if value > MAX_PRICE:
        raise ValueError("цена превышает допустимый предел")
    price = Decimal(value)
    if price != price.quantize(Decimal("0.01")):
        raise ValueError("цена содержит доли копейки")
    return int(price * 100)


def validate_product(record):
    if not isinstance(record, dict):
        raise ValueError("ожидается объект товара")
    external_id = required_text(record, "external_id")
    name = required_text(record, "name")
    category = required_text(record, "category")
    price = price_in_kopecks(record.get("price"))

    stock = record.get("stock")
    if type(stock) is not int:
        raise ValueError("остаток должен быть целым числом")
    if stock < 0:
        raise ValueError("отрицательный остаток")
    if stock > MAX_INTEGER:
        raise ValueError("остаток превышает допустимый предел")

    active = record.get("active")
    if type(active) is not bool:
        raise ValueError("active должен быть true или false")

    attributes = record.get("attributes", {})
    if not isinstance(attributes, dict):
        raise ValueError("attributes должен быть объектом")
    material = attributes.get("material")
    if isinstance(material, str):
        attributes = {**attributes, "material": material.strip()}
    try:
        data = json.dumps(
            attributes, ensure_ascii=False, allow_nan=False, default=float
        )
    except ValueError as error:
        raise ValueError("недопустимое число в attributes") from error
    check_utf8(data, "attributes")
    return external_id, name, category, price, stock, int(active), data


def import_catalog(path, db_path=DB_PATH):
    records = load_catalog(path)
    seen_ids = set()
    valid_products = {}
    for number, record in enumerate(records, 1):
        key = record.get("external_id") if isinstance(record, dict) else None
        external_id = key.strip() if isinstance(key, str) else ""
        if external_id:
            seen_ids.add(external_id)
        try:
            if external_id in valid_products:
                raise ValueError("повторяющийся external_id")
            valid_products[external_id] = validate_product(record)
        except ValueError as error:
            label = f" ({external_id})" if external_id else ""
            label = label.encode("utf-8", "backslashreplace").decode("utf-8")
            logging.warning("Запись %d%s: %s", number, label, error)

    if records and not valid_products:
        raise ValueError("в непустом каталоге нет корректных товаров")

    with closing(get_connection(db_path)) as connection:
        init_db(connection)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = dict(connection.execute(
                "SELECT external_id, active FROM products"
            ))
            active_ids = {key for key, active in existing.items() if active}
            missing = active_ids - seen_ids
            created = len(valid_products.keys() - existing.keys())
            connection.executemany(UPSERT, valid_products.values())
            connection.executemany(
                "UPDATE products SET active = 0 "
                "WHERE external_id = ? AND active = 1",
                ((key,) for key in missing),
            )

    return {
        "total": len(records),
        "created": created,
        "updated": len(valid_products) - created,
        "skipped": len(records) - len(valid_products),
        "deactivated": len(missing),
    }


def main():
    parser = argparse.ArgumentParser(description="Импорт товаров из JSON")
    parser.add_argument("path", metavar="ФАЙЛ", help="путь к каталогу JSON")
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s: %(message)s")
    try:
        stats = import_catalog(args.path)
    except (OSError, ValueError, InvalidOperation, sqlite3.Error) as error:
        logging.error("Ошибка импорта: %s", error)
        return 1

    print("Импорт завершён")
    print("Записей в файле:", stats["total"])
    print("Создано:", stats["created"])
    print("Обновлено:", stats["updated"])
    print("Пропущено:", stats["skipped"])
    print("Деактивировано из-за отсутствия:", stats["deactivated"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
