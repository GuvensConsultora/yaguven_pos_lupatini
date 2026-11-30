# -*- coding: utf-8 -*-
"""Que la caja no quede afuera cuando Odoo renueva la sesión (30/11/2026, arranque de Lupatini).

Odoo 20 renueva la sesión de cada usuario cada 3 horas (`SESSION_ROTATION_INTERVAL`) y deja
viva la sesión vieja sólo 2 minutos (`SESSION_DELETION_TIMER`). La caja sigue mandando pedidos
con la sesión vieja (chequeo cada 10 s y conexión en vivo) y, pasados esos 2 minutos, el
servidor la da por vencida y la cierra: aparece «user is not connected» y las ventas quedan
guardadas en la PC. Medido en producción: Padua entró 07:49 y se le cortó 10:52.

Se alarga la renovación a 12 horas (una jornada) y la gracia de la sesión vieja a 8 horas.
No cambia permisos ni datos; sólo cuándo se cambia el identificador de la sesión.
"""
import importlib
import logging

_logger = logging.getLogger(__name__)

RENOVACION = 60 * 60 * 12
GRACIA = 60 * 60 * 8

_sesion = importlib.import_module('odoo.http.session')
if getattr(_sesion, 'SESSION_ROTATION_INTERVAL', None) is not None:
    _sesion.SESSION_ROTATION_INTERVAL = RENOVACION
if getattr(_sesion, 'SESSION_DELETION_TIMER', None) is not None:
    _sesion.SESSION_DELETION_TIMER = GRACIA
_logger.info('yaguven_pos_lupatini: renovación de sesión %ss, gracia de sesión vieja %ss',
             _sesion.SESSION_ROTATION_INTERVAL, _sesion.SESSION_DELETION_TIMER)
