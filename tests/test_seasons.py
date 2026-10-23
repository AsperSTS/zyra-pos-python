"""Paso 3.11: tablero de temporadas.

Los datos de estas pruebas están hechos a mano para que cada cifra se pueda calcular con una calculadora:
dos años, con diciembre vendiendo 10 veces lo de los demás meses.
"""

from __future__ import annotations

import datetime as dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Category, Product, Refund, Sale, SaleItem
from zyra.services import seasons_service

AHORA = dt.datetime(2026, 3, 15, 12, 0)  # marzo de 2026 en curso: no cuenta


def _venta(fecha: dt.datetime, total: float, producto_id: int | None = None):
    with session_scope(write=True) as db:
        venta = Sale(date=fecha, total=total, payment=total, folio=db.query(Sale).count() + 1)
        db.add(venta)
        db.flush()
        db.add(SaleItem(sale_id=venta.id, product_id=producto_id, code="X", name="X", quantity=1, unit_price=total,
                        list_price=total, subtotal=total))
        return venta.id


def _historia(meses_base=100.0, diciembre=1000.0, desde=(2024, 4), hasta=(2026, 2), producto_id=None):
    """Una venta el día 5 de cada mes entre `desde` y `hasta`: 100 pesos, y diciembre 1,000."""
    year, month = desde
    while (year, month) <= hasta:
        _venta(dt.datetime(year, month, 5, 10), diciembre if month == 12 else meses_base, producto_id)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def test_sin_ventas_no_hay_nada_que_comparar(db):
    p = seasons_service.profile(AHORA)
    assert p.complete_months == 0 and not any(m.has_data for m in p.months)
    assert "Todavía no hay" in p.notes[0]
    assert seasons_service.upcoming_peak(AHORA) is None


def test_el_mes_en_curso_y_un_primer_mes_a_medias_no_cuentan(db):
    _venta(dt.datetime(2025, 11, 20, 10), 500.0)  # arrancó el 20: primer mes a medias
    _venta(dt.datetime(2025, 12, 5, 10), 100.0)
    _venta(dt.datetime(2026, 3, 1, 10), 9999.0)  # mes en curso
    p = seasons_service.profile(AHORA)
    assert p.complete_months == 3  # dic, ene y feb (enero y febrero sin ventas valen 0)
    assert not p.month(11).has_data and not p.month(3).has_data


def test_cifras_a_mano_de_dos_anios(db):
    _historia()  # abr-2024 … feb-2026: 23 meses; dic aparece 2 veces (1,000); el resto 100
    p = seasons_service.profile(AHORA)
    assert p.complete_months == 23
    assert {m.month: m.occurrences for m in p.months} == {1: 2, 2: 2, 3: 1, 4: 2, 5: 2, 6: 2, 7: 2, 8: 2, 9: 2, 10: 2, 11: 2, 12: 2}
    assert p.month(12).average_revenue == 1000.0 and p.month(6).average_revenue == 100.0
    assert p.normal_month == pytest.approx((11 * 100 + 1000) / 12)  # 175.0
    assert p.month(12).index == pytest.approx(1000 / 175 * 100)
    assert p.month(6).index == pytest.approx(100 / 175 * 100)
    assert p.month(12).share_pct == pytest.approx(1000 / 2100 * 100)
    assert sum(m.share_pct for m in p.months) == pytest.approx(100.0)
    assert [m.month for m in p.peaks] == [12]


def test_los_meses_flojos_se_marcan(db):
    _historia()
    p = seasons_service.profile(AHORA)
    assert all(m.kind == "flojo" for m in p.months if m.month != 12)  # 100/175 = 57 % < 70 %
    assert len(p.lows) == 11


def test_un_mes_que_aparece_dos_veces_no_pesa_el_doble(db):
    _historia()
    p = seasons_service.profile(AHORA)
    assert p.month(3).occurrences == 1 and p.month(1).occurrences == 2
    assert p.month(3).average_revenue == p.month(1).average_revenue == 100.0  # el promedio, no la suma


def test_las_devoluciones_restan_en_el_mes_en_que_se_hicieron(db):
    _historia()
    with session_scope(write=True) as session:
        venta = session.query(Sale).filter(Sale.date == dt.datetime(2025, 6, 5, 10)).one()
        session.add(Refund(date=dt.datetime(2025, 6, 12), sale_id=venta.id, total=40.0, cost=0.0))
    p = seasons_service.profile(AHORA)
    assert p.month(6).average_revenue == (100.0 + 60.0) / 2  # jun-2024: 100; jun-2025: 100 - 40


def test_las_ventas_canceladas_no_cuentan(db):
    _historia()
    with session_scope(write=True) as session:
        venta = session.query(Sale).filter(Sale.date == dt.datetime(2025, 12, 5, 10)).one()
        venta.status = "cancelada"
    # dic-2025 sigue siendo un mes completo pero ya sin esa venta (0): (1,000 + 0) / 2
    assert seasons_service.profile(AHORA).month(12).average_revenue == 500.0


def test_con_poca_historia_no_se_marcan_temporadas(db):
    _historia(desde=(2025, 10), hasta=(2026, 2))  # 5 meses
    p = seasons_service.profile(AHORA)
    assert p.complete_months == 5
    assert all(m.kind == "normal" for m in p.months)
    assert any("Solo hay 5 meses" in n for n in p.notes) and any("no se marcan" in n for n in p.notes)


def test_un_mes_visto_una_sola_vez_se_avisa(db):
    _historia(desde=(2025, 3), hasta=(2026, 2))  # exactamente 12 meses, cada uno una vez
    p = seasons_service.profile(AHORA)
    assert p.complete_months == 12
    assert any("una sola vez" in n for n in p.notes)
    assert all(m.occurrences == 1 for m in p.months)


def test_las_categorias_de_la_temporada_fuerte(db):
    with session_scope(write=True) as session:
        juguetes, ropa = Category(name="JUGUETES"), Category(name="ROPA")
        session.add_all([juguetes, ropa])
        session.flush()
        a = Product(barcode="J1", name="CARRITO", sale_price=1, category_id=juguetes.id, search_name="CARRITO")
        b = Product(barcode="R1", name="PLAYERA", sale_price=1, category_id=ropa.id, search_name="PLAYERA")
        session.add_all([a, b])
        session.flush()
        ids = (a.id, b.id)
    _historia(producto_id=ids[1])  # todo es ropa…
    for anio in (2024, 2025):  # …menos 750 de los 1,000 de diciembre, que son juguetes
        _venta(dt.datetime(anio, 12, 11, 10), 750.0, ids[0])
    top = dict(seasons_service.profile(AHORA).month(12).top_categories)
    assert list(top) == ["ROPA", "JUGUETES"]  # de más a menos
    assert top["ROPA"] == pytest.approx(1000 / 1750 * 100) and top["JUGUETES"] == pytest.approx(750 / 1750 * 100)


def test_el_aviso_de_la_proxima_temporada(db):
    _historia()
    assert seasons_service.upcoming_peak(dt.datetime(2026, 10, 25)).month == 12  # faltan ~37 días
    assert seasons_service.upcoming_peak(dt.datetime(2026, 12, 3)).month == 12  # en curso
    assert seasons_service.upcoming_peak(dt.datetime(2026, 8, 1)) is None  # todavía falta mucho
    assert seasons_service.upcoming_peak(dt.datetime(2026, 12, 31, 23)).month == 12  # aún no termina


def test_el_dialogo_muestra_las_doce_filas_y_el_aviso(db, qapp):
    from zyra.ui.dialogs import SeasonsDialog

    _historia(hasta=(2026, 9))  # con ventas hasta septiembre; octubre está en curso
    d = SeasonsDialog(now=dt.datetime(2026, 10, 25))
    assert d.table.rowCount() == 12
    assert d.lbl_heads_up.text().startswith("Diciembre suele vender 571 %")
    assert d.table.item(11, 3).text() == "+471 %" and d.table.item(11, 4).text().startswith("temporada fuerte")
    d.close()


def test_el_dialogo_sin_datos_no_truena(db, qapp):
    from zyra.ui.dialogs import SeasonsDialog

    d = SeasonsDialog(now=AHORA)
    assert d.table.rowCount() == 12 and not d.lbl_heads_up.text()
    assert d.table.item(0, 4).text() == "sin datos"
    d.close()


def test_el_boton_esta_en_el_tablero(db, as_admin, qapp):
    from zyra.ui.views.dashboard import DashboardView

    assert DashboardView().btn_seasons.accessibleName().startswith("Temporadas")


@pytest.mark.parametrize("indice,tipo", [(130.0, "fuerte"), (129.99, "normal"), (240.0, "fuerte"), (100.0, "normal"),
                                          (70.0, "flojo"), (70.01, "normal"), (0.0, "flojo")])
def test_los_limites_de_fuerte_y_flojo(indice, tipo):
    assert seasons_service.classify(indice) == tipo


def test_una_temporada_que_ya_paso_este_anio_no_se_avisa(db):
    """Enero fuerte, hoy es octubre: enero del año que viene está lejos; el de este año ya pasó."""
    year, month = 2024, 4
    while (year, month) <= (2026, 2):
        _venta(dt.datetime(year, month, 5, 10), 1000.0 if month == 1 else 100.0)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    assert [m.month for m in seasons_service.profile(dt.datetime(2026, 10, 25)).peaks] == [1]
    assert seasons_service.upcoming_peak(dt.datetime(2026, 10, 25)) is None
    assert seasons_service.upcoming_peak(dt.datetime(2026, 12, 10)).month == 1  # faltan 22 días para enero de 2027


def test_el_mes_en_curso_no_entra_aunque_tenga_ventas(db):
    _historia(hasta=(2026, 2))
    _venta(dt.datetime(2026, 3, 2, 10), 99999.0)  # marzo de 2026 está en curso (AHORA = 15 de marzo)
    assert seasons_service.profile(AHORA).complete_months == 23
