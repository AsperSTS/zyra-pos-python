"""Resumen diario para comparar con Eleventa (pendiente C de la F4).

Los datos están hechos a mano para que cada cifra se pueda comprobar con una calculadora.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from zyra.data.migrations import sync_schema
from zyra.migration import cli
from zyra.migration.summary import render, summarize, write_csv


def _llenar(con: sqlite3.Connection) -> None:
    """Datos hechos a mano. Se insertan con el mismo método que usa el importador (rellena lo fijo de los modelos)."""
    from zyra.migration.eleventa.direct import Report, _Run

    run = _Run(con, Report("x.fdb", "0" * 64, 1, "11.2"))
    put = run.insert
    for pid, code, name, stock, internal in ((1, "1001", "REFRESCO", 8500, None), (2, "1002", "GALLETAS", 2000, None),
                                             (3, "9103", "CINTA", 0, "9103")):
        put("products", {"id": pid, "barcode": code, "name": name, "search_name": name, "sale_price": 1000, "stock": stock,
                         "internal_code": internal, "code_type": "interno" if internal else "barras"})
    # 1 de marzo: 2 tickets en efectivo (100.00 y 50.00), 1 con tarjeta (30.00), 1 cancelado (999.00); 3 de marzo: uno de 20.00
    for sid, fecha, total, metodo, estado in (
        (1, "2025-03-01 10:00:00", 10000, "efectivo", "cerrada"), (2, "2025-03-01 12:30:00.500000", 5000, "efectivo", "cerrada"),
        (3, "2025-03-01 18:00:00", 3000, "tarjeta", "cerrada"), (4, "2025-03-01 19:00:00", 99900, "efectivo", "cancelada"),
        (5, "2025-03-03 09:00:00", 2000, "efectivo", "cerrada"),
    ):
        put("sales", {"id": sid, "date": fecha, "total": total, "payment": total, "payment_method": metodo, "status": estado, "folio": sid})
    for sale, pid, code, name, qty, price, sub in (
        (1, 1, "1001", "REFRESCO", 5000, 2000, 10000), (2, 2, "1002", "GALLETAS", 3333, 1500, 5000),
        (3, 2, "1002", "GALLETAS", 2000, 1500, 3000), (5, 1, "1001", "REFRESCO", 1000, 2000, 2000),
        (4, 1, "1001", "REFRESCO", 99900, 1, 99900),
    ):
        put("sale_items", {"sale_id": sale, "product_id": pid, "code": code, "name": name, "quantity": qty, "list_price": price,
                           "unit_price": price, "subtotal": sub})
    # el 3 de marzo: devolución en efectivo de 20.00 (ticket 1) y otra por tarjeta de 10.00 (ticket 3)
    put("refunds", {"id": 1, "date": "2025-03-03 15:00:00", "sale_id": 1, "total": 2000, "method": "efectivo"})
    put("refunds", {"id": 2, "date": "2025-03-03 16:00:00", "sale_id": 3, "total": 1000, "method": "mismo_metodo"})
    put("cash_sessions", {"id": 1, "status": "abierta", "opened_at": "2025-03-01 08:00:00", "opening_amount": 50000})
    for fecha, tipo, monto, motivo in (("2025-03-01 11:00:00", "entrada", 1000, "cambio"), ("2025-03-01 14:00:00", "salida", 2500, "gas"),
                                       ("2025-03-01 15:00:00", "retiro", 500, "a la caja fuerte")):
        put("cash_movements", {"session_id": 1, "date": fecha, "move_type": tipo, "amount": monto, "reason": motivo})
    con.commit()


@pytest.fixture()
def base(tmp_path) -> Path:
    ruta = tmp_path / "x.db"
    sync_schema(create_engine(f"sqlite:///{ruta}"), backup=False)
    con = sqlite3.connect(ruta)
    _llenar(con)
    con.close()
    return ruta


def _dia(resumen, dia):
    return next(d for d in resumen.days if d.day == dia)


def test_cifras_a_mano_de_un_dia(base):
    r = summarize(base, days=3)
    d = _dia(r, "2025-03-01")
    assert (d.tickets, d.total, d.cancelled) == (3, 18000, 1)  # la cancelada no suma
    assert d.by_method == {"efectivo": 15000, "tarjeta": 3000}
    assert (d.cash_in, d.cash_out) == (1000, 3000)  # la salida y el retiro salen del cajón
    assert d.cash == 15000 + 1000 - 3000  # 130.00 de efectivo del día
    assert (d.refunds, d.refunds_cash) == (0, 0)


def test_las_devoluciones_se_cuentan_el_dia_que_se_hicieron_y_solo_la_de_efectivo_baja_el_cajon(base):
    d = _dia(summarize(base, days=3), "2025-03-03")
    assert (d.tickets, d.total) == (1, 2000)
    assert (d.refunds, d.refunds_cash) == (3000, 2000)
    assert d.cash == 2000 - 2000  # el efectivo vendido menos lo devuelto en efectivo
    assert _dia(summarize(base, days=3), "2025-03-01").refunds == 0


def test_un_dia_sin_ventas_sale_en_ceros(base):
    d = _dia(summarize(base, days=3), "2025-03-02")
    assert (d.tickets, d.total, d.cancelled, d.cash, d.refunds) == (0, 0, 0, 0, 0)


def test_por_omision_termina_en_el_ultimo_dia_con_ventas(base):
    r = summarize(base, days=3)
    assert r.last_day == "2025-03-03" and [d.day for d in r.days] == ["2025-03-01", "2025-03-02", "2025-03-03"]
    assert summarize(base, days=2, end_day="2025-03-01").days[-1].day == "2025-03-01"


def test_las_existencias_de_los_productos_pedidos(base):
    r = summarize(base, days=1, product_codes=["1002", "9103", "NO-EXISTE"])
    assert [(s.code, s.name, s.stock) for s in r.stock] == [("1002", "GALLETAS", 2000), ("9103", "CINTA", 0)]  # en el orden pedido; el código interno también vale


def test_por_omision_son_los_mas_vendidos_de_los_ultimos_30_dias(base):
    r = summarize(base, days=1)
    assert [s.code for s in r.stock] == ["1001", "1002"]  # por ingresos: refresco 120.00 (sin la cancelada), galletas 80.00
    refresco = r.stock[0]
    assert refresco.stock == 8500 and refresco.sold_30d == 6000  # 5 + 1 piezas; la cancelada no cuenta


def test_los_productos_comunes_sin_producto_no_estorban(base):
    from zyra.migration.eleventa.direct import Report, _Run

    con = sqlite3.connect(base)
    _Run(con, Report("x.fdb", "0" * 64, 1, "11.2")).insert("sale_items", {
        "sale_id": 5, "product_id": None, "code": "X", "name": "COMUN", "quantity": 1000, "list_price": 100,
        "unit_price": 100, "subtotal": 100})
    con.commit()
    con.close()
    assert [s.code for s in summarize(base, days=1).stock] == ["1001", "1002"]


def test_una_base_sin_ventas(tmp_path):
    ruta = tmp_path / "vacia.db"
    sync_schema(create_engine(f"sqlite:///{ruta}"), backup=False)
    r = summarize(ruta)
    assert r.last_day is None and render(r) == "No hay ventas cobradas en esa base."


def test_leer_no_modifica_el_archivo(base):
    antes = base.read_bytes()
    summarize(base, days=5)
    assert base.read_bytes() == antes
    with pytest.raises(FileNotFoundError):
        summarize(base.with_name("no_existe.db"))


def test_el_texto_trae_los_dias_y_las_existencias(base):
    texto = render(summarize(base, days=3, product_codes=["1001"]))
    assert "2025-03-01" in texto and "$180.00" in texto and "$130.00" in texto
    assert "REFRESCO" in texto and "Por forma de pago:" in texto and "tarjeta $30.00" in texto


def test_el_csv(base, tmp_path):
    destino = tmp_path / "r.csv"
    write_csv(summarize(base, days=3, product_codes=["1001"]), destino)
    lineas = destino.read_text(encoding="utf-8").splitlines()
    assert lineas[0] == "dia,tickets,total,canceladas,efectivo,devuelto"
    assert "2025-03-01,3,180.00,1,130.00,0.00" in lineas
    assert "1001,REFRESCO,8.5,6" in lineas


def test_la_linea_de_comandos(base, tmp_path, capsys):
    csv_path = tmp_path / "r.csv"
    assert cli.main(["resumen", str(base), "--dias", "3", "--productos", "1001,1002", "--csv", str(csv_path)]) == 0
    salida = capsys.readouterr().out
    assert "2025-03-03" in salida and "GALLETAS" in salida and csv_path.exists()
    assert cli.main(["resumen", str(tmp_path / "no.db")]) == 2
    basura = tmp_path / "basura.db"
    basura.write_bytes(b"no es sqlite" * 50)
    assert cli.main(["resumen", str(basura)]) == 2


def test_el_asistente_guarda_y_muestra_el_resumen(tmp_path, monkeypatch, qapp):
    """Lo que ve quien importa: el reporte de conciliación y debajo el resumen de los últimos días."""
    from zyra.migration.eleventa import direct
    from zyra.services import import_service

    def falso_migrate(source, output):
        sync_schema(create_engine(f"sqlite:///{output}"), backup=False)
        from zyra.migration.eleventa.direct import _Run

        con = sqlite3.connect(output)
        _Run(con, direct.Report("x", "0" * 64, 1, "11.2")).insert("sales", {
            "date": "2025-03-01 10:00:00", "total": 10000, "payment": 10000, "payment_method": "efectivo", "folio": 1})
        con.commit()
        con.close()
        return direct.Report("PDVDATA.FDB", "0" * 64, 1, "11.2")

    monkeypatch.setattr(import_service, "migrate", falso_migrate)
    fuente = tmp_path / "PDVDATA.FDB"
    fuente.write_bytes(b"x")
    resultado = import_service.import_eleventa(fuente, tmp_path / "nueva.sqlite")
    assert "2025-03-01" in resultado.summary_text and "$100.00" in resultado.summary_text
    assert (tmp_path / "nueva.resumen.txt").read_text(encoding="utf-8") == resultado.summary_text
    from zyra.ui.dialogs import ImportEleventaDialog

    d = ImportEleventaDialog()
    d._on_done(resultado)
    assert "Resumen de nueva.sqlite" in d.txt_report.toPlainText()
    d.close()


def test_si_el_resumen_falla_la_importacion_no_se_pierde(tmp_path, monkeypatch):
    from zyra.migration.eleventa import direct
    from zyra.services import import_service

    def falso_migrate(source, output):
        sync_schema(create_engine(f"sqlite:///{output}"), backup=False)
        return direct.Report("PDVDATA.FDB", "0" * 64, 1, "11.2")

    def revienta(path):
        raise RuntimeError("boom")

    monkeypatch.setattr(import_service, "migrate", falso_migrate)
    monkeypatch.setattr(import_service, "summarize", revienta)
    fuente = tmp_path / "PDVDATA.FDB"
    fuente.write_bytes(b"x")
    resultado = import_service.import_eleventa(fuente, tmp_path / "nueva.sqlite")
    assert resultado.summary_text == "" and resultado.path.exists()


def _agregar_venta(base, sid, fecha, estado, producto, codigo, nombre, cantidad, subtotal):
    from zyra.migration.eleventa.direct import Report, _Run

    con = sqlite3.connect(base)
    run = _Run(con, Report("x.fdb", "0" * 64, 1, "11.2"))
    run.insert("sales", {"id": sid, "date": fecha, "total": subtotal, "payment": subtotal, "payment_method": "efectivo",
                         "status": estado, "folio": sid})
    run.insert("sale_items", {"sale_id": sid, "product_id": producto, "code": codigo, "name": nombre, "quantity": cantidad,
                              "list_price": 1, "unit_price": 1, "subtotal": subtotal})
    con.commit()
    con.close()


def test_lo_vendido_fuera_de_los_30_dias_no_cuenta(base):
    _agregar_venta(base, 50, "2025-01-20 10:00:00", "cerrada", 1, "1001", "REFRESCO", 40000, 500000)  # 42 días antes del 3 de marzo
    refresco = next(s for s in summarize(base, days=1).stock if s.code == "1001")
    assert refresco.sold_30d == 6000  # la venta vieja no suma ni en piezas ni en el orden por ingresos
    assert [s.code for s in summarize(base, days=1).stock] == ["1001", "1002"]
    # La ventana son los 30 días ANTERIORES al último día: el 1 de febrero (30 días antes del 3 de marzo) queda fuera,
    # el 2 de febrero (29 días antes) queda dentro.
    _agregar_venta(base, 51, "2025-02-01 10:00:00", "cerrada", 2, "1002", "GALLETAS", 1000, 900000)
    assert next(s for s in summarize(base, days=1).stock if s.code == "1002").sold_30d == 3333 + 2000
    _agregar_venta(base, 52, "2025-02-02 10:00:00", "cerrada", 2, "1002", "GALLETAS", 1000, 900000)
    assert next(s for s in summarize(base, days=1).stock if s.code == "1002").sold_30d == 3333 + 2000 + 1000


def test_una_venta_cancelada_no_cambia_el_orden_de_los_mas_vendidos(base):
    _agregar_venta(base, 60, "2025-03-02 10:00:00", "cancelada", 2, "1002", "GALLETAS", 1000, 7000000)
    assert [s.code for s in summarize(base, days=1).stock] == ["1001", "1002"]
