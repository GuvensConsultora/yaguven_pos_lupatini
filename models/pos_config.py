from odoo import fields, models
from odoo.tools import SQL

FMT = 'YYYY-MM-DD HH24:MI:SS'


class PosConfig(models.Model):
    _inherit = 'pos.config'

    def _yg_listas_de_la_caja(self):
        listas = self._get_available_pricelists()
        bases = self.env['product.pricelist.item'].sudo().search([
            ('pricelist_id', 'in', listas.ids), ('base', '=', 'pricelist'), ('base_pricelist_id', '!=', False),
        ]).base_pricelist_id
        return listas | bases

    def yg_precios_sellos(self, desde=False):
        """Qué productos cambiaron de costo, precio o regla desde `desde` (UTC). Sólo ids y fecha: es liviano."""
        self.ensure_one()
        self.check_access('read')
        self.env.flush_all()
        listas = self._yg_listas_de_la_caja().ids or [0]
        desde = fields.Datetime.to_datetime(desde or '2000-01-01 00:00:00')
        filas = self.env.execute_query(SQL("""
            SELECT tmpl, to_char(max(w), %(fmt)s) FROM (
                SELECT id AS tmpl, write_date AS w FROM product_template WHERE write_date >= %(d)s AND available_in_pos
                UNION ALL
                SELECT product_tmpl_id, write_date FROM product_product WHERE write_date >= %(d)s
                UNION ALL
                SELECT COALESCE(i.product_tmpl_id, p.product_tmpl_id), i.write_date
                  FROM product_pricelist_item i LEFT JOIN product_product p ON p.id = i.product_id
                 WHERE i.write_date >= %(d)s AND i.pricelist_id = ANY(%(l)s)
                UNION ALL
                SELECT product_tmpl_id, fecha FROM yg_precio_borrado WHERE fecha >= %(d)s
            ) c WHERE tmpl IS NOT NULL GROUP BY tmpl""", fmt=FMT, d=desde, l=listas))
        return {'ahora': fields.Datetime.to_string(self.env.cr.now()), 'sellos': dict(filas)}

    def yg_precios_datos(self, tmpl_ids):
        """Producto y TODAS sus reglas vigentes en las listas de esta caja, con el formato nativo de la caja."""
        self.ensure_one()
        E = self.env
        tmpls = E['product.template'].with_context(bin_size=True).search([('id', 'in', tmpl_ids), ('available_in_pos', '=', True)])
        prods = tmpls.product_variant_ids
        Item = E['product.pricelist.item']
        items = Item.search(Item._load_pos_data_domain({
            'product.pricelist': self._yg_listas_de_la_caja(), 'product.product': prods,
            'product.category': E['product.category'].search([]),
        }))
        return {
            'product.template': tmpls._load_pos_data_read(tmpls, self),
            'product.product': prods._load_pos_data_read(prods, self),
            'product.pricelist.item': items._load_pos_data_read(items, self),
        }
