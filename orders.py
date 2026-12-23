import re

from cart import get_cart


def valid_email(email):
    local, _, domain = email.partition("@")
    if len(email) > 254 or not re.fullmatch(r"[^@\s.]+(?:\.[^@\s.]+)*", local):
        return False
    return "." in domain and all(
        1 <= len(label) <= 63 and label[0] != "-" and label[-1] != "-"
        and label.replace("-", "").isalnum()
        for label in domain.split(".")
    )


def validate_customer(data):
    customer = {}
    for key in ("name", "phone", "email"):
        value = data.get(key, "")
        if not isinstance(value, str):
            raise ValueError("Имя и контакты должны быть строками.")
        if re.search(r"[\x00\ud800-\udfff]", value):
            raise ValueError("Недопустимый символ в имени или контактах.")
        customer[key] = value.strip() or None

    name, phone, email = customer["name"], customer["phone"], customer["email"]
    if not name or len(name) > 100:
        raise ValueError("Введите имя от 1 до 100 символов.")
    if not phone and not email:
        raise ValueError("Укажите телефон или электронную почту.")
    if phone and (len(phone) > 32 or not re.fullmatch(r"\+?[0-9 ()-]+", phone)
                  or not 7 <= sum(c.isdigit() for c in phone) <= 15):
        raise ValueError("Введите телефон, содержащий от 7 до 15 цифр.")
    if email and not valid_email(email):
        raise ValueError("Проверьте адрес электронной почты.")
    return customer


def create_order(connection, cart, customer):
    if not cart:
        raise ValueError("Корзина пуста.")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        if any(type(q) is not int or q <= 0 for q in cart.values()):
            raise ValueError("Некорректное количество товара.")
        state = get_cart(connection, cart)
        items = state["items"]
        for item in items:
            if not item["available"]:
                raise ValueError(f"{item['name']}: {item['availability_message']}")
        total = state["total_price"]
        if not 0 <= total < 2**63:
            raise ValueError("Сумма заказа превышает допустимый предел.")

        order_id = connection.execute("""
            INSERT INTO orders (customer_name, phone, email, total_price)
            VALUES (?, ?, ?, ?)
        """, (customer["name"], customer["phone"], customer["email"], total)).lastrowid
        connection.executemany("""
            INSERT INTO order_items (order_id, product_id, product_name, quantity, unit_price)
            VALUES (?, ?, ?, ?, ?)
        """, ((order_id, i["product_id"], i["name"], i["quantity"], i["price"])
              for i in items))

        products = []
        for item in items:
            quantity = item["quantity"]
            cursor = connection.execute("""
                UPDATE products SET stock = stock - ?
                WHERE id = ? AND active = 1 AND stock >= ?
            """, (quantity, item["product_id"], quantity))
            if cursor.rowcount != 1:
                raise ValueError(f"{item['name']}: изменился остаток товара.")
            products.append({
                "product_id": item["product_id"],
                "stock": item["stock"] - quantity,
                "active": True,
            })

    return {"order_id": order_id, "total_price": total, "products": products}
