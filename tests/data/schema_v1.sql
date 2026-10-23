CREATE TABLE audit_log (
	id INTEGER NOT NULL, 
	date DATETIME NOT NULL, 
	action VARCHAR NOT NULL, 
	user_id INTEGER, 
	user_name VARCHAR, 
	target_type VARCHAR, 
	target_id INTEGER, 
	detail VARCHAR, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_audit_date_action ON audit_log (date, action);
CREATE INDEX ix_audit_log_date ON audit_log (date);
CREATE INDEX ix_audit_log_action ON audit_log (action);
CREATE INDEX ix_audit_user_date ON audit_log (user_id, date);
CREATE TABLE categories (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	sort_order INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);
CREATE TABLE customers (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	phone VARCHAR, 
	email VARCHAR, 
	notes VARCHAR, 
	credit_limit FLOAT, 
	active BOOLEAN, 
	created_at DATETIME, 
	external_id VARCHAR, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_customers_name ON customers (name);
CREATE INDEX ix_customers_external_id ON customers (external_id);
CREATE TABLE expenses (
	id INTEGER NOT NULL, 
	date DATETIME, 
	description VARCHAR NOT NULL, 
	amount FLOAT NOT NULL, 
	category VARCHAR, 
	external_id VARCHAR, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_expenses_external_id ON expenses (external_id);
CREATE INDEX ix_expenses_date ON expenses (date);
CREATE INDEX ix_expenses_date_category ON expenses (date, category);
CREATE TABLE users (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	role VARCHAR NOT NULL, 
	email VARCHAR, 
	password_hash VARCHAR, 
	password_salt VARCHAR, 
	pin_hash VARCHAR NOT NULL, 
	pin_salt VARCHAR NOT NULL, 
	full_name VARCHAR, 
	phone VARCHAR, 
	active BOOLEAN, 
	created_at DATETIME, 
	last_login DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);
CREATE UNIQUE INDEX ix_users_email ON users (email);
CREATE INDEX ix_users_active ON users (active);
CREATE TABLE cash_sessions (
	id INTEGER NOT NULL, 
	status VARCHAR NOT NULL, 
	opened_at DATETIME NOT NULL, 
	opened_by_id INTEGER, 
	opened_by_name VARCHAR, 
	opening_amount FLOAT, 
	closed_at DATETIME, 
	closed_by_id INTEGER, 
	closed_by_name VARCHAR, 
	counted_amount FLOAT, 
	expected_amount FLOAT, 
	notes VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(opened_by_id) REFERENCES users (id), 
	FOREIGN KEY(closed_by_id) REFERENCES users (id)
);
CREATE INDEX ix_cash_sessions_opened_at ON cash_sessions (opened_at);
CREATE INDEX ix_cash_sessions_status ON cash_sessions (status);
CREATE INDEX ix_cash_sessions_status_open ON cash_sessions (status, opened_at);
CREATE TABLE products (
	id INTEGER NOT NULL, 
	barcode VARCHAR NOT NULL, 
	code_type VARCHAR, 
	internal_code VARCHAR, 
	name VARCHAR NOT NULL, 
	search_name VARCHAR, 
	description VARCHAR, 
	cost_price FLOAT, 
	sale_price FLOAT NOT NULL, 
	next_sale_price FLOAT, 
	next_cost_price FLOAT, 
	next_price_at_stock FLOAT, 
	stock FLOAT, 
	stock_min FLOAT, 
	unit VARCHAR, 
	category_id INTEGER, 
	active BOOLEAN, 
	created_at DATETIME, 
	created_by_id INTEGER, 
	external_id VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(category_id) REFERENCES categories (id), 
	FOREIGN KEY(created_by_id) REFERENCES users (id)
);
CREATE INDEX ix_products_external_id ON products (external_id);
CREATE INDEX ix_products_active ON products (active);
CREATE UNIQUE INDEX ix_products_internal_code ON products (internal_code);
CREATE INDEX ix_products_name ON products (name);
CREATE UNIQUE INDEX ix_products_barcode ON products (barcode);
CREATE INDEX ix_products_search_name ON products (search_name);
CREATE TABLE sales (
	id INTEGER NOT NULL, 
	date DATETIME, 
	total FLOAT NOT NULL, 
	payment FLOAT, 
	change FLOAT, 
	payment_method VARCHAR, 
	notes VARCHAR, 
	customer_id INTEGER, 
	user_id INTEGER, 
	register INTEGER, 
	external_id VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(customer_id) REFERENCES customers (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_sales_date ON sales (date);
CREATE INDEX ix_sales_date_user ON sales (date, user_id);
CREATE INDEX ix_sales_external_id ON sales (external_id);
CREATE TABLE cash_movements (
	id INTEGER NOT NULL, 
	session_id INTEGER NOT NULL, 
	date DATETIME NOT NULL, 
	move_type VARCHAR NOT NULL, 
	amount FLOAT NOT NULL, 
	reason VARCHAR, 
	user_id INTEGER, 
	user_name VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(session_id) REFERENCES cash_sessions (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_cash_movements_date ON cash_movements (date);
CREATE INDEX ix_cash_movements_session_id ON cash_movements (session_id);
CREATE INDEX ix_cash_movements_session_date ON cash_movements (session_id, date);
CREATE TABLE product_barcodes (
	id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	barcode VARCHAR NOT NULL, 
	label VARCHAR, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);
CREATE INDEX ix_product_barcodes_product_id ON product_barcodes (product_id);
CREATE UNIQUE INDEX ix_product_barcodes_barcode ON product_barcodes (barcode);
CREATE TABLE loans (
	id INTEGER NOT NULL, 
	customer_id INTEGER, 
	customer_name VARCHAR NOT NULL, 
	phone VARCHAR, 
	amount FLOAT NOT NULL, 
	amount_paid FLOAT, 
	date_issued DATETIME, 
	date_paid DATETIME, 
	is_paid BOOLEAN, 
	notes VARCHAR, 
	sale_id INTEGER, 
	external_id VARCHAR, 
	term_type VARCHAR NOT NULL, 
	down_payment FLOAT, 
	installment_count INTEGER, 
	frequency VARCHAR, 
	next_due_date DATETIME, 
	item_description VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(customer_id) REFERENCES customers (id), 
	FOREIGN KEY(sale_id) REFERENCES sales (id)
);
CREATE INDEX ix_loans_date_issued ON loans (date_issued);
CREATE INDEX ix_loans_next_due_date ON loans (next_due_date);
CREATE INDEX ix_loans_external_id ON loans (external_id);
CREATE INDEX ix_loans_paid_date ON loans (is_paid, date_issued);
CREATE INDEX ix_loans_is_paid ON loans (is_paid);
CREATE INDEX ix_loans_term_type ON loans (term_type);
CREATE INDEX ix_loans_paid_due ON loans (is_paid, next_due_date);
CREATE TABLE refunds (
	id INTEGER NOT NULL, 
	date DATETIME NOT NULL, 
	sale_id INTEGER NOT NULL, 
	total FLOAT NOT NULL, 
	cost FLOAT, 
	method VARCHAR, 
	reason VARCHAR, 
	restocked BOOLEAN, 
	user_id INTEGER, 
	user_name VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sale_id) REFERENCES sales (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_refunds_date ON refunds (date);
CREATE INDEX ix_refunds_date_sale ON refunds (date, sale_id);
CREATE INDEX ix_refunds_sale_id ON refunds (sale_id);
CREATE TABLE sale_items (
	id INTEGER NOT NULL, 
	sale_id INTEGER, 
	product_id INTEGER, 
	quantity FLOAT NOT NULL, 
	unit_price FLOAT NOT NULL, 
	unit_cost FLOAT, 
	subtotal FLOAT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sale_id) REFERENCES sales (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);
CREATE INDEX ix_sale_items_product_id ON sale_items (product_id);
CREATE INDEX ix_sale_items_sale_id ON sale_items (sale_id);
CREATE INDEX ix_sale_items_product_sale ON sale_items (product_id, sale_id);
CREATE TABLE stock_entries (
	id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	user_id INTEGER, 
	move_type VARCHAR, 
	quantity FLOAT NOT NULL, 
	unit_cost FLOAT, 
	stock_before FLOAT, 
	stock_after FLOAT, 
	date DATETIME, 
	supplier VARCHAR, 
	invoice VARCHAR, 
	notes VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(product_id) REFERENCES products (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_stock_entries_date ON stock_entries (date);
CREATE INDEX ix_stock_entries_product_id ON stock_entries (product_id);
CREATE INDEX ix_stock_entries_move_type ON stock_entries (move_type);
CREATE INDEX ix_stock_entries_product_date ON stock_entries (product_id, date);
CREATE TABLE price_changes (
	id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	user_id INTEGER, 
	old_sale_price FLOAT, 
	new_sale_price FLOAT, 
	old_cost_price FLOAT, 
	new_cost_price FLOAT, 
	strategy VARCHAR, 
	applied_automatically INTEGER, 
	date DATETIME, 
	reason VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(product_id) REFERENCES products (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_price_changes_product_id ON price_changes (product_id);
CREATE INDEX ix_price_changes_date ON price_changes (date);
CREATE TABLE loan_installments (
	id INTEGER NOT NULL, 
	loan_id INTEGER NOT NULL, 
	number INTEGER NOT NULL, 
	due_date DATETIME NOT NULL, 
	amount FLOAT NOT NULL, 
	paid_amount FLOAT, 
	status VARCHAR, 
	paid_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(loan_id) REFERENCES loans (id)
);
CREATE INDEX ix_installments_loan_due ON loan_installments (loan_id, due_date);
CREATE INDEX ix_loan_installments_status ON loan_installments (status);
CREATE INDEX ix_loan_installments_due_date ON loan_installments (due_date);
CREATE INDEX ix_loan_installments_loan_id ON loan_installments (loan_id);
CREATE TABLE loan_payments (
	id INTEGER NOT NULL, 
	loan_id INTEGER, 
	amount FLOAT NOT NULL, 
	date DATETIME, 
	notes VARCHAR, 
	user_id INTEGER, 
	user_name VARCHAR, 
	PRIMARY KEY (id), 
	FOREIGN KEY(loan_id) REFERENCES loans (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE INDEX ix_loan_payments_loan_id ON loan_payments (loan_id);
CREATE INDEX ix_loan_payments_date ON loan_payments (date);
CREATE TABLE refund_items (
	id INTEGER NOT NULL, 
	refund_id INTEGER, 
	sale_item_id INTEGER, 
	product_id INTEGER, 
	quantity FLOAT NOT NULL, 
	unit_price FLOAT NOT NULL, 
	unit_cost FLOAT, 
	subtotal FLOAT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(refund_id) REFERENCES refunds (id), 
	FOREIGN KEY(sale_item_id) REFERENCES sale_items (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);
CREATE INDEX ix_refund_items_refund_id ON refund_items (refund_id);
CREATE INDEX ix_refund_items_sale_item_id ON refund_items (sale_item_id);
CREATE INDEX ix_refund_items_sale_item ON refund_items (sale_item_id);
CREATE INDEX ix_refund_items_product_id ON refund_items (product_id);
