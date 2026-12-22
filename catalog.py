PER_PAGE = 6
SORT_OPTIONS = {
    "price_asc": "price ASC, id ASC",
    "price_desc": "price DESC, id ASC",
}
MATERIAL = """
    CASE WHEN json_type(attributes, '$.material') = 'text'
         THEN trim(json_extract(attributes, '$.material'),
                   char(32, 9, 10, 11, 12, 13, 160))
    END
"""


def get_products(connection, category="", material="", min_price=None,
                 max_price=None, sort="", page="1"):
    conditions = ["active = 1"]
    params = []
    if category:
        conditions.append("category = ?")
        params.append(category)
    if material:
        conditions.append(f"{MATERIAL} = ?")
        params.append(material)
    if min_price is not None:
        conditions.append("price >= ?")
        params.append(min_price)
    if max_price is not None:
        conditions.append("price <= ?")
        params.append(max_price)

    where = " AND ".join(conditions)
    total = connection.execute(
        f"SELECT COUNT(*) FROM products WHERE {where}", params
    ).fetchone()[0]
    pages = (total + PER_PAGE - 1) // PER_PAGE
    digits = str(page).lstrip("0")
    if not digits.isdecimal():
        page = 1
    elif len(digits) > len(str(pages)):
        page = max(1, pages)
    else:
        page = max(1, min(int(digits), pages))

    order = SORT_OPTIONS.get(sort, "id ASC")
    offset = (page - 1) * PER_PAGE
    products = connection.execute(f"""
        SELECT id, name, category, price, stock, {MATERIAL} AS material
        FROM products WHERE {where}
        ORDER BY {order}
        LIMIT ? OFFSET ?
    """, [*params, PER_PAGE, offset]).fetchall()
    return dict(products=products, total=total, page=page, pages=pages)


def get_filters(connection):
    categories = connection.execute("""
        SELECT DISTINCT category FROM products WHERE active = 1
        ORDER BY category
    """)
    materials = connection.execute(f"""
        SELECT DISTINCT {MATERIAL} AS material FROM products
        WHERE active = 1 AND material <> ''
        ORDER BY material
    """)
    return [row[0] for row in categories], [row[0] for row in materials]
