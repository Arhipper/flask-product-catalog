def availability_error(product, quantity):
    if product is None:
        return "Товар не найден"
    if not product["active"]:
        return "Товар неактивен"
    if not product["stock"]:
        return "Товара нет в наличии"
    if quantity > product["stock"]:
        return "Недостаточно товара на складе"
    return None


def product_state(connection, product_id):
    row = connection.execute(
        "SELECT stock, active FROM products WHERE id = ?", (product_id,)
    ).fetchone()
    return {
        "product_id": product_id,
        "stock": row["stock"] if row else 0,
        "active": bool(row and row["active"]),
    }


def get_cart(connection, cart, changed_id=None):
    products = {}
    if cart:
        placeholders = ", ".join("?" for _ in cart)
        rows = connection.execute(f"""
            SELECT id, name, price, stock, active
            FROM products WHERE id IN ({placeholders})
        """, tuple(cart))
        products = {row["id"]: row for row in rows}

    items = []
    for key, quantity in cart.items():
        product_id = int(key)
        product = products.get(product_id)
        error = availability_error(product, quantity)
        if product_id == changed_id and error:
            if product is None:
                raise LookupError(error)
            raise ValueError(error)

        price = product["price"] if product else 0
        items.append({
            "product_id": product_id,
            "name": product["name"] if product else "Товар недоступен",
            "price": price,
            "quantity": quantity,
            "stock": product["stock"] if product else 0,
            "subtotal": price * quantity,
            "available": error is None,
            "active": bool(product and product["active"]),
            "availability_message": error,
        })

    return {
        "items": items,
        "cart_count": sum(cart.values()),
        "total_price": sum(item["subtotal"] for item in items),
        "can_checkout": bool(items) and all(i["available"] for i in items),
    }


def update_cart(connection, cart, product_id, quantity=None):
    key = str(product_id)
    if quantity is None:
        quantity = cart.get(key, 0) + 1
    elif key not in cart:
        raise LookupError("Позиция не найдена в корзине")

    if quantity == 0:
        del cart[key]
    else:
        cart[key] = quantity
    return get_cart(connection, cart, product_id)
