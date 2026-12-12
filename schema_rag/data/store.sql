-- A fictional store. Monetary amounts are USD. Reporting date: 2024-06-30.
-- Each table comment defines its grain and the business meaning of its fields.
CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY, name VARCHAR, region VARCHAR,
    segment VARCHAR, joined_at DATE
);
COMMENT ON TABLE customers IS 'One registered account per buyer, including people who never purchased. Name, home region, market segment and signup date.';

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(customer_id),
    amount DECIMAL(10,2), created_at DATE, channel VARCHAR
);
COMMENT ON TABLE orders IS 'One purchase per checkout, including guests. Order amount measures gross sales, spend and total revenue before refunds. Aggregate by buyer for lifetime value.';
COMMENT ON COLUMN orders.created_at IS 'Date placed, used for daily and monthly sales trends.';

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY, name VARCHAR, category VARCHAR, unit_cost DECIMAL(10,2)
);
COMMENT ON TABLE products IS 'Catalog of merchandise, with product names, categories and cost per unit.';

CREATE TABLE order_items (
    order_id INTEGER REFERENCES orders(order_id), product_id INTEGER REFERENCES products(product_id),
    quantity INTEGER, unit_price DECIMAL(10,2), PRIMARY KEY (order_id, product_id)
);
COMMENT ON TABLE order_items IS 'One line per product purchased in a basket. Units sold and selling price for each item.';

CREATE TABLE returns (
    return_id INTEGER PRIMARY KEY, order_id INTEGER UNIQUE REFERENCES orders(order_id),
    reason VARCHAR, refund_amount DECIMAL(10,2), returned_at DATE
);
COMMENT ON TABLE returns IS 'A product return covers an entire order. Each row records why the buyer sent it back and how much was refunded.';

CREATE TABLE payments (
    payment_id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders(order_id),
    method VARCHAR, status VARCHAR, amount DECIMAL(10,2), paid_at DATE
);
COMMENT ON TABLE payments IS 'One payment attempt, including failed charges and retries. A captured charge represents cash collected.';

CREATE TABLE shipments (
    shipment_id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders(order_id),
    carrier VARCHAR, shipped_at DATE, delivered_at DATE
);
COMMENT ON TABLE shipments IS 'Parcel tracking, carrier and delivery time. An empty delivery date means the parcel is still in transit.';

CREATE TABLE inventory (
    product_id INTEGER REFERENCES products(product_id), warehouse VARCHAR,
    on_hand INTEGER, reorder_point INTEGER, PRIMARY KEY (product_id, warehouse)
);
COMMENT ON TABLE inventory IS 'Current stock by warehouse. Replenish a product when available units fall below its reorder point.';

CREATE TABLE support_tickets (
    ticket_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(customer_id),
    subject VARCHAR, status VARCHAR, opened_at DATE
);
COMMENT ON TABLE support_tickets IS 'One help desk request or complaint per ticket, with its open or closed status.';

CREATE TABLE subscriptions (
    subscription_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(customer_id),
    plan VARCHAR, monthly_fee DECIMAL(10,2), started_at DATE, cancelled_at DATE
);
COMMENT ON TABLE subscriptions IS 'Membership billing plans. Active monthly fees determine recurring revenue. A cancellation records churn.';

CREATE TABLE web_sessions (
    session_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(customer_id),
    channel VARCHAR, device VARCHAR, started_at DATE
);
COMMENT ON TABLE web_sessions IS 'One website visit, with acquisition channel and device. A visitor can browse anonymously.';

CREATE TABLE marketing_spend (
    day DATE, channel VARCHAR, cost DECIMAL(10,2), impressions INTEGER,
    PRIMARY KEY (day, channel)
);
COMMENT ON TABLE marketing_spend IS 'Daily advertising spend and ad impressions by acquisition channel.';

INSERT INTO customers VALUES
    (101, 'Alice Corp', 'north', 'enterprise', '2023-06-01'),
    (102, 'Bob Ltd', 'south', 'smb', '2023-08-15'),
    (103, 'Carol Co', 'east', 'consumer', '2024-01-01'),
    (104, 'Delta Co', 'west', 'enterprise', '2024-01-24'),
    (105, 'Echo Inc', 'south', 'smb', '2024-02-08'),
    (106, 'Fable', 'north', 'consumer', '2024-05-01');

INSERT INTO orders VALUES
    (1, 101, 150.00, '2024-01-15', 'web'),
    (2, 102, 89.50, '2024-01-20', 'store'),
    (3, 101, 210.00, '2024-02-10', 'web'),
    (4, 103, 45.00, '2024-03-05', 'web'),
    (5, 102, 320.00, '2024-04-12', 'store'),
    (6, 101, 100.00, '2023-11-11', 'web'),
    (7, 102, 80.00, '2023-12-02', 'store'),
    (8, 103, 120.00, '2024-04-13', 'web'),
    (9, NULL, 30.00, '2024-06-01', 'store'),
    (10, 101, 40.00, '2024-06-18', 'web'),
    (11, 101, 75.00, '2024-06-25', 'web'),
    (12, 101, 55.00, '2024-06-30', 'web');

INSERT INTO products VALUES
    (201, 'Headphones', 'electronics', 65), (202, 'Jacket', 'clothing', 30),
    (203, 'Atlas', 'books', 10), (204, 'Cable', 'accessories', 4),
    (205, 'Camera', 'electronics', 110), (206, 'Shirt', 'clothing', 12);

INSERT INTO order_items VALUES
    (1, 201, 1, 150), (2, 202, 1, 89.50), (3, 205, 1, 210), (4, 203, 1, 45),
    (5, 201, 2, 150), (5, 204, 1, 20), (6, 201, 1, 100), (7, 202, 1, 80),
    (8, 201, 1, 120), (9, 203, 1, 30), (10, 204, 2, 20), (11, 203, 3, 25),
    (12, 206, 1, 55);

INSERT INTO returns VALUES
    (1, 2, 'size', 89.50, '2024-01-25'), (2, 5, 'damaged', 320, '2024-04-15'),
    (3, 8, 'damaged', 120, '2024-04-20');

INSERT INTO payments VALUES
    (1, 1, 'card', 'captured', 150, '2024-01-15'),
    (2, 2, 'card', 'failed', 89.50, '2024-01-20'),
    (3, 2, 'wallet', 'captured', 89.50, '2024-01-20'),
    (4, 3, 'card', 'captured', 210, '2024-02-10'),
    (5, 4, 'wallet', 'captured', 45, '2024-03-05'),
    (6, 5, 'card', 'captured', 320, '2024-04-12');

INSERT INTO shipments VALUES
    (1, 1, 'Swift', '2024-01-16', '2024-01-18'), (2, 2, 'Fox', '2024-01-20', '2024-01-21'),
    (3, 4, 'Swift', '2024-03-06', '2024-03-10'), (4, 12, 'Fox', '2024-06-30', NULL);

INSERT INTO inventory VALUES
    (201, 'east', 3, 10), (202, 'east', 40, 20), (203, 'west', 10, 10),
    (204, 'west', 0, 5), (205, 'west', 12, 2), (206, 'east', 6, 7);

INSERT INTO support_tickets VALUES
    (1, 101, 'shipment', 'closed', '2024-01-17'),
    (2, 102, 'refund', 'open', '2024-04-16'), (3, 105, 'account', 'open', '2024-06-02');

INSERT INTO subscriptions VALUES
    (1, 101, 'pro', 49, '2023-12-01', NULL), (2, 102, 'basic', 9, '2024-01-08', '2024-03-01'),
    (3, 103, 'basic', 9, '2024-01-03', NULL), (4, 104, 'pro', 49, '2024-03-10', NULL);

INSERT INTO web_sessions VALUES
    (1, 101, 'search', 'mobile', '2024-01-15'), (2, NULL, 'search', 'mobile', '2024-02-10'),
    (3, 102, 'email', 'desktop', '2024-03-21'), (4, 101, 'email', 'mobile', '2024-04-12'),
    (5, 104, 'search', 'desktop', '2024-05-15');

INSERT INTO marketing_spend VALUES
    ('2024-01-15', 'search', 250, 15000), ('2024-01-15', 'email', 20, 2000),
    ('2024-02-10', 'search', 180, 12000), ('2024-04-12', 'email', 15, 1800);
