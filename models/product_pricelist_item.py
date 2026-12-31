from odoo import api, fields, models


class YgPrecioBorrado(models.Model):
    _name = 'yg.precio.borrado'
    _description = 'Regla de precio borrada (para avisar a las cajas)'
    _log_access = False

    product_tmpl_id = fields.Integer(required=True)
    fecha = fields.Datetime(required=True, index=True, default=lambda self: self.env.cr.now())

    @api.autovacuum
    def _gc_borrados(self):
        # Una caja que no abre en 60 días vuelve a comparar todo al abrir.
        self.search([('fecha', '<', fields.Datetime.subtract(fields.Datetime.now(), days=60))]).unlink()


class ProductPricelistItem(models.Model):
    _inherit = 'product.pricelist.item'

    def unlink(self):
        # Una regla borrada no deja fecha de modificación: sin esto la caja la seguiría usando.
        tmpls = {(i.product_tmpl_id or i.product_id.product_tmpl_id).id for i in self} - {False}
        res = super().unlink()
        self.env['yg.precio.borrado'].sudo().create([{'product_tmpl_id': t} for t in tmpls])
        return res
