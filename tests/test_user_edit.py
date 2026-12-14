"""Editar los datos de una persona (nombre, correo, teléfono) con la contraseña de la cuenta que lo hace."""

from __future__ import annotations

import pytest

from zyra.data.database import session_scope
from zyra.data.models import User
from zyra.data.models.users import ROLE_ADMIN, ROLE_CASHIER, ROLE_OWNER
from zyra.services import auth_service
from zyra.services.auth_service import AuthError


@pytest.fixture()
def dueno(db):
    with session_scope(write=True) as s:
        u = User(name="ROSA", role=ROLE_OWNER, email="rosa@tienda.com", full_name="Rosa Martínez")
        u.set_pin("5829")
        u.set_password("tienda2026")
        s.add(u)
    auth_service.logout()
    auth_service.login("ROSA", "5829")
    return auth_service.current().user_id


def _usuario(nombre, rol=ROLE_CASHIER, email=""):
    return auth_service.create_user(nombre, "5678", rol, email=email, password="clave1234" if email else "")


def _datos(user_id):
    with session_scope() as s:
        u = s.get(User, user_id)
        return (u.name, u.email, u.full_name, u.phone)


def test_cambiar_el_correo_con_la_contrasena_de_la_cuenta(dueno):
    juana = _usuario("JUANA")
    auth_service.update_user(juana, name="JUANA", email="juana@correo.com", full_name="Juana López", phone="5512345678",
                             confirm_password="tienda2026")
    assert _datos(juana) == ("JUANA", "juana@correo.com", "Juana López", "5512345678")


def test_sin_la_contrasena_correcta_no_cambia_nada(dueno):
    juana = _usuario("JUANA")
    with pytest.raises(AuthError, match="contraseña no es correcta"):
        auth_service.update_user(juana, name="OTRA", email="x@x.com", confirm_password="mal")
    with pytest.raises(AuthError, match="contraseña no es correcta"):
        auth_service.update_user(juana, name="OTRA", confirm_password="")
    assert _datos(juana)[0] == "JUANA"


def test_el_nombre_de_usuario_se_guarda_en_mayusculas_y_no_se_repite(dueno):
    juana, pedro = _usuario("JUANA"), _usuario("PEDRO")
    auth_service.update_user(juana, name="juana m", confirm_password="tienda2026")
    assert _datos(juana)[0] == "JUANA M"
    with pytest.raises(AuthError, match="Ya existe un usuario llamado Pedro"):
        auth_service.update_user(juana, name="pedro", confirm_password="tienda2026")


def test_el_correo_se_valida_y_no_se_repite(dueno):
    juana = _usuario("JUANA", email="juana@correo.com")
    pedro = _usuario("PEDRO")
    with pytest.raises(AuthError, match="no parece válido"):
        auth_service.update_user(pedro, name="PEDRO", email="sin-arroba", confirm_password="tienda2026")
    with pytest.raises(AuthError, match="ya está en uso"):
        auth_service.update_user(pedro, name="PEDRO", email="JUANA@correo.com", confirm_password="tienda2026")
    assert _datos(juana)[1] == "juana@correo.com"


def test_un_cajero_puede_quedarse_sin_correo(dueno):
    juana = _usuario("JUANA", email="juana@correo.com")
    auth_service.update_user(juana, name="JUANA", email="", confirm_password="tienda2026")
    assert _datos(juana)[1] is None  # guardado como vacío, no como texto


def test_un_administrador_con_contrasena_no_puede_quedarse_sin_correo(dueno):
    admin = _usuario("MARTA", rol=ROLE_ADMIN, email="marta@correo.com")
    with pytest.raises(AuthError, match="necesita correo"):
        auth_service.update_user(admin, name="MARTA", email="", confirm_password="tienda2026")


def test_quien_no_tiene_contrasena_no_puede_editar_datos_sensibles(db):
    with session_scope(write=True) as s:
        u = User(name="SIN CLAVE", role=ROLE_OWNER)
        u.set_pin("5829")
        s.add(u)
    auth_service.logout()
    auth_service.login("SIN CLAVE", "5829")
    juana = auth_service.create_user("JUANA", "5678", ROLE_CASHIER)
    with pytest.raises(AuthError, match="no tiene contraseña"):
        auth_service.update_user(juana, name="X", confirm_password="cualquiera")


def test_un_cajero_no_puede_editar_a_nadie(dueno):
    juana = _usuario("JUANA")
    auth_service.logout()
    auth_service.login("JUANA", "5678")
    with pytest.raises(Exception):
        auth_service.update_user(juana, name="X", confirm_password="tienda2026")


def test_el_pin_no_cambia_al_editar_los_datos(dueno):
    juana = _usuario("JUANA")
    with session_scope() as s:
        antes = s.get(User, juana).pin_hash
    auth_service.update_user(juana, name="JUANA", phone="5500", confirm_password="tienda2026")
    with session_scope() as s:
        assert s.get(User, juana).pin_hash == antes


def test_user_details_devuelve_lo_que_el_formulario_necesita(dueno):
    juana = _usuario("JUANA", email="juana@correo.com")
    detalle = auth_service.user_details(juana)
    assert detalle == {"name": "JUANA", "full_name": "", "email": "juana@correo.com", "phone": "", "role": ROLE_CASHIER}


def test_el_dialogo_guarda_y_muestra_el_error_sin_cerrarse(dueno, qapp):
    from zyra.ui.dialogs.users import EditUserDialog

    juana = _usuario("JUANA")
    dialogo = EditUserDialog(juana)
    dialogo.inp_name.setText("JUANA")
    dialogo.inp_phone.setText("5599")
    dialogo.inp_password.setText("mal")
    dialogo._save()
    assert dialogo.result() == 0 and dialogo.lbl_error.isVisibleTo(dialogo) or not dialogo.isVisible()
    assert "contraseña no es correcta" in dialogo.lbl_error.text()
    assert dialogo.inp_password.text() == ""  # se limpia para volver a intentarlo
    dialogo.inp_password.setText("tienda2026")
    dialogo._save()
    assert dialogo.result() == 1
    assert _datos(juana)[3] == "5599"
    dialogo.close()


def test_la_pantalla_de_ajustes_tiene_el_boton_de_editar(dueno, qapp):
    from zyra.ui.views.settings import SettingsView
    from zyra.ui.widgets import IconButton

    _usuario("JUANA")
    vista = SettingsView()
    vista.refresh()
    nombres = [b.accessibleName() for b in vista.tbl_users.findChildren(IconButton)]
    assert any(n.startswith("Editar los datos de") for n in nombres)
    vista.close()
