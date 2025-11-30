import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import psycopg2
from datetime import datetime
from decimal import Decimal

class DB:
    configs = {
        "manager": {
            "host": "localhost",
            "database": "werehouse",
            "port": "5432",
            "user": "sales_manager_user",
            "password": "sales_manager_password",
        }
    }

    def __init__(self):
        self.cfg = DB.configs["manager"]
        self.conn = None
        self.connect()

    def connect(self):
        try:
            if self.conn:
                self.conn.close()
            self.conn = psycopg2.connect(**self.cfg)
            self.conn.autocommit = True
            print("Успешное подключение к БД")
        except psycopg2.OperationalError as e:
            print(f"Ошибка подключения: {e}")
            raise
        except Exception as e:
            print(f"Неожиданная ошибка: {e}")
            raise

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def check_connection(self):
        try:
            with self.conn.cursor() as cur:
                cur.execute("SELECT 1")
            return True
        except Exception:
            return False

    def reconnect(self):
        try:
            self.close()
            self.connect()
            return True
        except Exception as e:
            print(f"Ошибка переподключения: {e}")
            return False

    def fetchall(self, query, params=None):
        try:
            with self.conn.cursor() as cur:
                cur.execute(query, params or ())
                return cur.fetchall()
        except psycopg2.Error as e:
            print(f"Database error in fetchall: {e}")
            if "current transaction is aborted" in str(e):
                self.connect()
            return []
        except Exception as e:
            print(f"Error in fetchall: {e}")
            return []

    def fetchone(self, query, params=None):
        try:
            with self.conn.cursor() as cur:
                cur.execute(query, params or ())
                return cur.fetchone()
        except psycopg2.Error as e:
            print(f"Database error in fetchone: {e}")
            if "current transaction is aborted" in str(e):
                self.connect()
            return None
        except Exception as e:
            print(f"Error in fetchone: {e}")
            return None

    def get_products(self):
        q = """
            SELECT p.IDProduct, p.ProductName, p.Cost, COALESCE(c.Category, ''), 
                   COALESCE(w.WerehouseName, ''), COALESCE(p.Quantity, 0)
            FROM Product p
            LEFT JOIN Cell c ON p.IDCell = c.IDCell
            LEFT JOIN Werehouse w ON c.IDWerehouse = w.IDWerehouse
            ORDER BY p.ProductName
        """
        return self.fetchall(q)

    def get_categories(self):
        q = "SELECT DISTINCT COALESCE(c.Category, '') FROM Cell c WHERE c.Category IS NOT NULL ORDER BY 1"
        try:
            rows = self.fetchall(q)
            return [r[0] for r in rows if r[0] != ""]
        except Exception:
            return []

    def get_warehouses(self):
        q = "SELECT DISTINCT WerehouseName FROM Werehouse ORDER BY WerehouseName"
        try:
            rows = self.fetchall(q)
            return [r[0] for r in rows]
        except Exception:
            return []

    def get_employees(self):
        q = "SELECT IDEmployee, FullName FROM Employee ORDER BY FullName"
        try:
            return self.fetchall(q)
        except Exception:
            return []

    def get_clients(self):
        try:
            rows = self.fetchall("""
                SELECT DISTINCT IDCustomer, CAST(IDCustomer AS TEXT) as CustomerName
                FROM ProductSale 
                ORDER BY IDCustomer
            """)
            return rows if rows else []
        except Exception as e:
            print(f"Error loading clients: {e}")
            return [(1, "Клиент 1"), (2, "Клиент 2"), (3, "Клиент 3")]

    def get_orders(self, client_id=None, date_from=None, date_to=None, manager_id=None, min_sum=None, max_sum=None):
        """
        Returns order summary rows:
        IDOrder, OrderDate, IDCustomer, ManagerName, ItemsCount, TotalAmount
        Filters optional.
        """
        try:
            params = []
            where_clauses = []
            
            if client_id:
                where_clauses.append("ps.IDCustomer = %s")
                params.append(client_id)
            if manager_id:
                where_clauses.append("ps.IDEmployee = %s")
                params.append(manager_id)
            if date_from:
                where_clauses.append("ps.OrderDate >= %s")
                params.append(date_from)
            if date_to:
                where_clauses.append("ps.OrderDate <= %s")
                params.append(date_to)

            base = """
                SELECT ps.IDOrder, ps.OrderDate, ps.IDCustomer, COALESCE(e.FullName, '') as ManagerName,
                       COUNT(si.IDProduct) as ItemsCount, COALESCE(SUM(si.TotalAmount),0) as TotalAmount
                FROM ProductSale ps
                LEFT JOIN Employee e ON ps.IDEmployee = e.IDEmployee
                LEFT JOIN SaleItems si ON ps.IDOrder = si.IDOrder
            """
            where_sql = ""
            if where_clauses:
                where_sql = " WHERE " + " AND ".join(where_clauses)

            group_order = " GROUP BY ps.IDOrder, ps.OrderDate, ps.IDCustomer, e.FullName ORDER BY ps.OrderDate DESC"

            q = base + where_sql + group_order
            rows = self.fetchall(q, params)
            
            if min_sum is not None or max_sum is not None:
                filtered = []
                for r in rows:
                    total = float(r[5]) if r[5] is not None else 0.0
                    if min_sum is not None and total < min_sum:
                        continue
                    if max_sum is not None and total > max_sum:
                        continue
                    filtered.append(r)
                return filtered
            return rows
        except Exception as e:
            print(f"Error in get_orders: {e}")
            return []

    def get_order_items(self, order_id):
        q = """
            SELECT p.ProductName, si.Quantity, si.SalePricePerUnit, si.TotalAmount, si.IDProduct
            FROM SaleItems si
            JOIN Product p ON si.IDProduct = p.IDProduct
            WHERE si.IDOrder = %s
        """
        return self.fetchall(q, (order_id,))

    def get_product_quantity(self, product_id):
        """Получить количество товара на складе"""
        q = "SELECT COALESCE(Quantity, 0) FROM Product WHERE IDProduct = %s"
        result = self.fetchone(q, (product_id,))
        return result[0] if result else 0

    def create_order(self, customer_id, employee_id, items):
        """
        items: [{'product_id': int, 'quantity': int, 'price': Decimal}, ...]
        Returns created order id.
        """
        try:
            self.conn.autocommit = False
            with self.conn.cursor() as cur:
                for it in items:
                    available_qty = self.get_product_quantity(it['product_id'])
                    if available_qty < it['quantity']:
                        raise ValueError(f"Недостаточно товара ID {it['product_id']}. Доступно: {available_qty}")
                
                cur.execute("""
                    INSERT INTO ProductSale (IDCustomer, IDEmployee, OrderDate)
                    VALUES (%s, %s, CURRENT_DATE)
                    RETURNING IDOrder
                """, (customer_id, employee_id))
                order_id = cur.fetchone()[0]
                
                for it in items:
                    total = Decimal(it['price']) * int(it['quantity'])
                    cur.execute("""
                        INSERT INTO SaleItems (IDOrder, IDProduct, Quantity, SalePricePerUnit, TotalAmount)
                        VALUES (%s, %s, %s, %s, %s)
                    """, (order_id, it['product_id'], it['quantity'], it['price'], total))
                    
                    cur.execute("""
                        UPDATE Product 
                        SET Quantity = Quantity - %s 
                        WHERE IDProduct = %s
                    """, (it['quantity'], it['product_id']))
                
                self.conn.commit()
                return order_id
        except Exception as e:
            self.conn.rollback()
            raise e
        finally:
            self.conn.autocommit = True

    def add_item(self, order_id, product_id, quantity, price):
        try:
            self.conn.autocommit = False
            with self.conn.cursor() as cur:

                available_qty = self.get_product_quantity(product_id)
                if available_qty < quantity:
                    raise ValueError(f"Недостаточно товара. Доступно: {available_qty}")
                
                total = Decimal(price) * int(quantity)
                cur.execute("""
                    INSERT INTO SaleItems (IDOrder, IDProduct, Quantity, SalePricePerUnit, TotalAmount)
                    VALUES (%s, %s, %s, %s, %s)
                """, (order_id, product_id, quantity, price, total))
                
                cur.execute("""
                    UPDATE Product 
                    SET Quantity = Quantity - %s 
                    WHERE IDProduct = %s
                """, (quantity, product_id))
                
                self.conn.commit()
        except Exception as e:
            self.conn.rollback()
            raise e
        finally:
            self.conn.autocommit = True

    def update_item_qty(self, order_id, product_id, quantity, price):
        try:
            self.conn.autocommit = False
            with self.conn.cursor() as cur:

                cur.execute("""
                    SELECT Quantity FROM SaleItems 
                    WHERE IDOrder = %s AND IDProduct = %s
                """, (order_id, product_id))
                result = cur.fetchone()
                if not result:
                    raise ValueError("Позиция не найдена")
                
                old_quantity = result[0]
                quantity_diff = quantity - old_quantity
                
                if quantity_diff > 0:
                    available_qty = self.get_product_quantity(product_id)
                    if available_qty < quantity_diff:
                        raise ValueError(f"Недостаточно товара. Доступно: {available_qty}")
                
                total = Decimal(price) * int(quantity)
                cur.execute("""
                    UPDATE SaleItems
                    SET Quantity = %s, TotalAmount = %s
                    WHERE IDOrder = %s AND IDProduct = %s
                """, (quantity, total, order_id, product_id))
                
                if quantity_diff != 0:
                    cur.execute("""
                        UPDATE Product 
                        SET Quantity = Quantity - %s 
                        WHERE IDProduct = %s
                    """, (quantity_diff, product_id))
                
                self.conn.commit()
        except Exception as e:
            self.conn.rollback()
            raise e
        finally:
            self.conn.autocommit = True

    def delete_item(self, order_id, product_id):
        try:
            self.conn.autocommit = False
            with self.conn.cursor() as cur:

                cur.execute("""
                    SELECT Quantity FROM SaleItems 
                    WHERE IDOrder = %s AND IDProduct = %s
                """, (order_id, product_id))
                result = cur.fetchone()
                if not result:
                    raise ValueError("Позиция не найдена")
                
                quantity = result[0]
                
                cur.execute("DELETE FROM SaleItems WHERE IDOrder = %s AND IDProduct = %s", (order_id, product_id))
                
                cur.execute("""
                    UPDATE Product 
                    SET Quantity = Quantity + %s 
                    WHERE IDProduct = %s
                """, (quantity, product_id))
                
                self.conn.commit()
        except Exception as e:
            self.conn.rollback()
            raise e
        finally:
            self.conn.autocommit = True

class WarehouseApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Система управления складом — Менеджер по продажам")
        self.root.geometry("1200x720")
        self.root.minsize(1000, 600)

        self.style = ttk.Style()
        self.style.configure(".", font=("Segoe UI", 9))
        self.style.configure("Treeview", rowheight=20)
        self.style.configure("TButton", padding=6)
        self.style.configure("TNotebook.Tab", padding=(8,6))

        self.bg_manager = "#D8EEFF"
        self.accent = "#2E86AB"

        self.db = None

        self.products = []
        self.categories = []
        self.warehouses = []
        self.employees = []
        self.clients = []

        self.connect()

    def connect(self):
        try:
            self.db = DB()
            self.reload_reference_data()
            self.show_manager_interface()
        except Exception as e:
            messagebox.showerror("Ошибка подключения", f"Не удалось подключиться к базе данных.\n\n{e}")
            self.root.destroy()

    def reload_reference_data(self):
        try:
            self.products = self.db.get_products()
        except Exception as e:
            print(f"Error loading products: {e}")
            self.products = []
        try:
            self.categories = self.db.get_categories()
        except Exception as e:
            print(f"Error loading categories: {e}")
            self.categories = []
        try:
            self.warehouses = self.db.get_warehouses()
        except Exception as e:
            print(f"Error loading warehouses: {e}")
            self.warehouses = []
        try:
            self.employees = self.db.get_employees()
        except Exception as e:
            print(f"Error loading employees: {e}")
            self.employees = []
        try:
            self.clients = self.db.get_clients()
            print(f"Loaded clients: {self.clients}") 
        except Exception as e:
            print(f"Error loading clients: {e}")
            self.clients = [(1, "Клиент 1"), (2, "Клиент 2"), (3, "Клиент 3")]

    def clear_window(self):
        for w in self.root.winfo_children():
            try:
                w.destroy()
            except Exception as e:
                print(f"Ошибка при уничтожении виджета: {e}")

    def show_manager_interface(self):
        self.clear_window()
        top = tk.Frame(self.root, bg=self.bg_manager, height=64)
        top.pack(fill=tk.X)
        top.pack_propagate(False)
        tk.Label(top, text="Менеджер по продажам", font=("Segoe UI", 12, "bold"), bg=self.bg_manager).pack(side=tk.LEFT, padx=10)

        notebook = ttk.Notebook(self.root)
        notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        tab_products = ttk.Frame(notebook)
        tab_orders = ttk.Frame(notebook)
        tab_create = ttk.Frame(notebook)

        notebook.add(tab_products, text="Товары")
        notebook.add(tab_orders, text="Заказы")
        notebook.add(tab_create, text="Создать заказ")

        self.build_products_tab(tab_products)
        self.build_orders_tab(tab_orders)
        self.build_create_order_tab(tab_create)

    def build_products_tab(self, parent):

        ctrl = tk.Frame(parent)
        ctrl.pack(fill=tk.X, padx=8, pady=6)

        tk.Button(ctrl, text="Обновить", command=self.on_refresh_products).pack(side=tk.LEFT, padx=4)

        tk.Label(ctrl, text="Поиск:").pack(side=tk.LEFT, padx=(12,2))
        self.prod_search_var = tk.StringVar()
        search_entry = ttk.Entry(ctrl, textvariable=self.prod_search_var, width=25)
        search_entry.pack(side=tk.LEFT)
        search_entry.bind("<Return>", lambda e: self.on_refresh_products())

        tk.Label(ctrl, text="Категория:").pack(side=tk.LEFT, padx=(8,2))
        cats = ["(все)"] + self.categories
        self.prod_cat_cb = ttk.Combobox(ctrl, values=cats, state="readonly", width=18)
        self.prod_cat_cb.set(cats[0] if cats else "(все)")
        self.prod_cat_cb.pack(side=tk.LEFT)

        tk.Label(ctrl, text="Склад:").pack(side=tk.LEFT, padx=(8,2))
        whs = ["(все)"] + self.warehouses
        self.prod_wh_cb = ttk.Combobox(ctrl, values=whs, state="readonly", width=18)
        self.prod_wh_cb.set(whs[0] if whs else "(все)")
        self.prod_wh_cb.pack(side=tk.LEFT)

        tk.Label(ctrl, text="Цена от:").pack(side=tk.LEFT, padx=(8,2))
        self.prod_price_min = ttk.Entry(ctrl, width=8)
        self.prod_price_min.pack(side=tk.LEFT)
        tk.Label(ctrl, text="до").pack(side=tk.LEFT, padx=(4,2))
        self.prod_price_max = ttk.Entry(ctrl, width=8)
        self.prod_price_max.pack(side=tk.LEFT, padx=(0,8))

        tk.Label(ctrl, text="Кол-во от:").pack(side=tk.LEFT, padx=(8,2))
        self.prod_qty_min = ttk.Entry(ctrl, width=8)
        self.prod_qty_min.pack(side=tk.LEFT)
        tk.Label(ctrl, text="до").pack(side=tk.LEFT, padx=(4,2))
        self.prod_qty_max = ttk.Entry(ctrl, width=8)
        self.prod_qty_max.pack(side=tk.LEFT, padx=(0,8))

        tk.Button(ctrl, text="Применить", command=self.on_refresh_products).pack(side=tk.LEFT, padx=6)
        tk.Button(ctrl, text="Сбросить фильтры", command=self.on_reset_products_filters).pack(side=tk.LEFT, padx=6)

        cols = ("ID", "Название", "Цена", "Категория", "Склад", "В наличии")
        self.products_tree = ttk.Treeview(parent, columns=cols, show="headings", height=22)
        for c in cols:
            self.products_tree.heading(c, text=c, command=lambda _c=c: self._sort_tree(self.products_tree, _c, False))
            self.products_tree.column(c, width=100, anchor=tk.W)
        self.products_tree.column("Название", width=280)
        self.products_tree.column("В наличии", width=80, anchor=tk.CENTER)
        self.products_tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self.products_tree.tag_configure('compact', font=("Segoe UI", 9))
        self.products_tree.tag_configure('low_stock', background='#FFF0F0', font=("Segoe UI", 9))
        self.products_tree.tag_configure('out_of_stock', background='#FFE0E0', font=("Segoe UI", 9))

        self.prod_menu = tk.Menu(self.root, tearoff=0)
        self.prod_menu.add_command(label="Добавить в заказ (диалог)", command=self.open_create_order_dialog_with_selected_product)
        self.products_tree.bind("<Button-3>", self._on_products_right_click)

        self.on_refresh_products()

    def _on_products_right_click(self, event):
        iid = self.products_tree.identify_row(event.y)
        if iid:
            self.products_tree.selection_set(iid)
            self.prod_menu.post(event.x_root, event.y_root)

    def on_refresh_products(self):

        self.reload_reference_data()
        query = self.prod_search_var.get().strip().lower()
        cat = self.prod_cat_cb.get() if hasattr(self, 'prod_cat_cb') else "(все)"
        wh = self.prod_wh_cb.get() if hasattr(self, 'prod_wh_cb') else "(все)"

        pmin = self._safe_float(self.prod_price_min.get()) if getattr(self, 'prod_price_min', None) else None
        pmax = self._safe_float(self.prod_price_max.get()) if getattr(self, 'prod_price_max', None) else None
        qmin = self._safe_int(self.prod_qty_min.get()) if getattr(self, 'prod_qty_min', None) else None
        qmax = self._safe_int(self.prod_qty_max.get()) if getattr(self, 'prod_qty_max', None) else None

        try:
            self.products = self.db.get_products()
        except Exception as e:
            print(f"Error refreshing products: {e}")
            self.products = []

        self.products_tree.delete(*self.products_tree.get_children())
        for p in self.products:
            pid, name, cost, category, warehouse, quantity = p
            if query:
                if query not in str(pid).lower() and query not in (name or "").lower():
                    continue
            if cat and cat != "(все)" and category != cat:
                continue
            if wh and wh != "(все)" and warehouse != wh:
                continue
            if pmin is not None and float(cost) < pmin:
                continue
            if pmax is not None and float(cost) > pmax:
                continue
            if qmin is not None and int(quantity) < qmin:
                continue
            if qmax is not None and int(quantity) > qmax:
                continue
            
            values = (pid, name, float(cost), category or "", warehouse or "", int(quantity))
        
            if int(quantity) == 0:
                tags = ('out_of_stock',)
            elif int(quantity) < 10:
                tags = ('low_stock',)
            else:
                tags = ('compact',)
                
            self.products_tree.insert("", tk.END, values=values, tags=tags)

    def on_reset_products_filters(self):
        if hasattr(self, 'prod_search_var'): self.prod_search_var.set("")
        if hasattr(self, 'prod_cat_cb'): self.prod_cat_cb.set("(все)")
        if hasattr(self, 'prod_wh_cb'): self.prod_wh_cb.set("(все)")
        if hasattr(self, 'prod_price_min'): self.prod_price_min.delete(0, tk.END)
        if hasattr(self, 'prod_price_max'): self.prod_price_max.delete(0, tk.END)
        if hasattr(self, 'prod_qty_min'): self.prod_qty_min.delete(0, tk.END)
        if hasattr(self, 'prod_qty_max'): self.prod_qty_max.delete(0, tk.END)
        self.on_refresh_products()

    def build_orders_tab(self, parent):
        ctrl = tk.Frame(parent)
        ctrl.pack(fill=tk.X, padx=8, pady=6)

        tk.Button(ctrl, text="Обновить", command=self.on_refresh_orders).pack(side=tk.LEFT, padx=4)

        tk.Label(ctrl, text="Клиент:").pack(side=tk.LEFT, padx=(12,2))
        client_vals = ["(все)"] + [f"{c[0]} — {c[1]}" for c in self.clients]
        self.order_client_cb = ttk.Combobox(ctrl, values=client_vals, state="readonly", width=20)
        self.order_client_cb.set(client_vals[0] if client_vals else "(все)")
        self.order_client_cb.pack(side=tk.LEFT)

        tk.Label(ctrl, text="Менеджер:").pack(side=tk.LEFT, padx=(8,2))
        emp_vals = ["(все)"] + [f"{e[0]} — {e[1]}" for e in self.employees]
        self.order_emp_cb = ttk.Combobox(ctrl, values=emp_vals, state="readonly", width=22)
        self.order_emp_cb.set(emp_vals[0] if emp_vals else "(все)")
        self.order_emp_cb.pack(side=tk.LEFT)

        tk.Label(ctrl, text="Дата от:").pack(side=tk.LEFT, padx=(8,2))
        self.date_from = ttk.Entry(ctrl, width=10)
        self.date_from.pack(side=tk.LEFT)
        tk.Label(ctrl, text="до").pack(side=tk.LEFT, padx=(4,2))
        self.date_to = ttk.Entry(ctrl, width=10)
        self.date_to.pack(side=tk.LEFT, padx=(0,8))

        tk.Label(ctrl, text="Сумма от:").pack(side=tk.LEFT, padx=(8,2))
        self.sum_min = ttk.Entry(ctrl, width=8)
        self.sum_min.pack(side=tk.LEFT, padx=(0,4))
        tk.Label(ctrl, text="до").pack(side=tk.LEFT, padx=(2,2))
        self.sum_max = ttk.Entry(ctrl, width=8)
        self.sum_max.pack(side=tk.LEFT, padx=(0,8))

        tk.Button(ctrl, text="Применить", command=self.on_refresh_orders).pack(side=tk.LEFT, padx=6)
        tk.Button(ctrl, text="Сбросить фильтры", command=self.on_reset_orders_filters).pack(side=tk.LEFT, padx=6)

        cols = ("ID", "Дата", "Клиент", "Менеджер", "Кол-во", "Сумма")
        self.orders_tree = ttk.Treeview(parent, columns=cols, show="headings", height=16)
        for c in cols:
            self.orders_tree.heading(c, text=c, command=lambda _c=c: self._sort_tree(self.orders_tree, _c, False))
            self.orders_tree.column(c, width=120)
        self.orders_tree.column("Менеджер", width=240)
        self.orders_tree.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self.orders_tree.bind("<Double-1>", self._on_order_double_click)

        items_frame = tk.LabelFrame(parent, text="Управление позициями в заказе")
        items_frame.pack(fill=tk.X, padx=8, pady=6)

        tk.Label(items_frame, text="Выберите заказ ID:").grid(row=0, column=0, padx=4, pady=6, sticky="e")
        self.order_select_cb = ttk.Combobox(items_frame, values=[], state="readonly", width=18)
        self.order_select_cb.grid(row=0, column=1, padx=4, pady=6, sticky="w")

        tk.Label(items_frame, text="Товар:").grid(row=0, column=2, padx=4, pady=6, sticky="e")
        self.order_prod_cb = ttk.Combobox(items_frame, values=self._product_display_list(), state="readonly", width=40)
        self.order_prod_cb.grid(row=0, column=3, padx=4, pady=6, sticky="w")

        tk.Label(items_frame, text="Кол-во:").grid(row=0, column=4, padx=4, pady=6, sticky="e")
        self.order_qty_spin = tk.Spinbox(items_frame, from_=1, to=10000, width=8)
        self.order_qty_spin.grid(row=0, column=5, padx=4, pady=6, sticky="w")

        self.available_qty_label = tk.Label(items_frame, text="Доступно: -", fg="gray")
        self.available_qty_label.grid(row=0, column=6, padx=8, pady=6, sticky="w")

        tk.Button(items_frame, text="Добавить в заказ", command=self._on_add_item_to_order).grid(row=0, column=7, padx=6)
        tk.Button(items_frame, text="Обновить кол-во", command=self._on_update_item_qty).grid(row=0, column=8, padx=6)
        tk.Button(items_frame, text="Удалить позицию", command=self._on_delete_item).grid(row=0, column=9, padx=6)

        tk.Button(items_frame, text="Просмотреть состав заказа", command=self._on_view_order_details).grid(row=0, column=10, padx=6)

        self.order_prod_cb.bind('<<ComboboxSelected>>', self._on_product_selected)

        self.on_refresh_orders()

    def _on_order_double_click(self, event):
        """Обработчик двойного клика по заказу"""
        selection = self.orders_tree.selection()
        if selection:
            self._on_view_order_details()

    def _on_view_order_details(self):
        """Просмотр состава выбранного заказа"""
        selection = self.orders_tree.selection()
        if not selection:
            messagebox.showwarning("Внимание", "Выберите заказ для просмотра")
            return
        
        order_id = self.orders_tree.item(selection[0])['values'][0]
        self.show_order_details(order_id)

    def show_order_details(self, order_id):
        """Показать диалог с составом заказа"""
        try:

            orders = self.db.get_orders()
            order_info = None
            for order in orders:
                if order[0] == order_id:
                    order_info = order
                    break
            
            if not order_info:
                messagebox.showerror("Ошибка", "Заказ не найден")
                return

            order_items = self.db.get_order_items(order_id)

            dlg = tk.Toplevel(self.root)
            dlg.title(f"Состав заказа #{order_id}")
            dlg.geometry("800x500")
            dlg.transient(self.root)
            dlg.grab_set()
 
            info_frame = tk.LabelFrame(dlg, text="Информация о заказе")
            info_frame.pack(fill=tk.X, padx=10, pady=10)
            
            tk.Label(info_frame, text=f"Номер заказа: {order_info[0]}", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=5)
            tk.Label(info_frame, text=f"Дата: {order_info[1]}").pack(anchor="w", padx=10, pady=2)
            tk.Label(info_frame, text=f"Клиент: {order_info[2]}").pack(anchor="w", padx=10, pady=2)
            tk.Label(info_frame, text=f"Менеджер: {order_info[3]}").pack(anchor="w", padx=10, pady=2)
            tk.Label(info_frame, text=f"Количество позиций: {order_info[4]}").pack(anchor="w", padx=10, pady=2)
            tk.Label(info_frame, text=f"Общая сумма: {float(order_info[5]):.2f} руб.", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=5)

            items_frame = tk.LabelFrame(dlg, text="Состав заказа")
            items_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

            cols = ("Товар", "Количество", "Цена за ед.", "Сумма")
            items_tree = ttk.Treeview(items_frame, columns=cols, show="headings", height=12)
            
            for col in cols:
                items_tree.heading(col, text=col)
                items_tree.column(col, width=150, anchor=tk.CENTER)
            items_tree.column("Товар", width=300)

            total_amount = 0
            for item in order_items:
                product_name, quantity, price, amount, product_id = item
                items_tree.insert("", tk.END, values=(
                    product_name,
                    quantity,
                    f"{float(price):.2f} руб.",
                    f"{float(amount):.2f} руб."
                ))
                total_amount += float(amount)

            total_frame = tk.Frame(items_frame)
            total_frame.pack(fill=tk.X, pady=5)
            tk.Label(total_frame, text=f"Итого: {total_amount:.2f} руб.", 
                    font=("Segoe UI", 11, "bold"), fg="green").pack(side=tk.RIGHT, padx=10)
            
            items_tree.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

            tk.Button(dlg, text="Закрыть", command=dlg.destroy, width=20).pack(pady=10)
            
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить состав заказа: {e}")

    def _product_display_list(self):
        return [f"{p[0]} — {p[1]} — {float(p[2]):.2f} руб. (в наличии: {p[5]})" for p in self.products]

    def _on_product_selected(self, event=None):
        """Обновляет информацию о доступном количестве при выборе товара"""
        prod_str = self.order_prod_cb.get()
        if prod_str:
            try:
                first_sep = prod_str.find(" — ")
                if first_sep == -1:
                    return
                    
                product_id = int(prod_str[:first_sep].strip())
                available_qty = self.db.get_product_quantity(product_id)
                self.available_qty_label.config(text=f"Доступно: {available_qty}")

                self.order_qty_spin.config(to=available_qty)

                if available_qty == 0:
                    self.available_qty_label.config(fg="red", text=f"Доступно: {available_qty} (нет в наличии!)")
                elif available_qty < 10:
                    self.available_qty_label.config(fg="orange", text=f"Доступно: {available_qty} (мало!)")
                else:
                    self.available_qty_label.config(fg="green", text=f"Доступно: {available_qty}")
                    
            except Exception as e:
                print(f"Error getting product quantity: {e}")
                self.available_qty_label.config(text="Доступно: -")

    def on_refresh_orders(self):
        client_sel = self.order_client_cb.get() if hasattr(self, 'order_client_cb') else "(все)"
        manager_sel = self.order_emp_cb.get() if hasattr(self, 'order_emp_cb') else "(все)"
        client_id = None
        manager_id = None
        
        if client_sel and client_sel != "(все)":
            try:
                client_id = int(client_sel.split("—")[0].strip())
            except Exception:
                client_id = None
                
        if manager_sel and manager_sel != "(все)":
            try:
                manager_id = int(manager_sel.split("—")[0].strip())
            except Exception:
                manager_id = None
                
        date_from = self._parse_date(self.date_from.get()) if getattr(self, 'date_from', None) and self.date_from.get().strip() else None
        date_to = self._parse_date(self.date_to.get()) if getattr(self, 'date_to', None) and self.date_to.get().strip() else None
        sum_min = self._safe_float(self.sum_min.get()) if getattr(self, 'sum_min', None) and self.sum_min.get().strip() else None
        sum_max = self._safe_float(self.sum_max.get()) if getattr(self, 'sum_max', None) and self.sum_max.get().strip() else None

        try:
            rows = self.db.get_orders(client_id=client_id, date_from=date_from, date_to=date_to, manager_id=manager_id, min_sum=sum_min, max_sum=sum_max)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить заказы: {e}")
            rows = []

        self.orders_tree.delete(*self.orders_tree.get_children())
        order_ids = []
        for r in rows:
            oid, odate, cid, mgr, items_count, total = r
            order_ids.append(str(oid))
            self.orders_tree.insert("", tk.END, values=(oid, odate, cid, mgr, items_count, float(total)))

        if hasattr(self, 'order_select_cb'):
            self.order_select_cb['values'] = order_ids
            if order_ids:
                self.order_select_cb.set(order_ids[0])

    def on_reset_orders_filters(self):
        if hasattr(self, 'order_client_cb'): self.order_client_cb.set("(все)")
        if hasattr(self, 'order_emp_cb'): self.order_emp_cb.set("(все)")
        if hasattr(self, 'date_from'): self.date_from.delete(0, tk.END)
        if hasattr(self, 'date_to'): self.date_to.delete(0, tk.END)
        if hasattr(self, 'sum_min'): self.sum_min.delete(0, tk.END)
        if hasattr(self, 'sum_max'): self.sum_max.delete(0, tk.END)
        self.on_refresh_orders()

    def build_create_order_tab(self, parent):
        frame = tk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        short = tk.LabelFrame(frame, text="Быстрое создание заказа")
        short.pack(fill=tk.X, padx=6, pady=6)

        tk.Label(short, text="Клиент:").grid(row=0, column=0, padx=6, pady=6, sticky="e")
        client_vals = [f"{c[0]} — {c[1]}" for c in self.clients] if self.clients else ["1 — Клиент 1", "2 — Клиент 2", "3 — Клиент 3"]
        self.quick_client_cb = ttk.Combobox(short, values=client_vals, state="readonly", width=40)
        if client_vals: 
            self.quick_client_cb.set(client_vals[0])
        else:
            self.quick_client_cb.set("")
        self.quick_client_cb.grid(row=0, column=1, padx=6, pady=6, sticky="w")

        tk.Label(short, text="Менеджер:").grid(row=1, column=0, padx=6, pady=6, sticky="e")
        emp_vals = [f"{e[0]} — {e[1]}" for e in self.employees] if self.employees else []
        self.quick_emp_cb = ttk.Combobox(short, values=emp_vals, state="readonly", width=40)
        if emp_vals: 
            self.quick_emp_cb.set(emp_vals[0])
        else:
            self.quick_emp_cb.set("")
        self.quick_emp_cb.grid(row=1, column=1, padx=6, pady=6, sticky="w")

        tk.Button(short, text="Создать пустой заказ", command=self.quick_create_order).grid(row=2, column=0, columnspan=2, pady=8)

        tk.Button(frame, text="Открыть продвинутый диалог создания заказа", command=self.open_create_order_dialog).pack(pady=10)

        self.last_order_label = tk.Label(frame, text="", font=("Segoe UI", 10), fg="blue")
        self.last_order_label.pack()

    def quick_create_order(self):
        try:
            client_sel = self.quick_client_cb.get()
            emp_sel = self.quick_emp_cb.get()
            if not client_sel:
                messagebox.showerror("Ошибка", "Выберите клиента")
                return
            if not emp_sel:
                messagebox.showerror("Ошибка", "Выберите менеджера")
                return
            client_id = int(client_sel.split("—")[0].strip())
            emp_id = int(emp_sel.split("—")[0].strip())
            order_id = self.db.create_order(client_id, emp_id, [])
            messagebox.showinfo("Успех", f"Создан заказ #{order_id}")
            self.last_order_label.config(text=f"Заказ #{order_id} создан")
            self.on_refresh_orders()
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось создать заказ: {e}")

    def open_create_order_dialog_with_selected_product(self):
        sel = self.products_tree.selection()
        pid = None
        if sel:
            vals = self.products_tree.item(sel[0])['values']
            if vals:
                pid = int(vals[0])
        self.open_create_order_dialog(preselect_product_id=pid)

    def open_create_order_dialog(self, preselect_product_id=None):
        dlg = tk.Toplevel(self.root)
        dlg.title("Диалог создания заказа")
        dlg.geometry("1000x640")
        dlg.transient(self.root)
        dlg.grab_set()

        top = tk.Frame(dlg)
        top.pack(fill=tk.X, padx=8, pady=8)
        tk.Label(top, text="Клиент:").grid(row=0, column=0, padx=6, pady=6, sticky="e")
        client_vals = [f"{c[0]} — {c[1]}" for c in self.clients] if self.clients else ["1 — Клиент 1", "2 — Клиент 2", "3 — Клиент 3"]
        client_cb = ttk.Combobox(top, values=client_vals, state="readonly", width=40)
        if client_vals: client_cb.set(client_vals[0])
        client_cb.grid(row=0, column=1, padx=6, pady=6, sticky="w")

        tk.Label(top, text="Менеджер:").grid(row=1, column=0, padx=6, pady=6, sticky="e")
        emp_vals = [f"{e[0]} — {e[1]}" for e in self.employees] if self.employees else []
        emp_cb = ttk.Combobox(top, values=emp_vals, state="readonly", width=40)
        if emp_vals: emp_cb.set(emp_vals[0])
        emp_cb.grid(row=1, column=1, padx=6, pady=6, sticky="w")

        left = tk.Frame(dlg)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=6)

        tk.Label(left, text="Каталог товаров:").pack(anchor="w")
        cols = ("ID","Название","Цена","Категория","Склад", "В наличии")
        catalog_tree = ttk.Treeview(left, columns=cols, show="headings", height=18)
        for c in cols:
            catalog_tree.heading(c, text=c)
            catalog_tree.column(c, width=100, anchor=tk.W)
        catalog_tree.column("Название", width=250)
        catalog_tree.column("В наличии", width=80, anchor=tk.CENTER)
        catalog_tree.pack(fill=tk.BOTH, expand=True)

        for p in self.products:
            pid, name, cost, cat, wh, qty = p
            catalog_tree.insert("", tk.END, values=(pid, name, float(cost), cat or "", wh or "", int(qty)))

        if preselect_product_id:
            for iid in catalog_tree.get_children():
                vals = catalog_tree.item(iid)['values']
                if int(vals[0]) == int(preselect_product_id):
                    catalog_tree.selection_set(iid)
                    catalog_tree.see(iid)
                    break

        right = tk.Frame(dlg, width=360)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=8, pady=6)

        tk.Label(right, text="Корзина:").pack(anchor="w")
        ccols = ("ID","Название","Кол-во","Цена","Сумма")
        cart_tree = ttk.Treeview(right, columns=ccols, show="headings", height=14)
        for c in ccols:
            cart_tree.heading(c, text=c)
            cart_tree.column(c, width=100, anchor=tk.W)
        cart_tree.column("Название", width=220)
        cart_tree.pack(fill=tk.BOTH, expand=True, pady=6)

        add_frame = tk.Frame(left)
        add_frame.pack(fill=tk.X, pady=6)
        
        tk.Label(add_frame, text="Кол-во").pack(side=tk.LEFT, padx=4)
        qty_spin = tk.Spinbox(add_frame, from_=1, to=10000, width=8)
        qty_spin.pack(side=tk.LEFT, padx=4)

        available_label = tk.Label(add_frame, text="Доступно: -", fg="gray")
        available_label.pack(side=tk.LEFT, padx=12)
        
        tk.Button(add_frame, text="Добавить в корзину", command=lambda: add_to_cart()).pack(side=tk.LEFT, padx=8)

        tk.Button(right, text="Удалить позицию", command=lambda: remove_from_cart()).pack(pady=6)
        tk.Button(right, text="Изменить кол-во (выделение)", command=lambda: change_qty()).pack(pady=6)

        total_var = tk.StringVar(value="0.00")
        tk.Label(right, text="Итог:", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10,0))
        tk.Label(right, textvariable=total_var, font=("Segoe UI", 12, "bold"), fg="green").pack(anchor="w", pady=4)

        btns = tk.Frame(right)
        btns.pack(pady=6)
        tk.Button(btns, text="Создать заказ", width=18, command=lambda: finalize()).pack(pady=4)
        tk.Button(btns, text="Отмена", width=18, command=dlg.destroy).pack(pady=4)

        cart = []

        def update_available_label():
            """Обновляет информацию о доступном количестве"""
            sel = catalog_tree.selection()
            if sel:
                vals = catalog_tree.item(sel[0])['values']
                available_qty = int(vals[5]) if len(vals) > 5 else 0
                available_label.config(text=f"Доступно: {available_qty}")

                qty_spin.config(to=available_qty)

                if available_qty == 0:
                    available_label.config(fg="red", text=f"Доступно: {available_qty} (нет в наличии!)")
                elif available_qty < 10:
                    available_label.config(fg="orange", text=f"Доступно: {available_qty} (мало!)")
                else:
                    available_label.config(fg="green", text=f"Доступно: {available_qty}")
            else:
                available_label.config(text="Доступно: -", fg="gray")

        def recalc_total():
            total = sum(item['qty'] * item['price'] for item in cart)
            total_var.set(f"{total:.2f}")

        def refresh_cart_display():
            cart_tree.delete(*cart_tree.get_children())
            for it in cart:
                cart_tree.insert("", tk.END, values=(it['product_id'], it['name'], it['qty'], float(it['price']), float(it['qty']*it['price'])))
            recalc_total()

        def add_to_cart():
            sel = catalog_tree.selection()
            if not sel:
                messagebox.showwarning("Внимание", "Выберите товар в каталоге")
                return
            vals = catalog_tree.item(sel[0])['values']
            pid, name, price, available_qty = int(vals[0]), vals[1], float(vals[2]), int(vals[5])
            try:
                qty = int(qty_spin.get())
            except Exception:
                qty = 1

            if qty > available_qty:
                messagebox.showerror("Ошибка", f"Недостаточно товара! Доступно: {available_qty}")
                return
                
            for it in cart:
                if it['product_id'] == pid:
                    new_total_qty = it['qty'] + qty
                    if new_total_qty > available_qty:
                        messagebox.showerror("Ошибка", f"Недостаточно товара! Доступно: {available_qty}, уже в корзине: {it['qty']}")
                        return
                    it['qty'] = new_total_qty
                    break
            else:
                cart.append({'product_id': pid, 'name': name, 'qty': qty, 'price': price})
            refresh_cart_display()

        def remove_from_cart():
            sel = cart_tree.selection()
            if not sel:
                messagebox.showwarning("Внимание", "Выберите позицию в корзине")
                return
            vals = cart_tree.item(sel[0])['values']
            pid = int(vals[0])
            nonlocal cart
            cart = [it for it in cart if it['product_id'] != pid]
            refresh_cart_display()

        def change_qty():
            sel = cart_tree.selection()
            if not sel:
                messagebox.showwarning("Внимание", "Выберите позицию в корзине")
                return
            vals = cart_tree.item(sel[0])['values']
            pid = int(vals[0])
            available_qty = 0
            for p in self.products:
                if p[0] == pid:
                    available_qty = p[5]
                    break
            
            new_qty = simpledialog.askinteger("Новое количество", f"Введите новое количество (доступно: {available_qty}):", 
                                            minvalue=1, maxvalue=available_qty)
            if new_qty is None:
                return
                
            if new_qty > available_qty:
                messagebox.showerror("Ошибка", f"Недостаточно товара! Доступно: {available_qty}")
                return
                
            for it in cart:
                if it['product_id'] == pid:
                    it['qty'] = int(new_qty)
            refresh_cart_display()

        def finalize():
            if not cart:
                messagebox.showwarning("Внимание", "Корзина пуста")
                return
            client_sel = client_cb.get()
            emp_sel = emp_cb.get()
            if not client_sel or not emp_sel:
                messagebox.showerror("Ошибка", "Выберите клиента и менеджера")
                return
            cid = int(client_sel.split("—")[0].strip())
            eid = int(emp_sel.split("—")[0].strip())
            items_payload = [{'product_id': it['product_id'], 'quantity': int(it['qty']), 'price': float(it['price'])} for it in cart]
            try:
                order_id = self.db.create_order(cid, eid, items_payload)
                messagebox.showinfo("Успех", f"Заказ #{order_id} создан")
                self.last_order_label.config(text=f"Заказ #{order_id} создан")
                self.on_refresh_orders()
                dlg.destroy()
            except Exception as e:
                messagebox.showerror("Ошибка", f"Не удалось создать заказ: {e}")

        catalog_tree.bind('<<TreeviewSelect>>', lambda e: update_available_label())
        update_available_label()

    def _on_add_item_to_order(self):
        try:
            order_sel = getattr(self, 'order_select_cb', None)
            prod_sel = getattr(self, 'order_prod_cb', None)
            if not order_sel or not prod_sel:
                messagebox.showwarning("Внимание", "Поля не заполнены")
                return
            if not order_sel.get():
                messagebox.showwarning("Внимание", "Выберите заказ")
                return
            if not prod_sel.get():
                messagebox.showwarning("Внимание", "Выберите товар")
                return
                
            order_id = int(order_sel.get())
            prod_str = prod_sel.get()

            try:
                first_sep = prod_str.find(" — ")
                if first_sep == -1:
                    raise ValueError("Неверный формат товара")

                product_id = int(prod_str[:first_sep].strip())

                rub_pos = prod_str.find("руб.")
                if rub_pos == -1:
                    raise ValueError("Не найден признак цены 'руб.'")

                price_start = prod_str.rfind(" ", 0, rub_pos - 1)
                if price_start == -1:
                    price_start = 0
                else:
                    price_start += 1
                
                price_str = prod_str[price_start:rub_pos].strip()
                price = float(price_str)

                available_qty = 0
                if "в наличии:" in prod_str:
                    qty_start = prod_str.find("в наличии:") + len("в наличии:")
                    qty_end = prod_str.find(")", qty_start)
                    if qty_end != -1:
                        qty_str = prod_str[qty_start:qty_end].strip()
                        available_qty = int(qty_str)
                    
            except Exception as e:
                print(f"Ошибка парсинга товара '{prod_str}': {e}")
                messagebox.showerror("Ошибка", f"Неверно выбран товар. Ошибка: {e}")
                return
                
            try:
                qty = int(self.order_qty_spin.get())
            except Exception:
                qty = 1

            if qty > available_qty:
                messagebox.showerror("Ошибка", f"Недостаточно товара! Доступно: {available_qty}")
                return
                
            self.db.add_item(order_id, product_id, qty, price)
            messagebox.showinfo("Успех", "Товар добавлен")
            self.on_refresh_orders()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось добавить товар: {e}")

    def _on_update_item_qty(self):
        try:
            order_sel = getattr(self, 'order_select_cb', None)
            prod_sel = getattr(self, 'order_prod_cb', None)
            if not order_sel or not prod_sel or not order_sel.get() or not prod_sel.get():
                messagebox.showwarning("Внимание", "Выберите заказ и товар")
                return
                
            order_id = int(order_sel.get())
            prod_str = prod_sel.get()

            try:
                first_sep = prod_str.find(" — ")
                if first_sep == -1:
                    raise ValueError("Неверный формат товара")
                
                product_id = int(prod_str[:first_sep].strip())
                
                rub_pos = prod_str.find("руб.")
                if rub_pos == -1:
                    raise ValueError("Не найден признак цены 'руб.'")
                
                price_start = prod_str.rfind(" ", 0, rub_pos - 1)
                if price_start == -1:
                    price_start = 0
                else:
                    price_start += 1
                
                price_str = prod_str[price_start:rub_pos].strip()
                price = float(price_str)
                
                available_qty = 0
                if "в наличии:" in prod_str:
                    qty_start = prod_str.find("в наличии:") + len("в наличии:")
                    qty_end = prod_str.find(")", qty_start)
                    if qty_end != -1:
                        qty_str = prod_str[qty_start:qty_end].strip()
                        available_qty = int(qty_str)
                    
            except Exception as e:
                print(f"Ошибка парсинга товара: {e}")
                messagebox.showerror("Ошибка", "Неверно выбран товар")
                return
                
            qty = int(self.order_qty_spin.get())

            if qty > available_qty:
                messagebox.showerror("Ошибка", f"Недостаточно товара! Доступно: {available_qty}")
                return
                
            self.db.update_item_qty(order_id, product_id, qty, price)
            messagebox.showinfo("Успех", "Количество обновлено")
            self.on_refresh_orders()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось обновить количество: {e}")

    def _on_delete_item(self):
        try:
            order_sel = getattr(self, 'order_select_cb', None)
            prod_sel = getattr(self, 'order_prod_cb', None)
            if not order_sel or not prod_sel or not order_sel.get() or not prod_sel.get():
                messagebox.showwarning("Внимание", "Выберите заказ и товар")
                return
                
            order_id = int(order_sel.get())
            prod_str = prod_sel.get()

            try:
                first_sep = prod_str.find(" — ")
                if first_sep == -1:
                    raise ValueError("Неверный формат товара")
                
                product_id = int(prod_str[:first_sep].strip())
                    
            except Exception as e:
                print(f"Ошибка парсинга товара: {e}")
                messagebox.showerror("Ошибка", "Неверно выбран товар")
                return
                
            self.db.delete_item(order_id, product_id)
            messagebox.showinfo("Успех", "Позиция удалена")
            self.on_refresh_orders()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось удалить позицию: {e}")

    def _sort_tree(self, tree, col, numeric):
        data = [(tree.set(k, col), k) for k in tree.get_children('')]
        try:
            data = [((float(d[0]) if d[0] != '' else 0.0), d[1]) for d in data]
            data.sort(key=lambda x: x[0])
            for index, item in enumerate([d[1] for d in data]):
                tree.move(item, '', index)
        except Exception:
            data.sort(key=lambda t: str(t[0]).lower())
            for index, item in enumerate([d[1] for d in data]):
                tree.move(item, '', index)

    def _parse_date(self, text):
        text = text.strip()
        if not text:
            return None
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(text, fmt).date()
            except Exception:
                pass
        raise ValueError("Неверный формат даты. Используйте YYYY-MM-DD или DD.MM.YYYY")

    def _safe_float(self, s):
        try:
            return float(s)
        except Exception:
            return None

    def _safe_int(self, s):
        try:
            return int(s)
        except Exception:
            return None

    def on_close(self):
        if messagebox.askokcancel("Выход", "Закрыть приложение?"):
            try:
                if self.db:
                    self.db.close()
            except Exception as e:
                print(f"Ошибка при закрытии БД: {e}")
            finally:
                self.root.destroy()

def main():
    try:
        root = tk.Tk()
        app = WarehouseApp(root)
        root.protocol("WM_DELETE_WINDOW", app.on_close)
        root.mainloop()
    except Exception as e:
        print(f"Критическая ошибка: {e}")
        messagebox.showerror("Ошибка", f"Критическая ошибка приложения: {e}")

if __name__ == "__main__":
    main()