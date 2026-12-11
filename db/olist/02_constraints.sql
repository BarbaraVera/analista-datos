-- Claves foráneas e índices. Se crean después de cargar los datos (más rápido).
-- Las claves foráneas también las usará el RAG para saber qué tablas se unen con cuáles.
-- No hay FK de products a product_category_translation: dos categorías del dataset
-- original no tienen traducción.

ALTER TABLE olist.orders
    ADD CONSTRAINT orders_customer_fk FOREIGN KEY (customer_id) REFERENCES olist.customers;

ALTER TABLE olist.order_items
    ADD CONSTRAINT order_items_order_fk   FOREIGN KEY (order_id)   REFERENCES olist.orders,
    ADD CONSTRAINT order_items_product_fk FOREIGN KEY (product_id) REFERENCES olist.products,
    ADD CONSTRAINT order_items_seller_fk  FOREIGN KEY (seller_id)  REFERENCES olist.sellers;

ALTER TABLE olist.order_payments
    ADD CONSTRAINT order_payments_order_fk FOREIGN KEY (order_id) REFERENCES olist.orders;

ALTER TABLE olist.order_reviews
    ADD CONSTRAINT order_reviews_order_fk FOREIGN KEY (order_id) REFERENCES olist.orders;

CREATE INDEX ON olist.orders (customer_id);
CREATE INDEX ON olist.orders (order_purchase_timestamp);
CREATE INDEX ON olist.orders (order_status);
CREATE INDEX ON olist.order_items (product_id);
CREATE INDEX ON olist.order_items (seller_id);
CREATE INDEX ON olist.order_reviews (order_id);
CREATE INDEX ON olist.products (product_category_name);
CREATE INDEX ON olist.customers (customer_unique_id);
CREATE INDEX ON olist.geolocation (geolocation_zip_code_prefix);
