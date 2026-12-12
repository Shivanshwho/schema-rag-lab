# Schema retrieval at k = 3

30 questions · 12 tables · DuckDB 1.5.6

| Method | Recall@3 | MRR@3 | All tables | All tables on joins | Mean tables sent |
| :--- | ---: | ---: | ---: | ---: | ---: |
| names | 67.2% | 0.717 | 18/30 | 9/15 | 1.87 |
| bm25 | 96.1% | 0.944 | 27/30 | 12/15 | 2.53 |
| dense | 88.3% | 0.839 | 23/30 | 9/15 | 3.00 |
| hybrid | 96.1% | 0.911 | 27/30 | 12/15 | 3.00 |
| bridge | 97.2% | 0.911 | 28/30 | 13/15 | 3.00 |

Recall is averaged over questions. MRR measures the rank of the first relevant table. A complete result contains every table used by the reference SQL. The join column considers only questions that need multiple tables.

The benchmark validates the reference queries against the fixture before scoring. It measures retrieval coverage. No model-generated SQL is run.

Encoder: BAAI/bge-small-en-v1.5 (`aa8f8b060edb00e03bfdd08813a2949946c8ba55`). FastEmbed 0.9.1 and Qdrant client 1.20.1.

## Where a foreign-key bridge changed coverage

- **010** Which product category has the highest return rate by distinct orders? Replaced `products` with `orders` and lost a required table.
- **024** Which customer segments experienced a failed card charge? Replaced `support_tickets` with `orders` and recovered a required table.
- **025** Which carrier delivered the most parcels to enterprise accounts? Replaced `inventory` with `orders` and recovered a required table.

## Per-question rankings

Expand a question to inspect its ranked context and reference query. **Bold** tables are required by the SQL.

<details>
<summary>001 · What is the total revenue for Q1 2024?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | ∅ | orders |
| bm25 | **orders** → subscriptions | — |
| dense | **orders** → marketing_spend → order_items | — |
| hybrid | **orders** → subscriptions → marketing_spend | — |
| bridge | **orders** → subscriptions → customers | — |

```sql
SELECT sum(amount) FROM orders WHERE created_at BETWEEN '2024-01-01' AND '2024-03-31'
```

</details>

<details>
<summary>002 · Which customer region had the highest sales in 2024?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **customers** → **orders** → support_tickets | — |
| bm25 | **customers** → **orders** → support_tickets | — |
| dense | **customers** → order_items → subscriptions | orders |
| hybrid | **customers** → **orders** → subscriptions | — |
| bridge | **customers** → **orders** → subscriptions | — |

```sql
SELECT region FROM orders JOIN customers ON orders.customer_id = customers.customer_id WHERE year(created_at) = 2024 GROUP BY region ORDER BY sum(amount) DESC, region LIMIT 1
```

</details>

<details>
<summary>003 · Show me monthly revenue for 2024.</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | subscriptions | orders |
| bm25 | subscriptions → **orders** | — |
| dense | subscriptions → marketing_spend → **orders** | — |
| hybrid | subscriptions → **orders** → marketing_spend | — |
| bridge | subscriptions → **orders** → customers | — |

```sql
SELECT month(created_at), sum(amount) FROM orders WHERE year(created_at) = 2024 GROUP BY 1 ORDER BY 1
```

</details>

<details>
<summary>004 · How many customers placed more than 5 orders?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **orders** → customers → order_items | — |
| bm25 | **orders** → order_items → customers | — |
| dense | order_items → **orders** → customers | — |
| hybrid | order_items → **orders** → customers | — |
| bridge | order_items → **orders** → customers | — |

```sql
SELECT count(*) FROM (SELECT customer_id FROM orders WHERE customer_id IS NOT NULL GROUP BY 1 HAVING count(*) > 5)
```

</details>

<details>
<summary>005 · What is the average order value per customer segment?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **customers** → **orders** → order_items | — |
| bm25 | **customers** → **orders** → order_items | — |
| dense | order_items → **orders** → **customers** | — |
| hybrid | **customers** → order_items → **orders** | — |
| bridge | **customers** → order_items → **orders** | — |

```sql
SELECT segment, round(avg(amount), 2) FROM orders JOIN customers ON orders.customer_id = customers.customer_id GROUP BY 1 ORDER BY 1
```

</details>

<details>
<summary>006 · Who are the top 3 customers by lifetime value?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **customers** → **orders** → support_tickets | — |
| bm25 | **orders** → **customers** → support_tickets | — |
| dense | **customers** → **orders** → order_items | — |
| hybrid | **customers** → **orders** → support_tickets | — |
| bridge | **customers** → **orders** → support_tickets | — |

```sql
SELECT name FROM orders JOIN customers ON orders.customer_id = customers.customer_id GROUP BY customers.customer_id, name ORDER BY sum(amount) DESC, name LIMIT 3
```

</details>

<details>
<summary>007 · What was the percentage change in recorded revenue from 2023 to 2024?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | ∅ | orders |
| bm25 | subscriptions → **orders** | — |
| dense | subscriptions → **orders** → marketing_spend | — |
| hybrid | subscriptions → **orders** → marketing_spend | — |
| bridge | subscriptions → **orders** → customers | — |

```sql
SELECT round(100 * (sum(amount) FILTER (year(created_at) = 2024) / sum(amount) FILTER (year(created_at) = 2023) - 1), 2) FROM orders
```

</details>

<details>
<summary>008 · What percentage of orders are missing a customer ID?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **orders** → customers → order_items | — |
| bm25 | **orders** → order_items → returns | — |
| dense | customers → **orders** → payments | — |
| hybrid | **orders** → customers → order_items | — |
| bridge | **orders** → customers → order_items | — |

```sql
SELECT round(100 * count(*) FILTER (customer_id IS NULL) / count(*), 2) FROM orders
```

</details>

<details>
<summary>009 · What share of January 2024 signups made a purchase between February and June 2024?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | ∅ | customers, orders |
| bm25 | **customers** → **orders** | — |
| dense | **customers** → marketing_spend → subscriptions | orders |
| hybrid | **customers** → **orders** → marketing_spend | — |
| bridge | **customers** → **orders** → marketing_spend | — |

```sql
SELECT round(avg(CASE WHEN EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id AND created_at BETWEEN '2024-02-01' AND '2024-06-30') THEN 1 ELSE 0 END), 2) FROM customers c WHERE joined_at BETWEEN '2024-01-01' AND '2024-01-31'
```

</details>

<details>
<summary>010 · Which product category has the highest return rate by distinct orders?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **products** → **returns** → **order_items** | — |
| bm25 | **returns** → **products** → **order_items** | — |
| dense | **returns** → **order_items** → inventory | products |
| hybrid | **returns** → **order_items** → **products** | — |
| bridge | **returns** → **order_items** → orders | products |

```sql
SELECT category FROM order_items i JOIN products ON i.product_id = products.product_id LEFT JOIN returns r ON r.order_id = i.order_id GROUP BY category ORDER BY count(DISTINCT r.order_id) / count(DISTINCT i.order_id) DESC, category LIMIT 1
```

</details>

<details>
<summary>011 · What was the seven-day average daily revenue ending June 30, 2024, including days without sales?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | marketing_spend | orders |
| bm25 | **orders** → marketing_spend → subscriptions | — |
| dense | marketing_spend → **orders** → subscriptions | — |
| hybrid | marketing_spend → **orders** → subscriptions | — |
| bridge | marketing_spend → **orders** → subscriptions | — |

```sql
SELECT round(coalesce(sum(amount), 0) / 7, 2) FROM orders WHERE created_at BETWEEN '2024-06-24' AND '2024-06-30'
```

</details>

<details>
<summary>012 · How many orders were placed in 1990?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **orders** → order_items → shipments | — |
| bm25 | **orders** → order_items → returns | — |
| dense | returns → order_items → **orders** | — |
| hybrid | **orders** → returns → order_items | — |
| bridge | **orders** → returns → order_items | — |

```sql
SELECT count(*) FROM orders WHERE year(created_at) = 1990
```

</details>

<details>
<summary>014 · Give me the order count, date range and total revenue.</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **orders** → order_items → shipments | — |
| bm25 | **orders** → shipments → subscriptions | — |
| dense | **orders** → order_items → returns | — |
| hybrid | **orders** → order_items → subscriptions | — |
| bridge | **orders** → order_items → subscriptions | — |

```sql
SELECT count(*), min(created_at), max(created_at), sum(amount) FROM orders
```

</details>

<details>
<summary>015 · What share of known buyers' spending comes from the top 10% of buyers, rounded up to a whole person?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | ∅ | orders |
| bm25 | customers → returns → **orders** | — |
| dense | customers → marketing_spend → returns | orders |
| hybrid | customers → returns → **orders** | — |
| bridge | customers → returns → **orders** | — |

```sql
WITH totals AS (SELECT customer_id, sum(amount) AS spend FROM orders WHERE customer_id IS NOT NULL GROUP BY customer_id), ranked AS (SELECT *, ntile(10) OVER (ORDER BY spend DESC, customer_id) AS bucket FROM totals) SELECT round(sum(spend) FILTER (bucket = 1) / sum(spend), 4) FROM ranked
```

</details>

<details>
<summary>016 · How much cash was collected by payment method?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **payments** | — |
| bm25 | **payments** → returns | — |
| dense | **payments** → orders → returns | — |
| hybrid | **payments** → returns → orders | — |
| bridge | **payments** → returns → orders | — |

```sql
SELECT method, sum(amount) FROM payments WHERE status = 'captured' GROUP BY method ORDER BY method
```

</details>

<details>
<summary>017 · Which accounts have an open support ticket? Give their names.</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **support_tickets** → **customers** → products | — |
| bm25 | **support_tickets** → **customers** → products | — |
| dense | **support_tickets** → **customers** → subscriptions | — |
| hybrid | **support_tickets** → **customers** → products | — |
| bridge | **support_tickets** → **customers** → products | — |

```sql
SELECT DISTINCT name FROM customers JOIN support_tickets ON customers.customer_id = support_tickets.customer_id WHERE status = 'open' ORDER BY name
```

</details>

<details>
<summary>018 · What is our current monthly recurring revenue?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **subscriptions** | — |
| bm25 | **subscriptions** → orders → inventory | — |
| dense | **subscriptions** → orders → marketing_spend | — |
| hybrid | **subscriptions** → orders → inventory | — |
| bridge | **subscriptions** → orders → customers | — |

```sql
SELECT sum(monthly_fee) FROM subscriptions WHERE cancelled_at IS NULL
```

</details>

<details>
<summary>019 · Which carriers have parcels still in transit?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **shipments** | — |
| bm25 | **shipments** | — |
| dense | **shipments** → inventory → support_tickets | — |
| hybrid | **shipments** → inventory → support_tickets | — |
| bridge | **shipments** → inventory → support_tickets | — |

```sql
SELECT DISTINCT carrier FROM shipments WHERE delivered_at IS NULL ORDER BY carrier
```

</details>

<details>
<summary>020 · Which products need replenishment in each warehouse? List product names.</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **products** → **inventory** → customers | — |
| bm25 | **inventory** → **products** → customers | — |
| dense | **inventory** → order_items → **products** | — |
| hybrid | **inventory** → **products** → order_items | — |
| bridge | **inventory** → **products** → order_items | — |

```sql
SELECT warehouse, name FROM inventory JOIN products ON inventory.product_id = products.product_id WHERE on_hand < reorder_point ORDER BY 1, 2
```

</details>

<details>
<summary>021 · Show the number of anonymous website visits by device.</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **web_sessions** | — |
| bm25 | **web_sessions** | — |
| dense | **web_sessions** → orders → customers | — |
| hybrid | **web_sessions** → orders → customers | — |
| bridge | **web_sessions** → orders → customers | — |

```sql
SELECT device, count(*) FROM web_sessions WHERE customer_id IS NULL GROUP BY 1 ORDER BY 1
```

</details>

<details>
<summary>022 · What was advertising cost per thousand impressions by channel?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **marketing_spend** → products → orders | — |
| bm25 | **marketing_spend** → products → web_sessions | — |
| dense | **marketing_spend** → orders → subscriptions | — |
| hybrid | **marketing_spend** → orders → web_sessions | — |
| bridge | **marketing_spend** → orders → web_sessions | — |

```sql
SELECT channel, round(1000 * sum(cost) / sum(impressions), 2) FROM marketing_spend GROUP BY 1 ORDER BY 1
```

</details>

<details>
<summary>023 · Which home region received the largest total refund?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **customers** → **returns** | orders |
| bm25 | **customers** → **orders** → **returns** | — |
| dense | **returns** → **customers** → **orders** | — |
| hybrid | **customers** → **returns** → **orders** | — |
| bridge | **customers** → **returns** → **orders** | — |

```sql
SELECT region FROM returns JOIN orders ON returns.order_id = orders.order_id JOIN customers ON orders.customer_id = customers.customer_id GROUP BY 1 ORDER BY sum(refund_amount) DESC, region LIMIT 1
```

</details>

<details>
<summary>024 · Which customer segments experienced a failed card charge?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **customers** → **orders** → support_tickets | payments |
| bm25 | **payments** → **customers** → support_tickets | orders |
| dense | **payments** → **customers** → subscriptions | orders |
| hybrid | **payments** → **customers** → support_tickets | orders |
| bridge | **payments** → **customers** → **orders** | — |

```sql
SELECT DISTINCT segment FROM payments JOIN orders ON payments.order_id = orders.order_id JOIN customers ON orders.customer_id = customers.customer_id WHERE status = 'failed' AND method = 'card' ORDER BY 1
```

</details>

<details>
<summary>025 · Which carrier delivered the most parcels to enterprise accounts?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **shipments** | customers, orders |
| bm25 | **shipments** → **customers** | orders |
| dense | **shipments** → **customers** → inventory | orders |
| hybrid | **shipments** → **customers** → inventory | orders |
| bridge | **shipments** → **customers** → **orders** | — |

```sql
SELECT carrier FROM shipments JOIN orders ON shipments.order_id = orders.order_id JOIN customers ON orders.customer_id = customers.customer_id WHERE delivered_at IS NOT NULL AND segment = 'enterprise' GROUP BY 1 ORDER BY count(*) DESC, carrier LIMIT 1
```

</details>

<details>
<summary>026 · Which products have sold the most units? List all tied names.</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **products** → **order_items** → customers | — |
| bm25 | **products** → **order_items** → inventory | — |
| dense | **order_items** → **products** → customers | — |
| hybrid | **order_items** → **products** → customers | — |
| bridge | **order_items** → **products** → customers | — |

```sql
WITH units AS (SELECT product_id, sum(quantity) AS n FROM order_items GROUP BY 1) SELECT name FROM units JOIN products ON units.product_id = products.product_id WHERE n = (SELECT max(n) FROM units) ORDER BY name
```

</details>

<details>
<summary>027 · How much did we spend on ads per website visit for each channel?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **marketing_spend** → orders → **web_sessions** | — |
| bm25 | **web_sessions** → **marketing_spend** → orders | — |
| dense | **marketing_spend** → **web_sessions** → subscriptions | — |
| hybrid | **marketing_spend** → **web_sessions** → orders | — |
| bridge | **marketing_spend** → **web_sessions** → orders | — |

```sql
WITH ads AS (SELECT channel, sum(cost) AS spend FROM marketing_spend GROUP BY 1) SELECT ads.channel, round(spend / count(*), 2) FROM ads JOIN web_sessions ON ads.channel = web_sessions.channel GROUP BY ads.channel, spend ORDER BY 1
```

</details>

<details>
<summary>028 · What are the names of customers who cancelled their membership?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | **customers** → **subscriptions** → products | — |
| bm25 | **subscriptions** → **customers** → products | — |
| dense | **subscriptions** → **customers** → support_tickets | — |
| hybrid | **subscriptions** → **customers** → support_tickets | — |
| bridge | **subscriptions** → **customers** → support_tickets | — |

```sql
SELECT DISTINCT name FROM customers JOIN subscriptions ON customers.customer_id = subscriptions.customer_id WHERE cancelled_at IS NOT NULL ORDER BY 1
```

</details>

<details>
<summary>029 · How many registered accounts have never bought anything?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | ∅ | customers, orders |
| bm25 | **customers** | orders |
| dense | **customers** → subscriptions → web_sessions | orders |
| hybrid | **customers** → subscriptions → web_sessions | orders |
| bridge | **customers** → subscriptions → web_sessions | orders |

```sql
SELECT count(*) FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id)
```

</details>

<details>
<summary>030 · How much did we reimburse for damaged goods?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | ∅ | returns |
| bm25 | **returns** | — |
| dense | **returns** → payments → inventory | — |
| hybrid | **returns** → payments → inventory | — |
| bridge | **returns** → payments → orders | — |

```sql
SELECT sum(refund_amount) FROM returns WHERE reason = 'damaged'
```

</details>

<details>
<summary>031 · What is the average number of days between checkout and delivery by carrier?</summary>

| Method | Ranked tables | Missing |
| :--- | :--- | :--- |
| names | marketing_spend → **shipments** | orders |
| bm25 | **shipments** → marketing_spend → **orders** | — |
| dense | **shipments** → **orders** → order_items | — |
| hybrid | **shipments** → **orders** → marketing_spend | — |
| bridge | **shipments** → **orders** → marketing_spend | — |

```sql
SELECT carrier, avg(delivered_at - created_at) FROM orders JOIN shipments ON orders.order_id = shipments.order_id WHERE delivered_at IS NOT NULL GROUP BY 1 ORDER BY 1
```

</details>

## Clarification cases excluded from scoring

- **013** “Show me sales” → Which sales measure and time period should I use?
