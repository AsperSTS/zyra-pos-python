"""Ventanas emergentes principales, en los estados que cambian su contenido.

Lo usan la prueba de desbordes (`tests/test_ui_layout.py`) y el volcado del modo
DEBUG (`dump.py`), así que las dos revisan exactamente las mismas ventanas.
Requiere datos sembrados y una sesión iniciada.
"""

from __future__ import annotations


def dialog_scenarios() -> list[tuple[str, object, list]]:
    """(nombre, diálogo, pasos). Cada paso cambia el estado del diálogo."""
    from zyra.services import catalog_service, loans_service, sales_service
    from zyra.ui import dialogs as d
    from zyra.ui.dialogs.barcodes import BarcodesDialog
    from zyra.ui.dialogs.onboarding import OnboardingDialog
    from zyra.ui.dialogs.print_codes import KIND_LABELS, PrintCodesDialog
    from zyra.ui.dialogs.recover_pin import RecoverPinDialog
    from zyra.ui.dialogs.users import ChangePinDialog, UserDialog

    casos = []

    cobro = d.PaymentDialog(1234.5)
    casos.append(("cobro", cobro, [
        lambda: cobro._method_buttons["tarjeta"].click(),
        lambda: cobro._method_buttons["transferencia"].click(),
        lambda: cobro._method_buttons["fiado"].click(),
        lambda: (cobro._method_buttons["efectivo"].click(), cobro.inp_paid.setText("100")),
    ]))
    comun = d.QuickProductDialog(barcode="7501234599990")
    casos.append(("producto común", comun, [
        lambda: (comun.inp_cost.setText("30"), comun.inp_price.setText("20")),
    ]))
    long_product = max(catalog_service.list_products(), key=lambda product: len(product.name))
    producto = d.ProductDialog(long_product)
    casos.append(("editar producto", producto, []))
    casos.append(("nuevo producto", d.ProductDialog(), []))
    casos.append(("crédito a plazos", d.CreditDialog(), []))
    pendiente = loans_service.list_pending()[0]
    casos.append(("abono", d.AbonoDialog(pendiente), []))
    casos.append(("detalle de crédito", d.ScheduleDialog(pendiente.id), []))
    corte = d.CloseRegisterDialog()
    casos.append(("corte", corte, [lambda: (corte.inp_counted.setText("1000"), corte.btn_accept.click())]))
    ventas = sales_service.sales_for_day()
    if ventas:
        casos.append(("devolución", d.RefundDialog(ventas[0].id), []))
    casos.append(("ventas del día", d.DaySalesDialog(), []))
    casos.append(("abrir caja", d.OpenRegisterDialog(), []))
    casos.append(("movimiento de caja", d.CashMovementDialog(), []))
    casos.append(("calculadora", d.ChangeCalculatorDialog(), []))
    product = long_product
    entrada = d.StockEntryDialog(product)
    casos.append(("entrada", entrada, [lambda: entrada.radio_new.setChecked(True)]))
    casos.append(("códigos", BarcodesDialog(product), []))
    imprimir = PrintCodesDialog(catalog_service.list_products())
    casos.append(("imprimir", imprimir, [lambda: imprimir.kind._buttons[KIND_LABELS].click()]))
    casos.append(("usuario", UserDialog(), []))
    casos.append(("PIN", ChangePinDialog(1, "ROSA CON UN NOMBRE MUY LARGO PARA PROBAR"), []))
    casos.append(("login", d.LoginDialog(), []))
    casos.append(("recuperar PIN", RecoverPinDialog(), []))
    inicio = OnboardingDialog()
    casos.append(("primer arranque", inicio, [lambda i=i: inicio.pages.setCurrentIndex(i) for i in range(inicio.pages.count())]))

    return casos
