from odoo import _, models
from odoo.exceptions import UserError
from markupsafe import Markup


class AccountMove(models.Model):
    _inherit = 'account.move'

    def action_yaguven_volver_borrador(self):
        """Volver a borrador una factura o nota de crédito de proveedor confirmada.

        En estas facturas el botón estándar de Odoo queda oculto (la localización lo reemplaza por
        el pedido de anulación ante ARCA, que para un comprobante RECIBIDO no aplica). Hace lo mismo
        que el botón estándar —`button_draft`, con todos sus controles— y deja una nota en el chatter.
        """
        if not self.env.user.has_group('yaguven_pos_lupatini.group_volver_borrador_proveedor'):
            raise UserError(_('No tenés permiso para volver facturas de proveedor a borrador.'))
        no_aplica = self.filtered(lambda m: m.move_type not in ('in_invoice', 'in_refund') or m.state != 'posted')
        if no_aplica:
            raise UserError(_('Sólo se pueden volver a borrador facturas o notas de crédito de '
                              'proveedor confirmadas: %s', ', '.join(no_aplica.mapped('display_name'))))
        self.button_draft()
        for move in self:
            move.message_post(
                body=Markup('<p>%s</p>') % _('Vuelta a borrador por %s.', self.env.user.name),
                message_type='comment',
                subtype_xmlid='mail.mt_note',
            )
        return True
