# ==============================================================================
# SANTOS POS v2.0 — Sistema de Punto de Venta para Negocios Pequeños
# Tienditas, Regalos, Novedades, Papelerías, etc.
# Autor: Santos POS Team
# Licencia: Un solo pago, uso de por vida.
# ==============================================================================

import sys
import datetime
import csv
import os
import random
from pathlib import Path
from collections import defaultdict

import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('QtAgg')
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import matplotlib.ticker as mticker
from loguru import logger
import qt_material

from sqlalchemy import (create_engine, Column, Integer, String, Float, DateTime,
                        ForeignKey, Boolean, Text, func, extract)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QLineEdit, QTableWidget, QTableWidgetItem,
    QTabWidget, QStackedWidget, QFormLayout, QHeaderView, QMessageBox,
    QFrame, QGridLayout, QScrollArea, QAbstractItemView, QDialog,
    QDialogButtonBox, QComboBox, QSizePolicy, QSplitter, QTextEdit,
    QSpinBox, QDoubleSpinBox, QGroupBox, QProgressBar, QToolButton,
    QMenu, QSystemTrayIcon, QCheckBox, QDateEdit, QFileDialog,
    QGraphicsDropShadowEffect
)
from PySide6.QtCore import (Qt, Signal, Slot, QTimer, QSize, QDate,
                             QPropertyAnimation, QEasingCurve, QThread,
                             QObject, QPoint, QRect, QEvent)
from PySide6.QtGui import (QFont, QIcon, QColor, QPalette, QCursor,
                            QPainter, QPainterPath, QLinearGradient,
                            QRadialGradient, QPixmap, QBrush, QPen,
                            QKeySequence, QShortcut, QFontDatabase,
                            QAction, QTextCursor)

# ==============================================================================
# 1. CONSTANTES Y CONFIGURACIÓN
# ==============================================================================

COLOR_PRIMARY   = "#1d1e49"
COLOR_ACCENT    = "#a4b72a"
COLOR_WHITE     = "#ffffff"
COLOR_BLACK     = "#000000"
COLOR_BG        = "#f0f1f5"
COLOR_BG_DARK   = "#e8e9ef"
COLOR_DANGER    = "#e74c3c"
COLOR_WARNING   = "#f39c12"
COLOR_SUCCESS   = "#27ae60"
COLOR_SIDEBAR   = "#16172e"
COLOR_CARD      = "#ffffff"
COLOR_TEXT_MUTED= "#8892a4"
COLOR_BORDER    = "#dde2ec"
COLOR_HOVER     = "rgba(164,183,42,0.12)"

APP_VERSION = "2.0.0"
APP_NAME    = "Santos POS"
DB_PATH     = "sqlite:///santos_pos.db"

logger.add("santos_pos.log", rotation="10 MB", level="INFO",
           format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}")

# ==============================================================================
# 2. BASE DE DATOS — MODELOS Y MANAGER
# ==============================================================================

Base = declarative_base()

class Category(Base):
    __tablename__ = 'categories'
    id   = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False)
    products = relationship("Product", back_populates="category")

class Product(Base):
    __tablename__ = 'products'
    id          = Column(Integer, primary_key=True, autoincrement=True)
    barcode     = Column(String, unique=True, index=True, nullable=False)
    name        = Column(String, nullable=False)
    description = Column(String, default="")
    cost_price  = Column(Float, default=0.0)
    sale_price  = Column(Float, nullable=False)
    stock       = Column(Integer, default=0)
    stock_min   = Column(Integer, default=5)   # Alerta de stock bajo
    category_id = Column(Integer, ForeignKey('categories.id'), nullable=True)
    active      = Column(Boolean, default=True)
    created_at  = Column(DateTime, default=datetime.datetime.now)
    category    = relationship("Category", back_populates="products")
    sale_items  = relationship("SaleItem", back_populates="product")

class Sale(Base):
    __tablename__ = 'sales'
    id         = Column(Integer, primary_key=True, autoincrement=True)
    date       = Column(DateTime, default=datetime.datetime.now)
    total      = Column(Float, nullable=False)
    payment    = Column(Float, default=0.0)   # Cuánto pagó
    change     = Column(Float, default=0.0)   # Cambio dado
    payment_method = Column(String, default="efectivo")
    notes      = Column(String, default="")
    items      = relationship("SaleItem", back_populates="sale")

class SaleItem(Base):
    __tablename__ = 'sale_items'
    id         = Column(Integer, primary_key=True, autoincrement=True)
    sale_id    = Column(Integer, ForeignKey('sales.id'))
    product_id = Column(Integer, ForeignKey('products.id'))
    quantity   = Column(Integer, nullable=False)
    unit_price = Column(Float, nullable=False)
    subtotal   = Column(Float, nullable=False)
    sale       = relationship("Sale", back_populates="items")
    product    = relationship("Product", back_populates="sale_items")

class Loan(Base):
    __tablename__ = 'loans'
    id            = Column(Integer, primary_key=True, autoincrement=True)
    customer_name = Column(String, nullable=False)
    amount        = Column(Float, nullable=False)
    amount_paid   = Column(Float, default=0.0)   # Abonos parciales
    date_issued   = Column(DateTime, default=datetime.datetime.now)
    date_paid     = Column(DateTime, nullable=True)
    is_paid       = Column(Boolean, default=False)
    notes         = Column(String, default="")
    phone         = Column(String, default="")

class Expense(Base):
    """Gastos del negocio para calcular utilidad real."""
    __tablename__ = 'expenses'
    id          = Column(Integer, primary_key=True, autoincrement=True)
    date        = Column(DateTime, default=datetime.datetime.now)
    description = Column(String, nullable=False)
    amount      = Column(Float, nullable=False)
    category    = Column(String, default="General")

class DatabaseManager:
    def __init__(self, db_path=DB_PATH):
        self.engine  = create_engine(db_path, echo=False)
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self._initialize_demo()

    def get_session(self):
        return self.Session()

    def _initialize_demo(self):
        session = self.get_session()
        try:
            if session.query(Product).count() > 0:
                return
            logger.info("Inicializando base de datos con datos demo...")

            # Categorías
            cats = {n: Category(name=n) for n in
                    ["Bebidas", "Snacks", "Regalos", "Papelería", "Dulces", "Decoración"]}
            session.add_all(cats.values())
            session.flush()

            products = [
                Product(barcode="1111", name="Coca Cola 600ml",     sale_price=22.0,  cost_price=15.0, stock=50, stock_min=10, category=cats["Bebidas"]),
                Product(barcode="2222", name="Papas Sabritas",       sale_price=18.0,  cost_price=11.0, stock=30, stock_min=10, category=cats["Snacks"]),
                Product(barcode="3333", name="Oso de Peluche Chico", sale_price=150.0, cost_price=80.0, stock=10, stock_min=3,  category=cats["Regalos"]),
                Product(barcode="4444", name="Taza Decorada",        sale_price=85.0,  cost_price=40.0, stock=15, stock_min=5,  category=cats["Regalos"]),
                Product(barcode="5555", name="Caja de Chocolates",   sale_price=120.0, cost_price=65.0, stock=20, stock_min=5,  category=cats["Dulces"]),
                Product(barcode="6666", name="Cuaderno Profesional", sale_price=45.0,  cost_price=22.0, stock=25, stock_min=8,  category=cats["Papelería"]),
                Product(barcode="7777", name="Plumas de Colores",    sale_price=35.0,  cost_price=18.0, stock=40, stock_min=10, category=cats["Papelería"]),
                Product(barcode="8888", name="Globo Metálico",       sale_price=30.0,  cost_price=12.0, stock=60, stock_min=15, category=cats["Decoración"]),
                Product(barcode="9999", name="Agua Natural 1L",      sale_price=15.0,  cost_price=8.0,  stock=80, stock_min=20, category=cats["Bebidas"]),
                Product(barcode="0000", name="Chicles Trident",      sale_price=12.0,  cost_price=7.0,  stock=3,  stock_min=10, category=cats["Dulces"]),
            ]
            session.add_all(products)

            # Generar ventas de los últimos 14 días para el dashboard
            for days_ago in range(14, 0, -1):
                date = datetime.datetime.now() - datetime.timedelta(days=days_ago)
                n_sales = random.randint(2, 8)
                for _ in range(n_sales):
                    items_count = random.randint(1, 3)
                    sale_items  = []
                    total       = 0.0
                    chosen      = random.sample(products, min(items_count, len(products)))
                    for prod in chosen:
                        qty      = random.randint(1, 3)
                        subtotal = prod.sale_price * qty
                        total   += subtotal
                        sale_items.append(SaleItem(product_id=prod.id, quantity=qty,
                                                   unit_price=prod.sale_price, subtotal=subtotal))
                    sale = Sale(date=date, total=total, payment=total,
                                payment_method=random.choice(["efectivo","efectivo","tarjeta"]))
                    session.add(sale)
                    session.flush()
                    for si in sale_items:
                        si.sale_id = sale.id
                        session.add(si)

            # Préstamos demo
            loans = [
                Loan(customer_name="Doña Mary", amount=150.0, notes="Comida del día"),
                Loan(customer_name="Carlos Mecánico", amount=500.0, notes="Peluche fiado"),
                Loan(customer_name="La Señora del 12", amount=80.0, notes="Chocolates y refresco", amount_paid=40.0),
            ]
            session.add_all(loans)

            # Gastos demo
            expenses = [
                Expense(description="Renta del local",  amount=3500.0, category="Renta"),
                Expense(description="Resurtido de mercancía", amount=1200.0, category="Compras"),
                Expense(description="Luz y agua", amount=350.0, category="Servicios"),
            ]
            session.add_all(expenses)

            session.commit()
            logger.info("Datos demo creados correctamente.")
        except Exception as e:
            session.rollback()
            logger.error(f"Error inicializando demo: {e}")
        finally:
            session.close()

db = DatabaseManager()

# ==============================================================================
# 3. HELPERS Y UTILIDADES
# ==============================================================================

def shadow(widget, blur=20, color="#00000022"):
    fx = QGraphicsDropShadowEffect()
    fx.setBlurRadius(blur)
    fx.setOffset(0, 4)
    fx.setColor(QColor(color))
    widget.setGraphicsEffect(fx)
    return fx

def fmt_money(value):
    return f"${value:,.2f}"

def today_range():
    t = datetime.datetime.now().date()
    return datetime.datetime.combine(t, datetime.time.min), datetime.datetime.combine(t, datetime.time.max)

# ==============================================================================
# 4. WIDGETS REUTILIZABLES
# ==============================================================================

class KPICard(QFrame):
    """Tarjeta KPI moderna con ícono y tendencia."""
    def __init__(self, title, value, icon="●", color=COLOR_PRIMARY,
                 subtitle="", trend=None, parent=None):
        super().__init__(parent)
        self.setObjectName("kpiCard")
        self.setStyleSheet(f"""
            #kpiCard {{
                background: {COLOR_CARD};
                border-radius: 14px;
                border-top: 4px solid {color};
            }}
            QLabel {{ border: none; background: transparent; }}
        """)
        shadow(self, 15, "#0000001a")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(6)

        # Header row
        h = QHBoxLayout()
        lbl_icon = QLabel(icon)
        lbl_icon.setStyleSheet(f"font-size:22px; color:{color};")
        lbl_title = QLabel(title.upper())
        lbl_title.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:11px; font-weight:700; letter-spacing:1px;")
        h.addWidget(lbl_icon)
        h.addWidget(lbl_title, 1)
        lay.addLayout(h)

        self.lbl_value = QLabel(str(value))
        self.lbl_value.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:30px; font-weight:800;")
        lay.addWidget(self.lbl_value)

        if subtitle:
            lbl_sub = QLabel(subtitle)
            lbl_sub.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:11px;")
            lay.addWidget(lbl_sub)

        if trend is not None:
            tcolor = COLOR_SUCCESS if trend >= 0 else COLOR_DANGER
            tsign  = "↑" if trend >= 0 else "↓"
            lbl_trend = QLabel(f"{tsign} {abs(trend):.1f}% vs ayer")
            lbl_trend.setStyleSheet(f"color:{tcolor}; font-size:11px; font-weight:600;")
            lay.addWidget(lbl_trend)

        self.setMinimumHeight(130)

    def update_value(self, value):
        self.lbl_value.setText(str(value))


class NavButton(QPushButton):
    def __init__(self, icon_text, label, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFixedHeight(52)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 0, 10, 0)
        lay.setSpacing(12)

        self._icon = QLabel(icon_text)
        self._icon.setStyleSheet("font-size:18px; background:transparent; border:none;")
        self._icon.setFixedWidth(24)

        self._label = QLabel(label)
        self._label.setStyleSheet("font-size:13px; font-weight:600; background:transparent; border:none;")

        self._indicator = QFrame()
        self._indicator.setFixedSize(4, 28)
        self._indicator.setStyleSheet(f"background:{COLOR_ACCENT}; border-radius:2px;")
        self._indicator.setVisible(False)

        lay.addWidget(self._indicator)
        lay.addWidget(self._icon)
        lay.addWidget(self._label, 1)

        self._update_style(False)
        self.toggled.connect(self._update_style)

    def _update_style(self, checked):
        self._indicator.setVisible(checked)
        if checked:
            self._icon.setStyleSheet(f"font-size:18px; background:transparent; border:none; color:{COLOR_ACCENT};")
            self._label.setStyleSheet(f"font-size:13px; font-weight:700; background:transparent; border:none; color:{COLOR_WHITE};")
            self.setStyleSheet(f"QPushButton{{background:rgba(164,183,42,0.15);border:none;border-radius:0;}}")
        else:
            self._icon.setStyleSheet(f"font-size:18px; background:transparent; border:none; color:#6b7280;")
            self._label.setStyleSheet(f"font-size:13px; font-weight:600; background:transparent; border:none; color:#9ca3af;")
            self.setStyleSheet(f"QPushButton{{background:transparent;border:none;border-radius:0;}}QPushButton:hover{{background:rgba(255,255,255,0.05);}}")


class SearchLineEdit(QLineEdit):
    """Campo de búsqueda estilizado con ícono."""
    def __init__(self, placeholder="Buscar...", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setMinimumHeight(40)
        self.setStyleSheet(f"""
            QLineEdit {{
                background: {COLOR_WHITE};
                border: 2px solid {COLOR_BORDER};
                border-radius: 8px;
                padding: 0 12px 0 36px;
                font-size: 13px;
                color: {COLOR_PRIMARY};
            }}
            QLineEdit:focus {{
                border-color: {COLOR_ACCENT};
            }}
        """)


class PrimaryButton(QPushButton):
    def __init__(self, text, icon="", color=COLOR_ACCENT, parent=None):
        super().__init__(f"{icon}  {text}".strip() if icon else text, parent)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setMinimumHeight(40)
        self.setFont(QFont("Segoe UI", 11, QFont.Bold))
        self.setStyleSheet(f"""
            QPushButton {{
                background:{color}; color:{COLOR_WHITE};
                border:none; border-radius:8px; padding:0 20px;
                font-weight:700;
            }}
            QPushButton:hover {{ background:{_darken(color)}; }}
            QPushButton:pressed {{ background:{_darken(color, 20)}; }}
        """)


class SecondaryButton(QPushButton):
    def __init__(self, text, icon="", parent=None):
        super().__init__(f"{icon}  {text}".strip() if icon else text, parent)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setMinimumHeight(40)
        self.setFont(QFont("Segoe UI", 11, QFont.Bold))
        self.setStyleSheet(f"""
            QPushButton {{
                background:transparent; color:{COLOR_PRIMARY};
                border:2px solid {COLOR_BORDER}; border-radius:8px; padding:0 20px;
                font-weight:600;
            }}
            QPushButton:hover {{
                border-color:{COLOR_PRIMARY}; background:{COLOR_BG};
            }}
        """)


def _darken(hex_color, amount=15):
    """Oscurece un color hex."""
    try:
        c = QColor(hex_color)
        h, s, v, a = c.getHsv()
        c.setHsv(h, s, max(0, v - amount), a)
        return c.name()
    except:
        return hex_color


class SectionCard(QFrame):
    """Contenedor tipo card para secciones."""
    def __init__(self, title="", parent=None):
        super().__init__(parent)
        self.setObjectName("sectionCard")
        self.setStyleSheet(f"""
            #sectionCard {{
                background:{COLOR_CARD};
                border-radius:14px;
                border:1px solid {COLOR_BORDER};
            }}
            QLabel {{ background:transparent; border:none; }}
        """)
        shadow(self, 12, "#0000000f")
        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(20, 16, 20, 20)
        self._main_layout.setSpacing(12)

        if title:
            lbl = QLabel(title)
            lbl.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:15px; font-weight:700;")
            self._main_layout.addWidget(lbl)
            sep = QFrame()
            sep.setFrameShape(QFrame.HLine)
            sep.setStyleSheet(f"color:{COLOR_BORDER};")
            self._main_layout.addWidget(sep)

    def content_layout(self):
        return self._main_layout


class StyledTable(QTableWidget):
    def __init__(self, cols, headers, parent=None):
        super().__init__(0, cols, parent)
        self.setHorizontalHeaderLabels(headers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE};
                border:none;
                border-radius:8px;
                gridline-color:transparent;
                selection-background-color:{COLOR_ACCENT}22;
                selection-color:{COLOR_PRIMARY};
                font-size:13px;
            }}
            QHeaderView::section {{
                background:{COLOR_BG};
                color:{COLOR_TEXT_MUTED};
                font-size:11px;
                font-weight:700;
                letter-spacing:1px;
                text-transform:uppercase;
                border:none;
                padding:10px 12px;
            }}
            QTableWidget::item {{
                padding:10px 12px;
                border-bottom:1px solid {COLOR_BG};
            }}
            QTableWidget::item:selected {{
                background:{COLOR_ACCENT}22;
            }}
            QTableWidget QScrollBar:vertical {{
                width:6px;
                background:{COLOR_BG};
            }}
            QTableWidget QScrollBar::handle:vertical {{
                background:{COLOR_ACCENT};
                border-radius:3px;
            }}
        """)
        self.horizontalHeader().setStretchLastSection(True)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)


# ==============================================================================
# 5. MÓDULO: DASHBOARD
# ==============================================================================

class MplCanvas(FigureCanvas):
    def __init__(self, width=5, height=3, dpi=100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.fig.patch.set_facecolor("none")
        super().__init__(self.fig)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)


class DashboardView(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(f"background:{COLOR_BG};")
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")

        container = QWidget()
        container.setStyleSheet("background:transparent;")
        self.main_lay = QVBoxLayout(container)
        self.main_lay.setContentsMargins(28, 24, 28, 28)
        self.main_lay.setSpacing(20)

        # Header
        h_lay = QHBoxLayout()
        col = QVBoxLayout()
        self.lbl_greeting = QLabel("Buenos días 👋")
        self.lbl_greeting.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:14px;")
        lbl_h = QLabel("Dashboard")
        lbl_h.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:28px; font-weight:800;")
        col.addWidget(self.lbl_greeting)
        col.addWidget(lbl_h)
        h_lay.addLayout(col)
        h_lay.addStretch()

        btn_refresh = PrimaryButton("Actualizar", "🔄", COLOR_PRIMARY)
        btn_refresh.clicked.connect(self.refresh_data)
        btn_refresh.setFixedWidth(140)
        h_lay.addWidget(btn_refresh)
        self.main_lay.addLayout(h_lay)

        # KPI grid
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(14)
        self.main_lay.addLayout(self.kpi_grid)

        # Graficas row
        charts_lay = QHBoxLayout()
        charts_lay.setSpacing(14)

        self.card_sales_chart = SectionCard("Ventas Últimos 14 Días")
        self.canvas_sales = MplCanvas(6, 3)
        self.card_sales_chart.content_layout().addWidget(self.canvas_sales)
        charts_lay.addWidget(self.card_sales_chart, 3)

        self.card_cat_chart = SectionCard("Ventas por Categoría")
        self.canvas_cat = MplCanvas(4, 3)
        self.card_cat_chart.content_layout().addWidget(self.canvas_cat)
        charts_lay.addWidget(self.card_cat_chart, 2)

        self.main_lay.addLayout(charts_lay)

        # Bottom row
        bottom_lay = QHBoxLayout()
        bottom_lay.setSpacing(14)

        self.card_top = SectionCard("🏆 Top 5 Productos")
        self.tbl_top = StyledTable(3, ["Producto", "Vendidos", "Ingresos"])
        self.card_top.content_layout().addWidget(self.tbl_top)
        bottom_lay.addWidget(self.card_top, 1)

        self.card_lowstock = SectionCard("⚠️ Stock Bajo")
        self.tbl_low = StyledTable(3, ["Producto", "Stock", "Mínimo"])
        self.card_lowstock.content_layout().addWidget(self.tbl_low)
        bottom_lay.addWidget(self.card_lowstock, 1)

        self.card_loans = SectionCard("📒 Fiados Pendientes")
        self.tbl_loans = StyledTable(3, ["Cliente", "Monto", "Días"])
        self.card_loans.content_layout().addWidget(self.tbl_loans)
        bottom_lay.addWidget(self.card_loans, 1)

        self.main_lay.addLayout(bottom_lay)

        scroll.setWidget(container)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)

        self._update_greeting()
        self.refresh_data()

        # Auto-refresh cada 60s
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_data)
        self._timer.start(60000)

    def _update_greeting(self):
        h = datetime.datetime.now().hour
        g = "Buenos días" if h < 12 else ("Buenas tardes" if h < 18 else "Buenas noches")
        self.lbl_greeting.setText(f"{g} — {datetime.datetime.now().strftime('%A %d de %B, %Y').capitalize()} 📅")

    def refresh_data(self):
        self._update_greeting()
        session = db.get_session()
        try:
            today_s, today_e = today_range()
            yesterday_s = today_s - datetime.timedelta(days=1)
            yesterday_e = today_s

            # Ventas hoy
            v_today = session.query(func.sum(Sale.total)).filter(
                Sale.date >= today_s, Sale.date <= today_e).scalar() or 0.0

            # Ventas ayer
            v_yest = session.query(func.sum(Sale.total)).filter(
                Sale.date >= yesterday_s, Sale.date < today_s).scalar() or 0.001

            trend = ((v_today - v_yest) / v_yest) * 100 if v_yest else 0

            # Tickets hoy
            tickets = session.query(func.count(Sale.id)).filter(
                Sale.date >= today_s).scalar() or 0

            # Préstamos pendientes
            loans_sum = session.query(func.sum(
                Loan.amount - Loan.amount_paid)).filter(Loan.is_paid == False).scalar() or 0.0

            # Stock bajo
            low_stock = session.query(func.count(Product.id)).filter(
                Product.stock <= Product.stock_min, Product.active == True).scalar() or 0

            # Utilidad bruta hoy
            items_today = (session.query(SaleItem, Product)
                          .join(Product, SaleItem.product_id == Product.id)
                          .join(Sale, SaleItem.sale_id == Sale.id)
                          .filter(Sale.date >= today_s).all())
            ganancia = sum((si.unit_price - p.cost_price) * si.quantity for si, p in items_today)

            # Actualizar KPIs
            for i in reversed(range(self.kpi_grid.count())):
                self.kpi_grid.itemAt(i).widget().setParent(None)

            kpis = [
                KPICard("Ventas Hoy",        fmt_money(v_today),   "💰", COLOR_ACCENT,   f"{tickets} tickets",   trend),
                KPICard("Utilidad Bruta",     fmt_money(ganancia),  "📈", COLOR_SUCCESS,  "Hoy"),
                KPICard("Fiados Pendientes",  fmt_money(loans_sum), "📒", COLOR_DANGER,   "Por cobrar"),
                KPICard("Stock Bajo",         str(low_stock),       "📦", COLOR_WARNING,  "Productos a surtir"),
            ]
            for i, kpi in enumerate(kpis):
                self.kpi_grid.addWidget(kpi, 0, i)

            # Gráfica de ventas 14 días
            fourteen = datetime.datetime.now() - datetime.timedelta(days=14)
            rows = (session.query(func.date(Sale.date), func.sum(Sale.total))
                   .filter(Sale.date >= fourteen)
                   .group_by(func.date(Sale.date))
                   .order_by(func.date(Sale.date)).all())

            fig = self.canvas_sales.fig
            fig.clear()
            ax = fig.add_subplot(111)
            if rows:
                dates  = [r[0] for r in rows]
                totals = [r[1] for r in rows]
                x = range(len(dates))
                ax.fill_between(x, totals, alpha=0.15, color=COLOR_ACCENT)
                ax.plot(x, totals, color=COLOR_ACCENT, linewidth=2.5, marker='o', markersize=5)
                ax.set_xticks(x)
                ax.set_xticklabels([str(d)[-5:] for d in dates], rotation=45, fontsize=8)
                ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"${x:,.0f}"))
                ax.set_facecolor("none")
                ax.spines[:].set_visible(False)
                ax.tick_params(colors="#8892a4", labelsize=8)
                ax.grid(axis='y', color="#e8e9ef", linewidth=0.8)
            else:
                ax.text(0.5, 0.5, "Sin datos", ha='center', va='center', color=COLOR_TEXT_MUTED)
                ax.set_facecolor("none")
            fig.tight_layout()
            self.canvas_sales.draw()

            # Gráfica por categoría
            cat_rows = (session.query(Category.name, func.sum(SaleItem.subtotal))
                       .join(Product, SaleItem.product_id == Product.id)
                       .join(Category, Product.category_id == Category.id)
                       .join(Sale, SaleItem.sale_id == Sale.id)
                       .filter(Sale.date >= fourteen)
                       .group_by(Category.name).all())

            fig2 = self.canvas_cat.fig
            fig2.clear()
            ax2 = fig2.add_subplot(111)
            if cat_rows:
                names  = [r[0] for r in cat_rows]
                values = [r[1] for r in cat_rows]
                colors = [COLOR_PRIMARY, COLOR_ACCENT, COLOR_SUCCESS, COLOR_WARNING,
                          COLOR_DANGER, "#9b59b6"][:len(names)]
                wedges, texts, autotexts = ax2.pie(
                    values, labels=None, colors=colors, autopct='%1.0f%%',
                    startangle=90, pctdistance=0.75,
                    wedgeprops=dict(width=0.55, edgecolor='white', linewidth=2))
                for at in autotexts:
                    at.set_fontsize(8)
                    at.set_color('white')
                ax2.legend(names, loc='lower center', bbox_to_anchor=(0.5, -0.15),
                          ncol=2, fontsize=7, frameon=False)
                ax2.set_facecolor("none")
            else:
                ax2.text(0.5, 0.5, "Sin datos", ha='center', va='center', color=COLOR_TEXT_MUTED)
                ax2.set_facecolor("none")
            fig2.tight_layout()
            self.canvas_cat.draw()

            # Top 5 productos
            top = (session.query(Product.name,
                                 func.sum(SaleItem.quantity),
                                 func.sum(SaleItem.subtotal))
                  .join(SaleItem, Product.id == SaleItem.product_id)
                  .join(Sale, SaleItem.sale_id == Sale.id)
                  .filter(Sale.date >= fourteen)
                  .group_by(Product.id)
                  .order_by(func.sum(SaleItem.quantity).desc())
                  .limit(5).all())

            self.tbl_top.setRowCount(len(top))
            for r, (name, qty, rev) in enumerate(top):
                self.tbl_top.setItem(r, 0, QTableWidgetItem(name))
                self.tbl_top.setItem(r, 1, QTableWidgetItem(str(int(qty or 0))))
                self.tbl_top.setItem(r, 2, QTableWidgetItem(fmt_money(rev or 0)))

            # Stock bajo
            low_prods = (session.query(Product)
                        .filter(Product.stock <= Product.stock_min, Product.active == True)
                        .order_by(Product.stock.asc()).limit(8).all())
            self.tbl_low.setRowCount(len(low_prods))
            for r, p in enumerate(low_prods):
                self.tbl_low.setItem(r, 0, QTableWidgetItem(p.name))
                item_s = QTableWidgetItem(str(p.stock))
                if p.stock == 0:
                    item_s.setForeground(QColor(COLOR_DANGER))
                    item_s.setFont(QFont("Segoe UI", 10, QFont.Bold))
                self.tbl_low.setItem(r, 1, item_s)
                self.tbl_low.setItem(r, 2, QTableWidgetItem(str(p.stock_min)))

            # Fiados pendientes
            loans = (session.query(Loan).filter(Loan.is_paid == False)
                    .order_by(Loan.date_issued.asc()).limit(8).all())
            self.tbl_loans.setRowCount(len(loans))
            today_d = datetime.datetime.now().date()
            for r, l in enumerate(loans):
                days = (today_d - l.date_issued.date()).days
                pending = l.amount - l.amount_paid
                self.tbl_loans.setItem(r, 0, QTableWidgetItem(l.customer_name))
                self.tbl_loans.setItem(r, 1, QTableWidgetItem(fmt_money(pending)))
                item_d = QTableWidgetItem(f"{days}d")
                if days > 7:
                    item_d.setForeground(QColor(COLOR_DANGER))
                self.tbl_loans.setItem(r, 2, item_d)

        except Exception as e:
            logger.error(f"Dashboard error: {e}")
        finally:
            session.close()


# ==============================================================================
# 6. MÓDULO: PUNTO DE VENTA (POS)
# ==============================================================================

class PaymentDialog(QDialog):
    """Diálogo de cobro con cálculo de cambio."""
    def __init__(self, total, parent=None):
        super().__init__(parent)
        self.total = total
        self.setWindowTitle("Cobrar Venta")
        self.setFixedSize(380, 320)
        self.setStyleSheet(f"""
            QDialog {{
                background:{COLOR_BG};
                border-radius:12px;
            }}
            QLabel {{ background:transparent; color:{COLOR_PRIMARY}; }}
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(16)

        # Total
        lbl_t = QLabel(f"Total a cobrar")
        lbl_t.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        lbl_total = QLabel(fmt_money(total))
        lbl_total.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:36px; font-weight:800;")
        lay.addWidget(lbl_t)
        lay.addWidget(lbl_total)

        # Método de pago
        lbl_m = QLabel("Método de pago")
        lbl_m.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        self.cmb_method = QComboBox()
        self.cmb_method.addItems(["Efectivo", "Tarjeta", "Transferencia", "Fiado"])
        self.cmb_method.setStyleSheet(f"""
            QComboBox {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:8px; padding:8px; font-size:13px; color:{COLOR_PRIMARY};
            }}
        """)
        self.cmb_method.currentTextChanged.connect(self._on_method_change)
        lay.addWidget(lbl_m)
        lay.addWidget(self.cmb_method)

        # Monto recibido
        self.lbl_paid = QLabel("Monto recibido ($)")
        self.lbl_paid.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        self.inp_paid = QLineEdit(f"{total:.2f}")
        self.inp_paid.setMinimumHeight(44)
        self.inp_paid.setStyleSheet(f"""
            QLineEdit {{
                background:{COLOR_WHITE}; border:2px solid {COLOR_BORDER};
                border-radius:8px; padding:0 12px; font-size:18px; font-weight:700;
                color:{COLOR_PRIMARY};
            }}
            QLineEdit:focus {{ border-color:{COLOR_ACCENT}; }}
        """)
        self.inp_paid.textChanged.connect(self._calc_change)
        lay.addWidget(self.lbl_paid)
        lay.addWidget(self.inp_paid)

        # Cambio
        self.lbl_change_v = QLabel("Cambio: $0.00")
        self.lbl_change_v.setStyleSheet(f"color:{COLOR_SUCCESS}; font-size:20px; font-weight:700;")
        lay.addWidget(self.lbl_change_v)

        # Botones
        btns = QDialogButtonBox()
        btn_ok = PrimaryButton("✓  Cobrar", color=COLOR_SUCCESS)
        btn_ok.setMinimumHeight(44)
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.setMinimumHeight(44)
        btn_ok.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        lay.addWidget(btn_ok)
        lay.addWidget(btn_cancel)

        self._calc_change()

    def _on_method_change(self, method):
        is_cash = method == "Efectivo"
        self.lbl_paid.setVisible(is_cash)
        self.inp_paid.setVisible(is_cash)
        self.lbl_change_v.setVisible(is_cash)

    def _calc_change(self):
        try:
            paid = float(self.inp_paid.text())
            change = paid - self.total
            color = COLOR_SUCCESS if change >= 0 else COLOR_DANGER
            self.lbl_change_v.setText(f"Cambio: {fmt_money(max(0, change))}")
            self.lbl_change_v.setStyleSheet(f"color:{color}; font-size:20px; font-weight:700;")
        except:
            self.lbl_change_v.setText("Cambio: —")

    def get_values(self):
        method = self.cmb_method.currentText().lower()
        try:
            paid = float(self.inp_paid.text()) if method == "efectivo" else self.total
        except:
            paid = self.total
        return method, paid, max(0, paid - self.total)


class SaleTab(QWidget):
    sale_completed = Signal()

    def __init__(self, tab_id):
        super().__init__()
        self.tab_id = tab_id
        self.cart   = []
        self.total  = 0.0
        self.setStyleSheet(f"background:{COLOR_BG};")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        # ── Buscador ──────────────────────────────────────────────
        search_card = QFrame()
        search_card.setStyleSheet(f"""
            QFrame {{
                background:{COLOR_WHITE}; border-radius:10px;
                border:1px solid {COLOR_BORDER};
            }}
            QLabel {{ background:transparent; border:none; }}
        """)
        s_lay = QHBoxLayout(search_card)
        s_lay.setContentsMargins(12, 8, 12, 8)

        lbl_ic = QLabel("🔍")
        lbl_ic.setStyleSheet("font-size:18px;")
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Código de barras o nombre del producto — Enter para agregar")
        self.txt_search.setStyleSheet(f"""
            QLineEdit {{
                border:none; background:transparent;
                font-size:14px; color:{COLOR_PRIMARY};
            }}
        """)
        self.txt_search.setMinimumHeight(38)
        self.txt_search.returnPressed.connect(self._add_product)
        self.txt_search.textChanged.connect(self._live_search)

        # Sugerencias dropdown (autocomplete)
        self.lst_suggest = QTableWidget(0, 3)
        self.lst_suggest.setHorizontalHeaderLabels(["Código", "Producto", "Precio"])
        self.lst_suggest.setVisible(False)
        self.lst_suggest.setFixedHeight(160)
        self.lst_suggest.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.lst_suggest.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.lst_suggest.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:8px; font-size:12px;
            }}
            QTableWidget::item:selected {{ background:{COLOR_ACCENT}33; }}
            QHeaderView::section {{
                background:{COLOR_BG}; border:none;
                font-size:10px; font-weight:700; padding:4px;
                color:{COLOR_TEXT_MUTED};
            }}
        """)
        self.lst_suggest.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.lst_suggest.doubleClicked.connect(self._select_suggestion)

        btn_add = PrimaryButton("Agregar", "＋")
        btn_add.setFixedWidth(120)
        btn_add.clicked.connect(self._add_product)

        s_lay.addWidget(lbl_ic)
        s_lay.addWidget(self.txt_search, 1)
        s_lay.addWidget(btn_add)
        lay.addWidget(search_card)
        lay.addWidget(self.lst_suggest)

        # ── Carrito ───────────────────────────────────────────────
        self.tbl_cart = QTableWidget(0, 6)
        self.tbl_cart.setHorizontalHeaderLabels(["", "CÓDIGO", "PRODUCTO", "PRECIO", "CANT", "SUBTOTAL"])
        self.tbl_cart.setColumnWidth(0, 36)  # delete btn
        self.tbl_cart.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.tbl_cart.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_cart.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_cart.setAlternatingRowColors(True)
        self.tbl_cart.verticalHeader().setVisible(False)
        self.tbl_cart.setShowGrid(False)
        self.tbl_cart.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE}; border-radius:10px;
                border:1px solid {COLOR_BORDER}; font-size:13px;
            }}
            QHeaderView::section {{
                background:{COLOR_BG}; border:none;
                font-size:10px; font-weight:700; padding:8px; color:{COLOR_TEXT_MUTED};
            }}
            QTableWidget::item {{ padding:8px; border-bottom:1px solid {COLOR_BG}; }}
        """)
        self.tbl_cart.cellDoubleClicked.connect(self._edit_quantity)
        lay.addWidget(self.tbl_cart, 1)

        # ── Footer (Total + Cobrar) ───────────────────────────────
        footer = QFrame()
        footer.setStyleSheet(f"""
            QFrame {{
                background:{COLOR_WHITE}; border-radius:10px;
                border:1px solid {COLOR_BORDER};
            }}
            QLabel {{ background:transparent; border:none; }}
        """)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(20, 12, 20, 12)

        btn_clear = SecondaryButton("🗑 Limpiar")
        btn_clear.setFixedWidth(120)
        btn_clear.clicked.connect(self._clear_cart)

        btn_del = SecondaryButton("− Quitar")
        btn_del.setFixedWidth(120)
        btn_del.clicked.connect(self._remove_selected)

        self.lbl_items = QLabel("0 artículos")
        self.lbl_items.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")

        self.lbl_total = QLabel("$0.00")
        self.lbl_total.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:32px; font-weight:800;")

        btn_pay = PrimaryButton("COBRAR  F12", color=COLOR_ACCENT)
        btn_pay.setMinimumHeight(52)
        btn_pay.setMinimumWidth(180)
        btn_pay.setFont(QFont("Segoe UI", 14, QFont.Bold))
        btn_pay.clicked.connect(self._checkout)

        f_lay.addWidget(btn_clear)
        f_lay.addWidget(btn_del)
        f_lay.addStretch()
        f_lay.addWidget(self.lbl_items)
        f_lay.addSpacing(20)
        f_lay.addWidget(self.lbl_total)
        f_lay.addSpacing(20)
        f_lay.addWidget(btn_pay)
        lay.addWidget(footer)

        # Shortcut F12
        sc = QShortcut(QKeySequence("F12"), self)
        sc.activated.connect(self._checkout)

    def _live_search(self, text):
        if len(text) < 2:
            self.lst_suggest.setVisible(False)
            return
        session = db.get_session()
        results = (session.query(Product)
                  .filter(Product.active == True,
                          (Product.barcode.ilike(f"%{text}%") |
                           Product.name.ilike(f"%{text}%")))
                  .limit(6).all())
        session.close()
        self._suggest_products = results
        if results:
            self.lst_suggest.setRowCount(len(results))
            for r, p in enumerate(results):
                self.lst_suggest.setItem(r, 0, QTableWidgetItem(p.barcode))
                self.lst_suggest.setItem(r, 1, QTableWidgetItem(p.name))
                self.lst_suggest.setItem(r, 2, QTableWidgetItem(fmt_money(p.sale_price)))
            self.lst_suggest.setVisible(True)
        else:
            self.lst_suggest.setVisible(False)

    def _select_suggestion(self, idx):
        p = self._suggest_products[idx.row()]
        self._add_to_cart(p)
        self.lst_suggest.setVisible(False)
        self.txt_search.clear()

    def _add_product(self):
        q = self.txt_search.text().strip()
        if not q:
            return
        session = db.get_session()
        p = session.query(Product).filter(
            Product.active == True,
            (Product.barcode == q) | (Product.name.ilike(f"%{q}%"))
        ).first()
        session.close()
        if p:
            self._add_to_cart(p)
            self.lst_suggest.setVisible(False)
            self.txt_search.clear()
        else:
            QMessageBox.warning(self, "No encontrado", f'No existe "{q}" en el inventario.')
            self.txt_search.selectAll()

    def _add_to_cart(self, product):
        for item in self.cart:
            if item['id'] == product.id:
                item['qty'] += 1
                self._refresh_table()
                return
        self.cart.append({
            'id': product.id, 'barcode': product.barcode,
            'name': product.name, 'price': product.sale_price,
            'qty': 1, 'stock': product.stock
        })
        self._refresh_table()

    def _edit_quantity(self, row, col):
        if col != 4:
            return
        from PySide6.QtWidgets import QInputDialog
        item = self.cart[row]
        qty, ok = QInputDialog.getInt(self, "Cantidad", f"Cantidad de {item['name']}:",
                                      item['qty'], 1, 9999)
        if ok:
            self.cart[row]['qty'] = qty
            self._refresh_table()

    def _remove_selected(self):
        row = self.tbl_cart.currentRow()
        if row >= 0:
            del self.cart[row]
            self._refresh_table()

    def _clear_cart(self):
        if not self.cart:
            return
        if QMessageBox.question(self, "Limpiar carrito",
                                "¿Vaciar el carrito actual?",
                                QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self.cart.clear()
            self._refresh_table()

    def _refresh_table(self):
        self.tbl_cart.setRowCount(len(self.cart))
        self.total = 0.0
        for r, item in enumerate(self.cart):
            sub = item['price'] * item['qty']
            self.total += sub

            # Botón eliminar
            btn = QPushButton("✕")
            btn.setFixedSize(28, 28)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background:#fee2e2; color:{COLOR_DANGER};
                    border:none; border-radius:4px; font-weight:700; font-size:12px;
                }}
                QPushButton:hover {{ background:{COLOR_DANGER}; color:white; }}
            """)
            btn.clicked.connect(lambda _, x=r: self._delete_row(x))
            self.tbl_cart.setCellWidget(r, 0, btn)

            self.tbl_cart.setItem(r, 1, QTableWidgetItem(item['barcode']))
            self.tbl_cart.setItem(r, 2, QTableWidgetItem(item['name']))
            self.tbl_cart.setItem(r, 3, QTableWidgetItem(fmt_money(item['price'])))

            # Cantidad editable visualmente
            qty_item = QTableWidgetItem(str(item['qty']))
            qty_item.setTextAlignment(Qt.AlignCenter)
            qty_item.setFont(QFont("Segoe UI", 11, QFont.Bold))
            self.tbl_cart.setItem(r, 4, qty_item)

            sub_item = QTableWidgetItem(fmt_money(sub))
            sub_item.setFont(QFont("Segoe UI", 11, QFont.Bold))
            sub_item.setForeground(QColor(COLOR_PRIMARY))
            self.tbl_cart.setItem(r, 5, sub_item)

        n = sum(i['qty'] for i in self.cart)
        self.lbl_items.setText(f"{n} artículo{'s' if n != 1 else ''}")
        self.lbl_total.setText(fmt_money(self.total))

    def _delete_row(self, row):
        if 0 <= row < len(self.cart):
            del self.cart[row]
            self._refresh_table()

    def _checkout(self):
        if not self.cart:
            QMessageBox.information(self, "Carrito vacío", "Agrega artículos antes de cobrar.")
            return
        dlg = PaymentDialog(self.total, self)
        if dlg.exec() != QDialog.Accepted:
            return
        method, paid, change = dlg.get_values()

        session = db.get_session()
        try:
            sale = Sale(total=self.total, payment=paid, change=change, payment_method=method)
            session.add(sale)
            session.flush()
            for item in self.cart:
                si = SaleItem(sale_id=sale.id, product_id=item['id'],
                              quantity=item['qty'], unit_price=item['price'],
                              subtotal=item['price'] * item['qty'])
                session.add(si)
                prod = session.get(Product, item['id'])
                if prod:
                    prod.stock = max(0, prod.stock - item['qty'])
            session.commit()
            logger.info(f"Venta #{sale.id} — ${self.total:.2f} ({method})")
            # Mostrar cambio
            msg = f"✅ Venta registrada\n\nTotal: {fmt_money(self.total)}\n"
            if method == "efectivo":
                msg += f"Pagó: {fmt_money(paid)}\nCambio: {fmt_money(change)}"
            QMessageBox.information(self, "Cobro exitoso", msg)
            self.cart.clear()
            self._refresh_table()
            self.sale_completed.emit()
        except Exception as e:
            session.rollback()
            logger.error(f"Error en venta: {e}")
            QMessageBox.critical(self, "Error", str(e))
        finally:
            session.close()


class POSView(QWidget):
    def __init__(self, on_sale_done):
        super().__init__()
        self.on_sale_done = on_sale_done
        self.setStyleSheet(f"background:{COLOR_BG};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.North)
        self.tabs.setStyleSheet(f"""
            QTabWidget::pane {{ border:none; background:{COLOR_BG}; }}
            QTabBar::tab {{
                background:#e2e4ee; color:{COLOR_TEXT_MUTED};
                padding:10px 22px; border-top-left-radius:8px;
                border-top-right-radius:8px; margin-right:3px;
                font-weight:600; font-size:12px;
            }}
            QTabBar::tab:selected {{
                background:{COLOR_PRIMARY}; color:{COLOR_WHITE};
            }}
            QTabBar::tab:hover:!selected {{
                background:{COLOR_BG_DARK};
            }}
        """)

        for i in range(1, 7):
            tab = SaleTab(i)
            tab.sale_completed.connect(on_sale_done)
            self.tabs.addTab(tab, f"🛒 Ticket {i}")

        lay.addWidget(self.tabs)


# ==============================================================================
# 7. MÓDULO: INVENTARIO
# ==============================================================================

class ProductDialog(QDialog):
    """Diálogo para crear/editar producto."""
    def __init__(self, product=None, parent=None):
        super().__init__(parent)
        self.product = product
        self.setWindowTitle("Producto" if not product else f"Editar: {product.name}")
        self.setMinimumWidth(420)
        self.setStyleSheet(f"QDialog {{ background:{COLOR_BG}; }} QLabel {{ color:{COLOR_PRIMARY}; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(12)

        lbl_h = QLabel("Nuevo Producto" if not product else "Editar Producto")
        lbl_h.setStyleSheet(f"font-size:18px; font-weight:800; color:{COLOR_PRIMARY};")
        lay.addWidget(lbl_h)

        form = QFormLayout()
        form.setSpacing(10)

        def mk_inp(ph=""):
            i = QLineEdit()
            i.setPlaceholderText(ph)
            i.setMinimumHeight(36)
            i.setStyleSheet(f"""
                QLineEdit {{
                    background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                    border-radius:6px; padding:0 10px; font-size:13px; color:{COLOR_PRIMARY};
                }}
                QLineEdit:focus {{ border-color:{COLOR_ACCENT}; }}
            """)
            return i

        self.inp_barcode = mk_inp("Ej: 7501234567890")
        self.inp_name    = mk_inp("Nombre del producto")
        self.inp_desc    = mk_inp("Descripción breve (opcional)")
        self.inp_cost    = mk_inp("0.00")
        self.inp_price   = mk_inp("0.00")
        self.inp_stock   = mk_inp("0")
        self.inp_min     = mk_inp("5")

        self.cmb_cat = QComboBox()
        self.cmb_cat.setMinimumHeight(36)
        self.cmb_cat.setStyleSheet(f"""
            QComboBox {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:6px; padding:0 10px; font-size:13px; color:{COLOR_PRIMARY};
            }}
        """)
        session = db.get_session()
        cats = session.query(Category).all()
        self.cmb_cat.addItem("Sin categoría", None)
        for c in cats:
            self.cmb_cat.addItem(c.name, c.id)
        session.close()

        form.addRow("Código de barras *:", self.inp_barcode)
        form.addRow("Nombre *:", self.inp_name)
        form.addRow("Descripción:", self.inp_desc)
        form.addRow("Categoría:", self.cmb_cat)
        form.addRow("Precio Costo ($):", self.inp_cost)
        form.addRow("Precio Venta ($) *:", self.inp_price)
        form.addRow("Stock actual:", self.inp_stock)
        form.addRow("Stock mínimo:", self.inp_min)
        lay.addLayout(form)

        if product:
            self.inp_barcode.setText(product.barcode)
            self.inp_name.setText(product.name)
            self.inp_desc.setText(product.description)
            self.inp_cost.setText(str(product.cost_price))
            self.inp_price.setText(str(product.sale_price))
            self.inp_stock.setText(str(product.stock))
            self.inp_min.setText(str(product.stock_min))
            if product.category_id:
                idx = self.cmb_cat.findData(product.category_id)
                if idx >= 0:
                    self.cmb_cat.setCurrentIndex(idx)

        btn_ok = PrimaryButton("Guardar", "💾")
        btn_ok.setMinimumHeight(44)
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.setMinimumHeight(44)
        btn_ok.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(btn_cancel)
        row.addWidget(btn_ok)
        lay.addLayout(row)

    def get_data(self):
        try:
            return {
                'barcode':     self.inp_barcode.text().strip(),
                'name':        self.inp_name.text().strip(),
                'description': self.inp_desc.text().strip(),
                'cost_price':  float(self.inp_cost.text() or 0),
                'sale_price':  float(self.inp_price.text() or 0),
                'stock':       int(self.inp_stock.text() or 0),
                'stock_min':   int(self.inp_min.text() or 5),
                'category_id': self.cmb_cat.currentData(),
            }
        except ValueError:
            return None


class InventoryView(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(f"background:{COLOR_BG};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(16)

        # Header
        h = QHBoxLayout()
        lbl = QLabel("Inventario")
        lbl.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:26px; font-weight:800;")
        h.addWidget(lbl)
        h.addStretch()

        self.txt_search = SearchLineEdit("Buscar por nombre o código...")
        self.txt_search.setFixedWidth(280)
        self.txt_search.textChanged.connect(self._load)

        self.cmb_cat_filter = QComboBox()
        self.cmb_cat_filter.setMinimumHeight(40)
        self.cmb_cat_filter.setStyleSheet(f"""
            QComboBox {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:8px; padding:0 12px; font-size:12px; color:{COLOR_PRIMARY};
                min-width:140px;
            }}
        """)
        self.cmb_cat_filter.addItem("Todas las categorías", -1)
        session = db.get_session()
        for c in session.query(Category).all():
            self.cmb_cat_filter.addItem(c.name, c.id)
        session.close()
        self.cmb_cat_filter.currentIndexChanged.connect(self._load)

        btn_new = PrimaryButton("Nuevo Producto", "＋")
        btn_new.clicked.connect(self._new_product)

        btn_export = SecondaryButton("Exportar CSV", "📤")
        btn_export.clicked.connect(self._export_csv)

        h.addWidget(self.txt_search)
        h.addWidget(self.cmb_cat_filter)
        h.addWidget(btn_export)
        h.addWidget(btn_new)
        lay.addLayout(h)

        # Stats row
        self.stats_lay = QHBoxLayout()
        self.stats_lay.setSpacing(10)
        lay.addLayout(self.stats_lay)

        # Tabla
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([
            "CÓDIGO", "NOMBRE", "CATEGORÍA", "COSTO", "VENTA", "MARGEN %", "STOCK", "ACCIONES"
        ])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE}; border-radius:12px;
                border:1px solid {COLOR_BORDER}; font-size:13px;
            }}
            QHeaderView::section {{
                background:{COLOR_BG}; border:none;
                font-size:10px; font-weight:700; padding:10px; color:{COLOR_TEXT_MUTED};
            }}
            QTableWidget::item {{
                padding:10px; border-bottom:1px solid {COLOR_BG};
            }}
            QTableWidget::item:selected {{ background:{COLOR_ACCENT}22; }}
        """)
        shadow(self.table, 10, "#0000000a")
        lay.addWidget(self.table)

        self._load()

    def _load(self):
        q_text = self.txt_search.text().strip()
        cat_id = self.cmb_cat_filter.currentData()
        session = db.get_session()
        q = session.query(Product).filter(Product.active == True)
        if q_text:
            q = q.filter(Product.name.ilike(f"%{q_text}%") | Product.barcode.ilike(f"%{q_text}%"))
        if cat_id and cat_id != -1:
            q = q.filter(Product.category_id == cat_id)
        products = q.order_by(Product.name).all()

        # Stats
        for i in reversed(range(self.stats_lay.count())):
            w = self.stats_lay.itemAt(i).widget()
            if w:
                w.setParent(None)

        total_prods = len(products)
        low_count   = sum(1 for p in products if p.stock <= p.stock_min)
        total_val   = sum(p.cost_price * p.stock for p in products)

        for text, val in [("Total productos", str(total_prods)),
                          ("Stock bajo", str(low_count)),
                          ("Valor inventario", fmt_money(total_val))]:
            f = QFrame()
            f.setStyleSheet(f"background:{COLOR_WHITE}; border-radius:8px; border:1px solid {COLOR_BORDER};")
            fl = QHBoxLayout(f)
            fl.setContentsMargins(12, 8, 12, 8)
            lbl_t = QLabel(text)
            lbl_t.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:11px;")
            lbl_v = QLabel(val)
            lbl_v.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:15px; font-weight:700;")
            fl.addWidget(lbl_t)
            fl.addStretch()
            fl.addWidget(lbl_v)
            self.stats_lay.addWidget(f)
        self.stats_lay.addStretch()

        self.table.setRowCount(len(products))
        self._products = products
        for r, p in enumerate(products):
            margin = ((p.sale_price - p.cost_price) / p.sale_price * 100) if p.sale_price > 0 else 0
            cat_name = p.category.name if p.category else "—"

            self.table.setItem(r, 0, QTableWidgetItem(p.barcode))
            self.table.setItem(r, 1, QTableWidgetItem(p.name))
            self.table.setItem(r, 2, QTableWidgetItem(cat_name))
            self.table.setItem(r, 3, QTableWidgetItem(fmt_money(p.cost_price)))
            self.table.setItem(r, 4, QTableWidgetItem(fmt_money(p.sale_price)))

            m_item = QTableWidgetItem(f"{margin:.0f}%")
            m_item.setForeground(QColor(COLOR_SUCCESS if margin >= 30 else
                                        (COLOR_WARNING if margin >= 15 else COLOR_DANGER)))
            self.table.setItem(r, 5, m_item)

            s_item = QTableWidgetItem(str(p.stock))
            if p.stock <= 0:
                s_item.setForeground(QColor(COLOR_DANGER))
                s_item.setFont(QFont("Segoe UI", 10, QFont.Bold))
            elif p.stock <= p.stock_min:
                s_item.setForeground(QColor(COLOR_WARNING))
            self.table.setItem(r, 6, s_item)

            # Botones de acción inline
            btn_edit = QPushButton("✏️")
            btn_edit.setFixedSize(30, 30)
            btn_edit.setToolTip("Editar")
            btn_edit.setStyleSheet(f"""
                QPushButton {{
                    background:#eff6ff; border:none; border-radius:6px; font-size:14px;
                }}
                QPushButton:hover {{ background:#dbeafe; }}
            """)
            btn_edit.clicked.connect(lambda _, x=r: self._edit_product(x))

            btn_del = QPushButton("🗑")
            btn_del.setFixedSize(30, 30)
            btn_del.setToolTip("Desactivar")
            btn_del.setStyleSheet(f"""
                QPushButton {{
                    background:#fef2f2; border:none; border-radius:6px; font-size:14px;
                }}
                QPushButton:hover {{ background:#fee2e2; }}
            """)
            btn_del.clicked.connect(lambda _, x=r: self._deactivate(x))

            w = QWidget()
            wl = QHBoxLayout(w)
            wl.setContentsMargins(4, 0, 4, 0)
            wl.setSpacing(4)
            wl.addWidget(btn_edit)
            wl.addWidget(btn_del)
            self.table.setCellWidget(r, 7, w)

        session.close()

    def _new_product(self):
        dlg = ProductDialog(parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        data = dlg.get_data()
        if not data or not data['barcode'] or not data['name']:
            QMessageBox.warning(self, "Error", "Código y nombre son obligatorios.")
            return
        session = db.get_session()
        try:
            prod = Product(**data)
            session.add(prod)
            session.commit()
            logger.info(f"Producto creado: {data['name']}")
            self._load()
        except Exception as e:
            session.rollback()
            QMessageBox.critical(self, "Error", f"No se pudo guardar.\n{e}")
        finally:
            session.close()

    def _edit_product(self, row):
        prod_id = self._products[row].id
        session = db.get_session()
        prod = session.get(Product, prod_id)
        session.close()
        dlg = ProductDialog(product=prod, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        data = dlg.get_data()
        if not data:
            return
        session = db.get_session()
        try:
            p = session.get(Product, prod_id)
            for k, v in data.items():
                setattr(p, k, v)
            session.commit()
            logger.info(f"Producto editado: {data['name']}")
            self._load()
        except Exception as e:
            session.rollback()
            QMessageBox.critical(self, "Error", str(e))
        finally:
            session.close()

    def _deactivate(self, row):
        prod = self._products[row]
        if QMessageBox.question(self, "Desactivar",
                                f"¿Desactivar '{prod.name}'?",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = db.get_session()
        try:
            p = session.get(Product, prod.id)
            p.active = False
            session.commit()
            self._load()
        except Exception as e:
            session.rollback()
        finally:
            session.close()

    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exportar CSV",
                                               "inventario.csv", "CSV (*.csv)")
        if not path:
            return
        session = db.get_session()
        products = session.query(Product).filter(Product.active == True).all()
        session.close()
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["Código", "Nombre", "Descripción", "Costo", "Venta", "Stock", "Stock mínimo"])
                for p in products:
                    w.writerow([p.barcode, p.name, p.description,
                                 p.cost_price, p.sale_price, p.stock, p.stock_min])
            QMessageBox.information(self, "Exportado", f"Inventario guardado en:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))


# ==============================================================================
# 8. MÓDULO: FIADOS / PRÉSTAMOS
# ==============================================================================

class AbonoDialog(QDialog):
    """Registrar un abono parcial a un fiado."""
    def __init__(self, loan, parent=None):
        super().__init__(parent)
        self.loan = loan
        self.setWindowTitle(f"Abono — {loan.customer_name}")
        self.setFixedSize(360, 240)
        self.setStyleSheet(f"QDialog{{background:{COLOR_BG};}} QLabel{{color:{COLOR_PRIMARY};}}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)

        pending = loan.amount - loan.amount_paid
        lbl = QLabel(f"Saldo pendiente: {fmt_money(pending)}")
        lbl.setStyleSheet(f"font-size:18px; font-weight:700; color:{COLOR_DANGER};")
        lay.addWidget(lbl)

        lbl2 = QLabel("Monto del abono ($):")
        lbl2.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        lay.addWidget(lbl2)

        self.inp = QLineEdit()
        self.inp.setMinimumHeight(42)
        self.inp.setPlaceholderText(f"Máximo {fmt_money(pending)}")
        self.inp.setStyleSheet(f"""
            QLineEdit {{
                background:{COLOR_WHITE}; border:2px solid {COLOR_BORDER};
                border-radius:8px; padding:0 12px; font-size:16px; font-weight:700;
                color:{COLOR_PRIMARY};
            }}
            QLineEdit:focus{{ border-color:{COLOR_ACCENT}; }}
        """)
        lay.addWidget(self.inp)

        row = QHBoxLayout()
        btn_ok = PrimaryButton("Registrar abono", color=COLOR_SUCCESS)
        btn_ok.setMinimumHeight(42)
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.setMinimumHeight(42)
        btn_ok.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(btn_cancel)
        row.addWidget(btn_ok)
        lay.addLayout(row)

    def get_abono(self):
        try:
            return float(self.inp.text())
        except:
            return 0.0


class LoansView(QWidget):
    def __init__(self, on_change):
        super().__init__()
        self.on_change = on_change
        self.setStyleSheet(f"background:{COLOR_BG};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(16)

        # Header
        h = QHBoxLayout()
        lbl = QLabel("Libreta de Fiados")
        lbl.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:26px; font-weight:800;")
        h.addWidget(lbl)
        h.addStretch()
        lay.addLayout(h)

        # Formulario rápido
        form_card = SectionCard("Anotar nuevo fiado")
        fl = QGridLayout()
        fl.setSpacing(10)

        def inp(ph):
            i = QLineEdit()
            i.setPlaceholderText(ph)
            i.setMinimumHeight(38)
            i.setStyleSheet(f"""
                QLineEdit {{
                    background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                    border-radius:7px; padding:0 10px; font-size:13px; color:{COLOR_PRIMARY};
                }}
                QLineEdit:focus{{ border-color:{COLOR_ACCENT}; }}
            """)
            return i

        self.inp_name   = inp("Nombre del cliente")
        self.inp_phone  = inp("Teléfono (opcional)")
        self.inp_amount = inp("Monto ($)")
        self.inp_notes  = inp("Qué se llevó / notas")

        fl.addWidget(QLabel("Cliente:"), 0, 0)
        fl.addWidget(self.inp_name, 0, 1)
        fl.addWidget(QLabel("Teléfono:"), 0, 2)
        fl.addWidget(self.inp_phone, 0, 3)
        fl.addWidget(QLabel("Monto:"), 1, 0)
        fl.addWidget(self.inp_amount, 1, 1)
        fl.addWidget(QLabel("Notas:"), 1, 2)
        fl.addWidget(self.inp_notes, 1, 3)

        for lbl in form_card.findChildren(QLabel):
            lbl.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px; background:transparent;")

        btn_add = PrimaryButton("Anotar Fiado", "📝")
        btn_add.setFixedHeight(42)
        btn_add.clicked.connect(self._add_loan)
        fl.addWidget(btn_add, 2, 3)

        form_card.content_layout().addLayout(fl)
        lay.addWidget(form_card)

        # Tabs pendientes / historial
        self.tab_widget = QTabWidget()
        self.tab_widget.setStyleSheet(f"""
            QTabWidget::pane {{ border:none; }}
            QTabBar::tab {{
                background:{COLOR_BG}; color:{COLOR_TEXT_MUTED};
                padding:8px 20px; border-radius:6px 6px 0 0; font-weight:600;
            }}
            QTabBar::tab:selected {{
                background:{COLOR_PRIMARY}; color:{COLOR_WHITE};
            }}
        """)

        # Pendientes
        pend_widget = QWidget()
        pend_widget.setStyleSheet("background:transparent;")
        pend_lay = QVBoxLayout(pend_widget)
        pend_lay.setContentsMargins(0, 8, 0, 0)

        self.tbl_pending = QTableWidget(0, 7)
        self.tbl_pending.setHorizontalHeaderLabels([
            "ID", "CLIENTE", "TELÉFONO", "TOTAL", "ABONADO", "PENDIENTE", "DÍAS"
        ])
        self.tbl_pending.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_pending.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_pending.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_pending.setAlternatingRowColors(True)
        self.tbl_pending.verticalHeader().setVisible(False)
        self.tbl_pending.setShowGrid(False)
        self.tbl_pending.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE}; border-radius:12px;
                border:1px solid {COLOR_BORDER}; font-size:13px;
            }}
            QHeaderView::section {{
                background:{COLOR_BG}; border:none;
                font-size:10px; font-weight:700; padding:10px; color:{COLOR_TEXT_MUTED};
            }}
            QTableWidget::item {{
                padding:10px; border-bottom:1px solid {COLOR_BG};
            }}
        """)
        pend_lay.addWidget(self.tbl_pending)

        action_row = QHBoxLayout()
        btn_abono = PrimaryButton("💵 Registrar Abono", color=COLOR_WARNING)
        btn_abono.clicked.connect(self._register_abono)
        btn_paid  = PrimaryButton("✅ Marcar Pagado", color=COLOR_SUCCESS)
        btn_paid.clicked.connect(self._mark_paid)
        action_row.addStretch()
        action_row.addWidget(btn_abono)
        action_row.addWidget(btn_paid)
        pend_lay.addLayout(action_row)

        self.tab_widget.addTab(pend_widget, "⏳ Pendientes")

        # Historial
        hist_widget = QWidget()
        hist_widget.setStyleSheet("background:transparent;")
        hist_lay = QVBoxLayout(hist_widget)
        hist_lay.setContentsMargins(0, 8, 0, 0)

        self.tbl_history = QTableWidget(0, 5)
        self.tbl_history.setHorizontalHeaderLabels([
            "ID", "CLIENTE", "TOTAL", "FECHA", "NOTAS"
        ])
        self.tbl_history.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_history.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_history.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_history.setAlternatingRowColors(True)
        self.tbl_history.verticalHeader().setVisible(False)
        self.tbl_history.setShowGrid(False)
        self.tbl_history.setStyleSheet(self.tbl_pending.styleSheet())
        hist_lay.addWidget(self.tbl_history)
        self.tab_widget.addTab(hist_widget, "✅ Historial Pagados")

        lay.addWidget(self.tab_widget)
        self._load()

    def _load(self):
        session = db.get_session()
        today = datetime.datetime.now().date()

        pending = session.query(Loan).filter(Loan.is_paid == False).order_by(Loan.date_issued.asc()).all()
        self.tbl_pending.setRowCount(len(pending))
        self._pending = pending
        for r, l in enumerate(pending):
            days    = (today - l.date_issued.date()).days
            pend_v  = l.amount - l.amount_paid

            self.tbl_pending.setItem(r, 0, QTableWidgetItem(str(l.id)))
            self.tbl_pending.setItem(r, 1, QTableWidgetItem(l.customer_name))
            self.tbl_pending.setItem(r, 2, QTableWidgetItem(l.phone or "—"))
            self.tbl_pending.setItem(r, 3, QTableWidgetItem(fmt_money(l.amount)))
            self.tbl_pending.setItem(r, 4, QTableWidgetItem(fmt_money(l.amount_paid)))

            pv = QTableWidgetItem(fmt_money(pend_v))
            pv.setFont(QFont("Segoe UI", 10, QFont.Bold))
            pv.setForeground(QColor(COLOR_DANGER))
            self.tbl_pending.setItem(r, 5, pv)

            dv = QTableWidgetItem(f"{days}d")
            if days > 14:
                dv.setForeground(QColor(COLOR_DANGER))
            elif days > 7:
                dv.setForeground(QColor(COLOR_WARNING))
            self.tbl_pending.setItem(r, 6, dv)

        history = session.query(Loan).filter(Loan.is_paid == True).order_by(Loan.date_paid.desc()).limit(50).all()
        self.tbl_history.setRowCount(len(history))
        for r, l in enumerate(history):
            self.tbl_history.setItem(r, 0, QTableWidgetItem(str(l.id)))
            self.tbl_history.setItem(r, 1, QTableWidgetItem(l.customer_name))
            self.tbl_history.setItem(r, 2, QTableWidgetItem(fmt_money(l.amount)))
            self.tbl_history.setItem(r, 3, QTableWidgetItem(
                l.date_paid.strftime("%d/%m/%Y") if l.date_paid else "—"))
            self.tbl_history.setItem(r, 4, QTableWidgetItem(l.notes))

        session.close()

    def _add_loan(self):
        name = self.inp_name.text().strip()
        try:
            amount = float(self.inp_amount.text())
        except:
            QMessageBox.warning(self, "Error", "Monto inválido.")
            return
        if not name or amount <= 0:
            QMessageBox.warning(self, "Error", "Nombre y monto son requeridos.")
            return
        session = db.get_session()
        try:
            l = Loan(customer_name=name, phone=self.inp_phone.text().strip(),
                     amount=amount, notes=self.inp_notes.text().strip())
            session.add(l)
            session.commit()
            logger.info(f"Fiado: {name} — ${amount}")
            self.inp_name.clear(); self.inp_phone.clear()
            self.inp_amount.clear(); self.inp_notes.clear()
            self._load()
            self.on_change()
        except Exception as e:
            session.rollback()
        finally:
            session.close()

    def _register_abono(self):
        row = self.tbl_pending.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Selecciona", "Selecciona un fiado primero.")
            return
        loan = self._pending[row]
        dlg = AbonoDialog(loan, self)
        if dlg.exec() != QDialog.Accepted:
            return
        abono = dlg.get_abono()
        if abono <= 0:
            return
        pending = loan.amount - loan.amount_paid
        if abono > pending:
            QMessageBox.warning(self, "Error", f"El abono ({fmt_money(abono)}) excede el saldo ({fmt_money(pending)}).")
            return
        session = db.get_session()
        try:
            l = session.get(Loan, loan.id)
            l.amount_paid += abono
            if abs(l.amount - l.amount_paid) < 0.01:
                l.is_paid = True
                l.date_paid = datetime.datetime.now()
            session.commit()
            self._load()
            self.on_change()
        except Exception as e:
            session.rollback()
        finally:
            session.close()

    def _mark_paid(self):
        row = self.tbl_pending.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Selecciona", "Selecciona un fiado primero.")
            return
        loan = self._pending[row]
        if QMessageBox.question(self, "Confirmar",
                                f"¿Marcar el fiado de {loan.customer_name} como pagado?",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = db.get_session()
        try:
            l = session.get(Loan, loan.id)
            l.is_paid = True
            l.amount_paid = l.amount
            l.date_paid = datetime.datetime.now()
            session.commit()
            logger.info(f"Fiado #{loan.id} liquidado.")
            self._load()
            self.on_change()
        except Exception as e:
            session.rollback()
        finally:
            session.close()


# ==============================================================================
# 9. MÓDULO: REPORTES Y ANÁLISIS
# ==============================================================================

class ReportsView(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(f"background:{COLOR_BG};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(16)

        # Header
        h = QHBoxLayout()
        lbl = QLabel("Reportes")
        lbl.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:26px; font-weight:800;")
        h.addWidget(lbl)
        h.addStretch()
        btn_export = SecondaryButton("📤 Exportar CSV")
        btn_export.clicked.connect(self._export)
        h.addWidget(btn_export)
        lay.addLayout(h)

        # Filtros
        filter_card = QFrame()
        filter_card.setStyleSheet(f"""
            QFrame {{
                background:{COLOR_WHITE}; border-radius:10px;
                border:1px solid {COLOR_BORDER};
            }}
            QLabel {{ background:transparent; border:none; color:{COLOR_TEXT_MUTED}; font-size:12px; }}
        """)
        fl = QHBoxLayout(filter_card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(12)

        fl.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit(QDate.currentDate().addDays(-30))
        self.date_from.setCalendarPopup(True)
        self.date_from.setMinimumHeight(36)
        self.date_from.setStyleSheet(f"""
            QDateEdit {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:6px; padding:0 8px; font-size:13px; color:{COLOR_PRIMARY};
            }}
        """)
        fl.addWidget(self.date_from)

        fl.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit(QDate.currentDate())
        self.date_to.setCalendarPopup(True)
        self.date_to.setMinimumHeight(36)
        self.date_to.setStyleSheet(self.date_from.styleSheet())
        fl.addWidget(self.date_to)

        fl.addWidget(QLabel("Agrupar:"))
        self.cmb_group = QComboBox()
        self.cmb_group.addItems(["Por Día", "Por Semana", "Por Mes"])
        self.cmb_group.setMinimumHeight(36)
        self.cmb_group.setStyleSheet(f"""
            QComboBox {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:6px; padding:0 8px; font-size:13px; color:{COLOR_PRIMARY};
                min-width:120px;
            }}
        """)
        fl.addWidget(self.cmb_group)

        btn_apply = PrimaryButton("Consultar", "🔍")
        btn_apply.setFixedHeight(38)
        btn_apply.clicked.connect(self._load)
        fl.addWidget(btn_apply)
        fl.addStretch()

        lay.addWidget(filter_card)

        # KPIs período
        self.kpi_row = QHBoxLayout()
        self.kpi_row.setSpacing(10)
        lay.addLayout(self.kpi_row)

        # Gráfica
        chart_card = SectionCard("Ingresos por Período")
        self.canvas = MplCanvas(10, 3.5)
        chart_card.content_layout().addWidget(self.canvas)
        lay.addWidget(chart_card)

        # Tabla detalle
        detail_card = SectionCard("Detalle de Ventas")
        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(["FECHA", "TICKETS", "INGRESOS", "COSTO", "UTILIDAD"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setShowGrid(False)
        self.tbl.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE}; border:none; font-size:13px;
            }}
            QHeaderView::section {{
                background:{COLOR_BG}; border:none;
                font-size:10px; font-weight:700; padding:8px; color:{COLOR_TEXT_MUTED};
            }}
            QTableWidget::item {{ padding:9px; border-bottom:1px solid {COLOR_BG}; }}
        """)
        detail_card.content_layout().addWidget(self.tbl)
        lay.addWidget(detail_card)

        self._load()

    def _load(self):
        d_from = self.date_from.date().toPython()
        d_to   = self.date_to.date().toPython()
        dt_from = datetime.datetime.combine(d_from, datetime.time.min)
        dt_to   = datetime.datetime.combine(d_to,   datetime.time.max)
        group   = self.cmb_group.currentText()

        session = db.get_session()
        try:
            sales = (session.query(Sale)
                    .filter(Sale.date >= dt_from, Sale.date <= dt_to)
                    .order_by(Sale.date).all())

            if not sales:
                for i in reversed(range(self.kpi_row.count())):
                    w = self.kpi_row.itemAt(i).widget()
                    if w: w.setParent(None)
                return

            df = pd.DataFrame([{
                'date': s.date, 'total': s.total, 'id': s.id,
                'payment_method': s.payment_method
            } for s in sales])
            df['date'] = pd.to_datetime(df['date'])

            # Calcular costos con items
            items = (session.query(SaleItem, Product)
                    .join(Product, SaleItem.product_id == Product.id)
                    .join(Sale, SaleItem.sale_id == Sale.id)
                    .filter(Sale.date >= dt_from, Sale.date <= dt_to).all())

            cost_by_sale = defaultdict(float)
            for si, p in items:
                cost_by_sale[si.sale_id] += p.cost_price * si.quantity

            df['cost'] = df['id'].map(cost_by_sale).fillna(0)
            df['profit'] = df['total'] - df['cost']

            if group == "Por Día":
                df['period'] = df['date'].dt.strftime('%d/%m')
            elif group == "Por Semana":
                df['period'] = df['date'].dt.strftime('Sem %U')
            else:
                df['period'] = df['date'].dt.strftime('%b %Y')

            grouped = df.groupby('period').agg(
                tickets=('id', 'count'),
                ingresos=('total', 'sum'),
                costo=('cost', 'sum'),
                utilidad=('profit', 'sum')
            ).reset_index()

            # KPIs
            for i in reversed(range(self.kpi_row.count())):
                w = self.kpi_row.itemAt(i).widget()
                if w: w.setParent(None)

            total_ing  = df['total'].sum()
            total_util = df['profit'].sum()
            margin     = (total_util / total_ing * 100) if total_ing > 0 else 0
            n_tickets  = len(df)
            avg_ticket = total_ing / n_tickets if n_tickets > 0 else 0

            for title, val, color in [
                ("Ingresos Totales", fmt_money(total_ing), COLOR_ACCENT),
                ("Utilidad Bruta",   fmt_money(total_util), COLOR_SUCCESS),
                ("Margen Promedio",  f"{margin:.1f}%", COLOR_PRIMARY),
                ("Tickets",          str(n_tickets), COLOR_WARNING),
                ("Ticket Promedio",  fmt_money(avg_ticket), "#9b59b6"),
            ]:
                card = QFrame()
                card.setStyleSheet(f"""
                    QFrame {{
                        background:{COLOR_WHITE}; border-radius:8px;
                        border-top:3px solid {color};
                    }}
                    QLabel {{ background:transparent; border:none; }}
                """)
                shadow(card, 8, "#0000000f")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(14, 10, 14, 10)
                lt = QLabel(title)
                lt.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:10px; font-weight:700;")
                lv = QLabel(val)
                lv.setStyleSheet(f"color:{color}; font-size:18px; font-weight:800;")
                cl.addWidget(lt)
                cl.addWidget(lv)
                self.kpi_row.addWidget(card)

            # Gráfica
            fig = self.canvas.fig
            fig.clear()
            ax = fig.add_subplot(111)
            x = range(len(grouped))
            w = 0.35
            ax.bar([i - w/2 for i in x], grouped['ingresos'], w,
                   label='Ingresos', color=COLOR_ACCENT, alpha=0.9)
            ax.bar([i + w/2 for i in x], grouped['utilidad'], w,
                   label='Utilidad', color=COLOR_SUCCESS, alpha=0.9)
            ax.set_xticks(list(x))
            ax.set_xticklabels(grouped['period'], rotation=45, fontsize=8)
            ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
            ax.set_facecolor("none")
            ax.spines[:].set_visible(False)
            ax.tick_params(colors="#8892a4", labelsize=8)
            ax.grid(axis='y', color="#e8e9ef", linewidth=0.8)
            ax.legend(fontsize=9, frameon=False)
            fig.tight_layout()
            self.canvas.draw()

            # Tabla
            self.tbl.setRowCount(len(grouped))
            for r, row_d in grouped.iterrows():
                self.tbl.setItem(r, 0, QTableWidgetItem(str(row_d['period'])))
                self.tbl.setItem(r, 1, QTableWidgetItem(str(int(row_d['tickets']))))
                self.tbl.setItem(r, 2, QTableWidgetItem(fmt_money(row_d['ingresos'])))
                self.tbl.setItem(r, 3, QTableWidgetItem(fmt_money(row_d['costo'])))
                u_item = QTableWidgetItem(fmt_money(row_d['utilidad']))
                u_item.setForeground(QColor(COLOR_SUCCESS))
                u_item.setFont(QFont("Segoe UI", 10, QFont.Bold))
                self.tbl.setItem(r, 4, u_item)

        except Exception as e:
            logger.error(f"Reportes error: {e}")
        finally:
            session.close()

    def _export(self):
        d_from = self.date_from.date().toPython()
        d_to   = self.date_to.date().toPython()
        path, _ = QFileDialog.getSaveFileName(self, "Exportar Reporte",
                                               f"reporte_{d_from}_{d_to}.csv", "CSV (*.csv)")
        if not path:
            return
        session = db.get_session()
        try:
            dt_from = datetime.datetime.combine(d_from, datetime.time.min)
            dt_to   = datetime.datetime.combine(d_to,   datetime.time.max)
            sales = session.query(Sale).filter(Sale.date >= dt_from, Sale.date <= dt_to).all()
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["ID", "Fecha", "Total", "Pago", "Método", "Notas"])
                for s in sales:
                    w.writerow([s.id, s.date.strftime("%Y-%m-%d %H:%M"), s.total,
                                 s.payment, s.payment_method, s.notes])
            QMessageBox.information(self, "Exportado", f"Reporte en:\n{path}")
        finally:
            session.close()


# ==============================================================================
# 10. MÓDULO: GASTOS
# ==============================================================================

class ExpensesView(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(f"background:{COLOR_BG};")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(16)

        lbl = QLabel("Control de Gastos")
        lbl.setStyleSheet(f"color:{COLOR_PRIMARY}; font-size:26px; font-weight:800;")
        lay.addWidget(lbl)

        # Form
        form_card = SectionCard("Registrar Gasto")
        fl = QHBoxLayout()
        fl.setSpacing(10)

        def inp(ph, width=None):
            i = QLineEdit()
            i.setPlaceholderText(ph)
            i.setMinimumHeight(38)
            i.setStyleSheet(f"""
                QLineEdit {{
                    background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                    border-radius:7px; padding:0 10px; font-size:13px; color:{COLOR_PRIMARY};
                }}
                QLineEdit:focus{{ border-color:{COLOR_ACCENT}; }}
            """)
            if width:
                i.setFixedWidth(width)
            return i

        self.inp_desc   = inp("Descripción del gasto")
        self.inp_amount = inp("Monto ($)", 120)
        self.cmb_cat    = QComboBox()
        self.cmb_cat.addItems(["Renta", "Compras", "Servicios", "Empleados", "Transporte", "Mantenimiento", "Otro"])
        self.cmb_cat.setMinimumHeight(38)
        self.cmb_cat.setStyleSheet(f"""
            QComboBox {{
                background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
                border-radius:7px; padding:0 10px; font-size:13px; color:{COLOR_PRIMARY};
                min-width:150px;
            }}
        """)

        btn_add = PrimaryButton("Registrar", "＋", COLOR_DANGER)
        btn_add.setFixedHeight(40)
        btn_add.clicked.connect(self._add)

        fl.addWidget(self.inp_desc, 1)
        fl.addWidget(self.inp_amount)
        fl.addWidget(self.cmb_cat)
        fl.addWidget(btn_add)
        form_card.content_layout().addLayout(fl)
        lay.addWidget(form_card)

        # Total mes
        self.lbl_total_mes = QLabel("Total este mes: $0.00")
        self.lbl_total_mes.setStyleSheet(f"color:{COLOR_DANGER}; font-size:16px; font-weight:700;")
        lay.addWidget(self.lbl_total_mes)

        # Tabla
        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(["ID", "FECHA", "DESCRIPCIÓN", "CATEGORÍA", "MONTO"])
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setShowGrid(False)
        self.tbl.setStyleSheet(f"""
            QTableWidget {{
                background:{COLOR_WHITE}; border-radius:12px;
                border:1px solid {COLOR_BORDER}; font-size:13px;
            }}
            QHeaderView::section {{
                background:{COLOR_BG}; border:none;
                font-size:10px; font-weight:700; padding:10px; color:{COLOR_TEXT_MUTED};
            }}
            QTableWidget::item {{ padding:10px; border-bottom:1px solid {COLOR_BG}; }}
        """)
        shadow(self.tbl, 10, "#0000000a")
        lay.addWidget(self.tbl)
        self._load()

    def _load(self):
        session = db.get_session()
        now = datetime.datetime.now()
        expenses = session.query(Expense).order_by(Expense.date.desc()).limit(100).all()
        self.tbl.setRowCount(len(expenses))
        mes_total = sum(e.amount for e in expenses
                        if e.date.month == now.month and e.date.year == now.year)
        self.lbl_total_mes.setText(f"Total este mes ({now.strftime('%B %Y')}): {fmt_money(mes_total)}")
        for r, e in enumerate(expenses):
            self.tbl.setItem(r, 0, QTableWidgetItem(str(e.id)))
            self.tbl.setItem(r, 1, QTableWidgetItem(e.date.strftime("%d/%m/%Y")))
            self.tbl.setItem(r, 2, QTableWidgetItem(e.description))
            self.tbl.setItem(r, 3, QTableWidgetItem(e.category))
            m = QTableWidgetItem(fmt_money(e.amount))
            m.setForeground(QColor(COLOR_DANGER))
            m.setFont(QFont("Segoe UI", 10, QFont.Bold))
            self.tbl.setItem(r, 4, m)
        session.close()

    def _add(self):
        desc = self.inp_desc.text().strip()
        try:
            amount = float(self.inp_amount.text())
        except:
            QMessageBox.warning(self, "Error", "Monto inválido.")
            return
        if not desc or amount <= 0:
            QMessageBox.warning(self, "Error", "Descripción y monto son requeridos.")
            return
        session = db.get_session()
        try:
            e = Expense(description=desc, amount=amount, category=self.cmb_cat.currentText())
            session.add(e)
            session.commit()
            self.inp_desc.clear(); self.inp_amount.clear()
            self._load()
        except Exception as ex:
            session.rollback()
        finally:
            session.close()


# ==============================================================================
# 11. VENTANA PRINCIPAL
# ==============================================================================

class Sidebar(QFrame):
    nav_changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.setFixedWidth(230)
        self.setStyleSheet(f"background:{COLOR_SIDEBAR}; border:none;")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Logo
        logo_frame = QFrame()
        logo_frame.setStyleSheet(f"background:{COLOR_PRIMARY};")
        logo_lay = QVBoxLayout(logo_frame)
        logo_lay.setContentsMargins(20, 20, 20, 20)

        lbl_name = QLabel("SANTOS")
        lbl_name.setStyleSheet(f"color:{COLOR_ACCENT}; font-size:22px; font-weight:900; letter-spacing:3px;")
        lbl_sub  = QLabel("Punto de Venta")
        lbl_sub.setStyleSheet(f"color:#4b4f7a; font-size:10px; font-weight:600; letter-spacing:2px;")
        logo_lay.addWidget(lbl_name)
        logo_lay.addWidget(lbl_sub)
        lay.addWidget(logo_frame)

        lay.addSpacing(16)

        # Nav items
        self.buttons = []
        items = [
            ("📊", "Dashboard",        0),
            ("🛒", "Punto de Venta",   1),
            ("📦", "Inventario",       2),
            ("📒", "Fiados",           3),
            ("📈", "Reportes",         4),
            ("💸", "Gastos",           5),
        ]
        for icon, label, idx in items:
            btn = NavButton(icon, label)
            btn.clicked.connect(lambda _, i=idx: self._on_click(i))
            self.buttons.append(btn)
            lay.addWidget(btn)

        lay.addStretch()

        # Footer
        lbl_v = QLabel(f"v{APP_VERSION}  •  Un solo pago")
        lbl_v.setAlignment(Qt.AlignCenter)
        lbl_v.setStyleSheet(f"color:#2d2f4a; font-size:10px; padding:12px;")
        lay.addWidget(lbl_v)

        self._set_active(1)

    def _on_click(self, idx):
        self._set_active(idx)
        self.nav_changed.emit(idx)

    def _set_active(self, idx):
        for i, btn in enumerate(self.buttons):
            btn.setChecked(i == idx)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — Tu negocio, fácil")
        self.setMinimumSize(1280, 760)
        self.setStyleSheet(f"QMainWindow {{ background:{COLOR_BG}; }}")

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.nav_changed.connect(self._navigate)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet(f"background:{COLOR_BG};")

        self.view_dash  = DashboardView()
        self.view_pos   = POSView(self.view_dash.refresh_data)
        self.view_inv   = InventoryView()
        self.view_loans = LoansView(self.view_dash.refresh_data)
        self.view_rpts  = ReportsView()
        self.view_exp   = ExpensesView()

        for v in [self.view_dash, self.view_pos, self.view_inv,
                  self.view_loans, self.view_rpts, self.view_exp]:
            self.stack.addWidget(v)

        root.addWidget(self.sidebar)
        root.addWidget(self.stack)

        self._navigate(1)  # Iniciar en POS

        # Shortcuts globales
        QShortcut(QKeySequence("Ctrl+1"), self, lambda: self._navigate(0))
        QShortcut(QKeySequence("Ctrl+2"), self, lambda: self._navigate(1))
        QShortcut(QKeySequence("Ctrl+3"), self, lambda: self._navigate(2))
        QShortcut(QKeySequence("Ctrl+4"), self, lambda: self._navigate(3))
        QShortcut(QKeySequence("Ctrl+5"), self, lambda: self._navigate(4))
        QShortcut(QKeySequence("Ctrl+6"), self, lambda: self._navigate(5))

    def _navigate(self, idx):
        self.stack.setCurrentIndex(idx)
        self.sidebar._set_active(idx)
        if idx == 2:
            self.view_inv._load()
        elif idx == 3:
            self.view_loans._load()
        elif idx == 4:
            self.view_rpts._load()
        elif idx == 5:
            self.view_exp._load()


# ==============================================================================
# 12. INICIO
# ==============================================================================

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # Paleta base limpia
    palette = QPalette()
    palette.setColor(QPalette.Window,          QColor(COLOR_BG))
    palette.setColor(QPalette.WindowText,      QColor(COLOR_PRIMARY))
    palette.setColor(QPalette.Base,            QColor(COLOR_WHITE))
    palette.setColor(QPalette.AlternateBase,   QColor(COLOR_BG))
    palette.setColor(QPalette.Text,            QColor(COLOR_PRIMARY))
    palette.setColor(QPalette.Button,          QColor(COLOR_WHITE))
    palette.setColor(QPalette.ButtonText,      QColor(COLOR_PRIMARY))
    palette.setColor(QPalette.Highlight,       QColor(COLOR_ACCENT))
    palette.setColor(QPalette.HighlightedText, QColor(COLOR_WHITE))
    app.setPalette(palette)

    app.setFont(QFont("Segoe UI", 10))

    window = MainWindow()
    window.showMaximized()
    logger.info(f"{APP_NAME} v{APP_VERSION} iniciado.")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()