-- One index per query the agent runs. scripts/explain.py records the plans with and without them.
-- "Order by id" needs nothing here: the primary key already serves it.

-- find_orders: a customer's recent orders
CREATE INDEX IF NOT EXISTS orders_customer_recent_idx ON orders (customer_id, placed_on DESC);
-- get_order: items of one order (also used by the refund total trigger)
CREATE INDEX IF NOT EXISTS order_items_order_idx ON order_items (order_id);
-- get_shipment_status: one shipment per order
CREATE UNIQUE INDEX IF NOT EXISTS shipments_order_uidx ON shipments (order_id);
-- repeated-refund check (R16)
CREATE INDEX IF NOT EXISTS refunds_customer_date_idx ON refunds (customer_id, created_on);
-- once-only check (R14) and refund total trigger
CREATE INDEX IF NOT EXISTS refunds_order_idx ON refunds (order_id);
