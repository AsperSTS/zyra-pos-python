"""Montos rápidos del abono.

El botón "1 pago" tiene que coincidir con el calendario real: si no, el cajero
cobra de menos y el cliente queda atrasado sin saberlo. Pasó: se restaba el
enganche dos veces.
"""

from __future__ import annotations

import pytest

from zyra.services import loans_service


@pytest.fixture()
def credito(caja):
    loans_service.create_credit("DON JOSÉ", 4000.0, 8, down_payment=500.0, item_description="TELÉFONO")
    return next(r for r in loans_service.list_pending() if r.customer_name == "DON JOSÉ")


def test_un_pago_coincide_con_el_calendario(qapp, credito):
    from zyra.ui.dialogs.abono import AbonoDialog

    calendario = loans_service.schedule(credito.id)
    montos = dict(AbonoDialog(credito)._quick_amounts())

    assert montos["1 pago $437.50"] == calendario[0].amount == 437.50


def test_todo_liquida_y_mas_no_deja(qapp, credito):
    from zyra.ui.dialogs.abono import AbonoDialog

    dialogo = AbonoDialog(credito)
    dialogo.inp_amount.setText("3500")
    assert dialogo.btn_ok.isEnabled()
    assert "liquidado" in dialogo.lbl_hint.text()

    dialogo.inp_amount.setText("3600")
    assert not dialogo.btn_ok.isEnabled()
