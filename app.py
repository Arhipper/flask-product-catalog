import os
import re
import secrets
from contextlib import closing
from decimal import Decimal

from flask import Flask, jsonify, render_template, request, session
from werkzeug.exceptions import BadRequest, HTTPException

from cart import get_cart, product_state, update_cart
from catalog import SORT_OPTIONS, get_filters, get_products
from db import get_connection

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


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


def cart_error(message, status, **details):
    return jsonify(success=False, message=message, **details), status


@app.errorhandler(HTTPException)
def http_error(error):
    if not request.path.startswith("/api/"):
        return error
    response = error.get_response()
    message = {
        404: "Адрес не найден",
        405: "Метод не поддерживается",
    }.get(error.code, "Не удалось выполнить запрос")
    response.data = app.json.dumps(dict(success=False, message=message))
    response.content_type = "application/json"
    return response


@app.get("/api/cart")
def read_cart():
    with closing(get_connection()) as connection:
        state = get_cart(connection, session.get("cart", {}))
    return jsonify(success=True, **state)


@app.post("/api/cart/add", defaults={"add": True})
@app.post("/api/cart/update", defaults={"add": False})
def change_cart(add):
    if not request.is_json:
        return cart_error("Ожидается Content-Type application/json", 415)
    try:
        data = request.get_json()
    except BadRequest:
        return cart_error("Некорректный JSON", 400)
    if not isinstance(data, dict):
        return cart_error("Ожидается JSON-объект", 400)

    product_id = data.get("product_id")
    if type(product_id) is not int or not 1 <= product_id < 2**63:
        return cart_error("Некорректный product_id", 400)
    quantity = None if add else data.get("quantity")
    if not add and (type(quantity) is not int or not 0 <= quantity < 2**63):
        return cart_error("Некорректное количество", 400)

    cart = session.get("cart", {}).copy()
    with closing(get_connection()) as connection:
        try:
            state = update_cart(connection, cart, product_id, quantity)
        except (LookupError, ValueError) as error:
            status = 404 if isinstance(error, LookupError) else 409
            details = product_state(connection, product_id)
            return cart_error(str(error), status, **details)
    session["cart"] = cart
    return jsonify(success=True, **state)


if __name__ == "__main__":
    app.run()
