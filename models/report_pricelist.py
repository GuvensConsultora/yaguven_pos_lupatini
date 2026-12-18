from odoo import models


class ReportPricelistLupatini(models.AbstractModel):
    """Lista de precios impresa ordenada por código interno, como en la versión 17.

    La 20 agrupa por categoría y deja el orden de la pantalla (por nombre). En Lupatini el código
    interno (rubro.subrubro.artículo) es el orden con el que trabajan, así que se ordena por
    referencia interna y se sacan los cortes de categoría. Los productos sin código van al final,
    por nombre. Sólo cambia el orden del impreso, no los precios.
    """
    _inherit = 'report.product.report_pricelist'

    def _get_report_data(self, data, report_type='html'):
        res = super()._get_report_data(data, report_type)
        productos = res.get('products') or []
        productos.sort(key=lambda p: (not p.get('default_code'), p.get('default_code') or '', p.get('name') or ''))
        for p in productos:
            p['category'] = False
        return res
