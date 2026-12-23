const dialog = document.querySelector("#cart");
const openerButton = document.querySelector("#open-cart");
const list = document.querySelector("#items");
const notice = document.querySelector("#notice");
const errorBox = document.querySelector("#cart-error");
const addButtons = document.querySelectorAll(".add");
const form = document.querySelector(".order-form");
const submit = form.querySelector("button");
const confirmation = document.querySelector("#confirmation");
const retry = document.querySelector("#retry");
const warning = document.querySelector("#warning");
const total = document.querySelector("#total");
const emptyCart = {items: [], cart_count: 0, total_price: 0, can_checkout: false};
let busy = false;
let timer;

function formatMoney(value) {
    const rubles = Math.floor(value / 100).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    const cents = value % 100;
    return rubles + (cents ? "," + String(cents).padStart(2, "0") : "") + " ₽";
}

function showMessage(text, error = false) {
    clearTimeout(timer);
    notice.textContent = "";
    errorBox.textContent = "";
    if (dialog.open) {
        errorBox.textContent = text;
    } else {
        notice.classList.toggle("error", error);
        notice.textContent = text;
        timer = setTimeout(() => notice.textContent = "", error ? 6000 : 2500);
    }
}

function element(tag, text, className = "") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    return node;
}

function renderItem(item) {
    const row = element("div", "", "cart-item");
    const controls = element("div", "", "controls");

    function button(text, quantity, label, disabled = false) {
        const node = element("button", text);
        node.type = "button";
        node.setAttribute("aria-label", label + ": " + item.name);
        node.disabled = disabled;
        node.addEventListener("click", () => updateCart(item.product_id, quantity));
        return node;
    }

    row.append(element("strong", item.name), element("strong", formatMoney(item.subtotal)));
    row.append(element("span", formatMoney(item.price) + " за шт."));
    if (item.available) {
        controls.append(
            button("−", item.quantity - 1, "Уменьшить", item.quantity === 1),
            element("span", item.quantity),
            button("+", item.quantity + 1, "Увеличить", item.quantity >= item.stock)
        );
    } else {
        row.append(element("span", item.availability_message, "error"));
        const stock = item.active ? ` В наличии: ${item.stock} шт.` : "";
        controls.append(element("span", `Выбрано: ${item.quantity} шт.` + stock));
        if (item.active && item.stock > 0 && item.quantity > item.stock) {
            const text = `Уменьшить до ${item.stock} шт.`;
            controls.append(button(text, item.stock, text));
        }
    }
    const remove = button("Удалить", 0, "Удалить");
    remove.className = "remove";
    controls.append(remove);
    row.append(controls);
    return row;
}

function updateProductCard({product_id, stock, active, quantity}) {
    const button = document.querySelector(`.add[data-product-id="${product_id}"]`);
    if (!button) return;

    const status = button.closest("article").querySelector(".stock");
    const available = active && stock > 0;
    const selected = quantity ?? Number(button.dataset.quantity || 0);
    button.dataset.stock = stock;
    button.dataset.active = active;
    button.dataset.quantity = selected;
    status.classList.toggle("available", available);
    status.textContent = !active ? "Товар недоступен"
        : stock ? `В наличии: ${stock} шт.` : "Нет в наличии";
    button.disabled = !available || selected >= stock;
    button.textContent = !available ? "Недоступно"
        : selected >= stock ? "Всё в корзине" : "В корзину";
}

function renderCart(cart, order) {
    confirmation.textContent = "";
    retry.hidden = Boolean(cart);
    document.querySelector("#count").textContent = cart ? cart.cart_count : "?";
    form.hidden = !cart?.items.length || !cart.can_checkout;
    list.replaceChildren();
    total.textContent = "";
    warning.textContent = "";
    if (!cart) return;

    for (const button of addButtons) {
        const id = Number(button.dataset.productId);
        const item = cart.items.find(i => i.product_id === id);
        if (item) {
            updateProductCard(item);
        } else if (Number(button.dataset.quantity)) {
            updateProductCard({
                product_id: id, stock: Number(button.dataset.stock),
                active: button.dataset.active !== "false", quantity: 0
            });
        }
    }

    if (order) {
        for (const product of order.products) updateProductCard({...product, quantity: 0});
        confirmation.textContent = order.message + "\nСумма заказа: " + formatMoney(order.total_price);
        return;
    }
    if (!cart.items.length) {
        list.append(element("p", "Корзина пока пуста"));
        return;
    }
    list.append(...cart.items.map(renderItem));
    total.textContent = "Итого: " + formatMoney(cart.total_price);
    if (!cart.can_checkout) {
        warning.textContent = "Для оформления исправьте недоступные позиции.";
    }
}

async function requestCart(path, body) {
    const options = body ? {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body)
    } : {};
    const response = await fetch("/api/cart" + path, options);
    const data = await response.json().catch(() => null);
    if (!response.ok || data?.success !== true || !Array.isArray(data.items)
        || data.items.some(item => !item || typeof item.name !== "string"
            || typeof item.active !== "boolean" || typeof item.available !== "boolean"
            || (!item.available && typeof item.availability_message !== "string")
            || ![item.product_id, item.quantity, item.stock, item.price, item.subtotal]
                .every(Number.isInteger))
        || typeof data.can_checkout !== "boolean"
        || !Number.isInteger(data.cart_count) || !Number.isInteger(data.total_price)) {
        const message = typeof data?.message === "string" && data.message;
        const error = new Error(message || "Не удалось получить данные корзины.");
        error.status = response.status;
        error.product = data;
        throw error;
    }
    return data;
}

function lockControls() {
    busy = true;
    openerButton.disabled = true;
    showMessage("");
    const enabled = document.querySelectorAll(
        ".add:enabled, #items button:enabled, .order-form :enabled, #retry:enabled"
    );
    enabled.forEach(button => button.disabled = true);
    return () => {
        busy = false;
        openerButton.disabled = false;
        enabled.forEach(button => button.disabled = false);
    };
}

async function loadCart(path = "", body) {
    if (busy) return;
    const unlock = lockControls();
    let cart;
    let rejected;
    try {
        cart = await requestCart(path, body);
        if (path === "/add") showMessage("Товар добавлен в корзину");
    } catch (error) {
        let message = error.status ? error.message : "Нет связи с сервером. Повторите попытку.";
        if (body && [404, 409].includes(error.status)) {
            const product = error.product;
            if (product?.product_id === body.product_id && Number.isInteger(product.stock)
                && typeof product.active === "boolean") {
                rejected = product;
            }
            try {
                cart = await requestCart("");
            } catch {
                message += " Не удалось обновить корзину.";
            }
        }
        showMessage(message, true);
    } finally {
        unlock();
        renderCart(cart);
        if (rejected && !cart?.items.some(item => item.product_id === rejected.product_id)) {
            updateProductCard(rejected);
        }
    }
}

form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || form.hidden) return;
    const customer = Object.fromEntries(new FormData(form));
    if (!customer.phone.trim() && !customer.email.trim()) {
        showMessage("Укажите телефон или электронную почту.", true);
        errorBox.scrollIntoView({block: "nearest"});
        return;
    }

    const unlock = lockControls();
    submit.textContent = "Оформляем заказ…";
    let cart;
    let order;
    try {
        const response = await fetch("/api/orders", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(customer)
        });
        const data = await response.json();
        if (!response.ok && data?.success === false && typeof data.message === "string") {
            let message = data.message;
            if (response.status === 400 && data.code === "empty_cart") {
                cart = emptyCart;
                message = "Заказ не оформлен. Состав корзины изменился.";
            } else if (response.status === 409) {
                try {
                    cart = await requestCart("");
                } catch {
                    cart = null;
                    message += " Не удалось обновить корзину.";
                }
            } else if (response.status >= 500) {
                cart = null;
            }
            showMessage(message, true);
        } else if (response.status === 201 && data?.success === true
            && Number.isInteger(data.order_id) && data.order_id > 0
            && Number.isInteger(data.total_price) && data.total_price >= 0
            && typeof data.message === "string" && Array.isArray(data.products)
            && data.products.length && data.products.every(p => Number.isInteger(p?.product_id)
                && Number.isInteger(p.stock) && p.stock >= 0 && typeof p.active === "boolean")) {
            order = data;
        } else {
            throw new Error();
        }
    } catch {
        cart = null;
        showMessage("Не удалось подтвердить результат. Заказ мог быть создан.", true);
    } finally {
        unlock();
        submit.textContent = "Оформить заказ";
    }

    if (order) {
        form.reset();
        renderCart(emptyCart, order);
        if (!dialog.open) dialog.showModal();
    } else {
        if (cart !== undefined) renderCart(cart);
        errorBox.scrollIntoView({block: "nearest"});
    }
});

function addToCart(id) {
    return loadCart("/add", {product_id: id});
}

function updateCart(id, quantity) {
    return loadCart("/update", {product_id: id, quantity});
}

for (const button of addButtons) {
    button.addEventListener("click", () => addToCart(Number(button.dataset.productId)));
}
retry.addEventListener("click", () => loadCart());
openerButton.addEventListener("click", () => {
    confirmation.textContent = "";
    dialog.showModal();
    loadCart();
});
document.querySelector("#close-cart").addEventListener("click", () => dialog.close());
document.querySelector("#continue").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => openerButton.focus());
loadCart();
