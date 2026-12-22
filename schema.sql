CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    external_id TEXT NOT NULL UNIQUE CHECK (trim(external_id) <> ''),
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    category TEXT NOT NULL CHECK (trim(category) <> ''),
    price INTEGER NOT NULL CHECK (price >= 0),
    stock INTEGER NOT NULL CHECK (stock >= 0),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    attributes TEXT NOT NULL DEFAULT '{}' CHECK (
        CASE WHEN json_valid(attributes) THEN json_type(attributes) = 'object'
             ELSE 0 END
    )
) STRICT;

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer_name TEXT NOT NULL CHECK (trim(customer_name) <> ''),
    phone TEXT,
    email TEXT,
    total_price INTEGER NOT NULL CHECK (total_price >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (coalesce(trim(phone), '') <> '' OR coalesce(trim(email), '') <> '')
) STRICT;

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
    product_name TEXT NOT NULL CHECK (trim(product_name) <> ''),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
    UNIQUE (order_id, product_id)
) STRICT;
