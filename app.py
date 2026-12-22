import re
from contextlib import closing
from decimal import Decimal

from flask import Flask, render_template, request

from catalog import SORT_OPTIONS, get_filters, get_products
from db import get_connection

app = Flask(__name__)


@app.template_filter("money")
def money(price):
    rubles, kopecks = divmod(price, 100)
    amount = f"{rubles:,}".replace(",", " ")
    if kopecks:
        amount += f",{kopecks:02d}"
    return f"{amount} ₽"


def parse_price(value):
    if not value:
        return None
    if not re.fullmatch(r"[0-9]+([.,][0-9]{1,2}0*)?", value):
        raise ValueError("Введите неотрицательную цену с точностью до копейки.")
    price = Decimal(value.replace(",", "."))
    if price > Decimal("92233720368547758.07"):
        raise ValueError("Цена превышает допустимый предел.")
    return int(price * 100)


@app.get("/")
def catalog():
    keys = ("category", "material", "min_price", "max_price", "sort")
    filters = {key: request.args.get(key, "").strip() for key in keys}
    if filters["sort"] not in SORT_OPTIONS:
        filters["sort"] = ""
    params = {key: value for key, value in filters.items() if value}
    error = None
    result = {}
    with closing(get_connection()) as connection:
        try:
            low = parse_price(filters["min_price"])
            high = parse_price(filters["max_price"])
            if low is not None and high is not None and low > high:
                raise ValueError("Минимальная цена выше максимальной.")
        except ValueError as exc:
            error = str(exc)
        else:
            result = get_products(
                connection, filters["category"], filters["material"],
                low, high, filters["sort"], request.args.get("page", "").strip()
            )
        categories, materials = get_filters(connection)

    return render_template(
        "catalog.html", filters=filters, params=params, error=error,
        categories=categories, materials=materials, **result
    )


if __name__ == "__main__":
    app.run()
