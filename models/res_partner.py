from odoo import models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def action_open_partner_view(self):
        """Alta de cliente desde la caja: el formulario abre con el país de la empresa.

        Sin país, la localización argentina toma el CUIT como documento extranjero (código 91 en vez
        de 80) y ARCA rechaza la Factura A con el código 10013. Pasó en Las Cabañas el 10/12/2026 con
        dos clientes Responsables Inscriptos dados de alta desde la caja.

        Sólo en el alta (sin registro): al editar un cliente existente no se toca nada. Es un valor
        por defecto del formulario, el vendedor lo puede cambiar. El país sale de la empresa, no
        queda fijo en el código.
        """
        action = super().action_open_partner_view()
        country = self.env.company.country_id
        if not self and country:
            context = dict(action.get('context') or {})
            context.setdefault('default_country_id', country.id)
            action['context'] = context
        return action
