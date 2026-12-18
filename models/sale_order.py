from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    @api.depends('margin')
    def _compute_extra_total_fields(self):
        """Pedido de Anael (30/11/2026): la línea «Margen (x%)» que sale_margin agrega debajo
        del total sólo la ve quien tiene «Ver margen en ventas».

        Se identifica por su importe (= order.margin) y por llevar el porcentaje en la
        etiqueta, NO por el texto: `env._` traduce con el módulo que lo llama, así que desde
        acá «Margin (%)» queda en inglés y nunca coincide con la etiqueta traducida por
        sale_margin (probado en producción 30/11). «Ventaja total» no lleva «%»."""
        super()._compute_extra_total_fields()
        if self.env.user.has_group('yaguven_pos_lupatini.group_ver_margen_ventas'):
            return
        for order in self:
            if not order.margin or not order.extra_total_fields:
                continue
            grupos = order.extra_total_fields
            for grupo in grupos:
                grupo['lines'] = [
                    l for l in grupo.get('lines', [])
                    if not (l.get('value') == order.margin and '%' in (l.get('label') or ''))
                ]
            order.extra_total_fields = grupos

    @api.model
    def yg_crear_presupuesto_desde_caja(self, config_id, datos):
        """Guarda el carrito de la caja como presupuesto de Ventas (pedido de Anael, 04/11/2026).

        La caja de O20 no trae «guardar carrito como cotización»: sólo trae una cotización
        existente (`load_sale_order_from_pos`). Si el cajero deja el carrito guardado en la caja,
        queda como pos.order en borrador, no aparece en «Cotización/orden» y además impide cerrar
        la sesión (`close_session_from_ui` rechaza cualquier orden en borrador).

        `datos` (lo arma la caja):
            partner_id, pricelist_id, fiscal_position_id,
            lines: [{product_id, qty, price_unit, discount, tax_ids}]

        Criterios:
        - El precio y el descuento se copian TAL CUAL están en el carrito (precio libre, descuento
          del cajero). Con `price_unit` explícito y `technical_price_unit` en 0, la línea queda
          marcada como precio manual y `_compute_price_unit` no la vuelve a la lista.
        - Responsable = usuario que está en la caja; almacén = el de la caja. La unidad operativa
          se completa sola desde el almacén (`yaguven_operating_unit`). Sin esto el presupuesto
          quedaría sin sucursal (regla B.27 del estudio).
        - Cliente obligatorio: un presupuesto anónimo no se puede encontrar cuando el cliente vuelve.

        Devuelve {'id', 'name'} del presupuesto creado.
        """
        config = self.env['pos.config'].browse(config_id).exists()
        if not config:
            raise UserError(_('No se encontró la caja.'))

        partner = self.env['res.partner'].browse(datos.get('partner_id') or 0).exists()
        anonimos = config.default_partner_id | (
            self.env.ref('l10n_ar.par_cfa', raise_if_not_found=False) or self.env['res.partner'])
        if not partner:
            raise UserError(_('Elegí el cliente antes de guardar el presupuesto.'))
        if partner in anonimos:
            raise UserError(_('Un presupuesto a «%s» no se puede buscar después, cuando el cliente '
                              'vuelve: cargá a la persona con su nombre y guardalo de nuevo.',
                              partner.display_name))

        lineas = [l for l in datos.get('lines') or [] if l.get('product_id')]
        if not lineas:
            raise UserError(_('El carrito está vacío: no hay nada para guardar como presupuesto.'))
        if any((l.get('qty') or 0) <= 0 for l in lineas):
            raise UserError(_('El carrito tiene líneas en cero o en negativo (devoluciones). '
                              'Un presupuesto sólo lleva cantidades positivas.'))

        vals = {
            'partner_id': partner.id,
            'company_id': config.company_id.id,
            'user_id': self.env.user.id,
            'warehouse_id': config.warehouse_id.id,
            'origin': config.name,
            'order_line': [(0, 0, {
                'product_id': l['product_id'],
                'product_uom_qty': l['qty'],
                'price_unit': l.get('price_unit') or 0.0,
                'technical_price_unit': 0.0,
                'discount': l.get('discount') or 0.0,
                'tax_ids': [(6, 0, l.get('tax_ids') or [])],
            }) for l in lineas],
        }
        if datos.get('pricelist_id'):
            vals['pricelist_id'] = datos['pricelist_id']
        if datos.get('fiscal_position_id'):
            vals['fiscal_position_id'] = datos['fiscal_position_id']
        if config.crm_team_id:
            vals['team_id'] = config.crm_team_id.id

        presupuesto = self.with_company(config.company_id).create(vals)
        presupuesto.message_post(body=_(
            'Presupuesto guardado desde la caja %(caja)s por %(usuario)s.',
            caja=config.name, usuario=self.env.user.name))
        return {'id': presupuesto.id, 'name': presupuesto.name}

    @api.model
    def yg_actualizar_presupuesto_desde_caja(self, config_id, order_id, datos):
        """Actualiza un presupuesto existente con el carrito de la caja (pedido de Lucas, 18/12/2026).

        Caso: el cliente vuelve y pide más cosas. El cajero trae el presupuesto con
        «Cotización/orden», suma productos y toca «Guardar como presupuesto». Antes el botón se
        frenaba («ya existe»); ahora el presupuesto queda IGUAL al carrito, con el mismo número:
        - línea del carrito que vino del presupuesto (`sale_order_line_id`) → se actualiza
          cantidad, precio, descuento e impuestos;
        - línea nueva del carrito → se agrega;
        - línea del presupuesto que el cajero sacó del carrito → se borra.

        Frenos (UserError, el carrito queda intacto en la caja):
        - el presupuesto ya no está en borrador/enviado (confirmado o cancelado);
        - el cliente del carrito no es el del presupuesto;
        - el presupuesto tiene anticipos o líneas ya cobradas en otra orden de caja: borrar o
          cambiar esas líneas rompería lo cobrado.

        `datos`: igual que en yg_crear_presupuesto_desde_caja, y cada línea puede traer
        `sale_order_line_id`. Devuelve {'id', 'name'}.
        """
        config = self.env['pos.config'].browse(config_id).exists()
        if not config:
            raise UserError(_('No se encontró la caja.'))
        presupuesto = self.browse(order_id or 0).exists()
        if not presupuesto:
            raise UserError(_('No se encontró el presupuesto original.'))
        if presupuesto.state not in ('draft', 'sent'):
            raise UserError(_('El presupuesto %s ya no se puede modificar (está confirmado o '
                              'cancelado). Guardá los productos nuevos como otro presupuesto.',
                              presupuesto.name))
        if (datos.get('partner_id') or 0) != presupuesto.partner_id.id:
            raise UserError(_('El cliente del carrito no es el del presupuesto %(p)s (%(c)s). '
                              'Volvé a poner ese cliente para actualizarlo.',
                              p=presupuesto.name, c=presupuesto.partner_id.display_name))

        lineas = [l for l in datos.get('lines') or [] if l.get('product_id')]
        if not lineas:
            raise UserError(_('El carrito está vacío: no hay nada para guardar en el presupuesto.'))
        if any((l.get('qty') or 0) <= 0 for l in lineas):
            raise UserError(_('El carrito tiene líneas en cero o en negativo (devoluciones). '
                              'Un presupuesto sólo lleva cantidades positivas.'))

        de_producto = presupuesto.order_line.filtered(lambda sl: not sl.display_type)
        cobradas = de_producto.filtered(
            lambda sl: sl.is_downpayment or sl.pos_order_line_ids.filtered(
                lambda pl: pl.order_id.state not in ('draft', 'cancel')))
        if cobradas:
            raise UserError(_('El presupuesto %s ya tiene anticipos o productos cobrados en caja: '
                              'no lo modificamos para no tocar lo cobrado. Guardá los productos '
                              'nuevos como otro presupuesto.', presupuesto.name))

        comandos, usadas = [], set()
        for l in lineas:
            valores = {
                'product_uom_qty': l['qty'],
                'price_unit': l.get('price_unit') or 0.0,
                'technical_price_unit': 0.0,
                'discount': l.get('discount') or 0.0,
                'tax_ids': [(6, 0, l.get('tax_ids') or [])],
            }
            sl_id = l.get('sale_order_line_id')
            # Si dos líneas del carrito apuntan a la misma del presupuesto (el cajero la
            # duplicó), la primera la actualiza y las demás entran como líneas nuevas.
            if sl_id and sl_id in de_producto.ids and sl_id not in usadas:
                usadas.add(sl_id)
                # Sin product_id: es el mismo producto, y reescribirlo dispara de nuevo los
                # cálculos de descripción y precio de lista.
                comandos.append((1, sl_id, valores))
            else:
                comandos.append((0, 0, dict(valores, product_id=l['product_id'])))
        sacadas = de_producto.filtered(lambda sl: sl.id not in usadas)
        comandos += [(2, sl.id) for sl in sacadas]

        antes = presupuesto.amount_total
        presupuesto.with_company(config.company_id).write({'order_line': comandos})
        nuevas = sum(1 for c in comandos if c[0] == 0)
        presupuesto.message_post(body=_(
            'Presupuesto actualizado desde la caja %(caja)s por %(usuario)s: %(n)s producto(s) '
            'agregado(s), %(s)s sacado(s). Total %(antes)s → %(despues)s.',
            caja=config.name, usuario=self.env.user.name, n=nuevas, s=len(sacadas),
            antes=presupuesto.currency_id.format(antes),
            despues=presupuesto.currency_id.format(presupuesto.amount_total)))
        return {'id': presupuesto.id, 'name': presupuesto.name}


class SaleOrderPresupuestoCaja(models.Model):
    """Pedido de Anael (02/12/2026): el presupuesto impreso de la caja muestra precio unitario
    e importe con IVA, como se ven en pantalla; el IVA sigue discriminado en los totales.
    «Por ahora sólo los de PDV»: los presupuestos de Ventas quedan como están.

    Un presupuesto es de caja si su origen es el nombre de una caja (así lo deja
    yg_crear_presupuesto_desde_caja). No se cambia la configuración de precios de la compañía
    (account_price_include): movería todos los precios del sistema."""
    _inherit = 'sale.order'

    yg_desde_caja = fields.Boolean(string='Presupuesto de caja', compute='_compute_yg_desde_caja')

    @api.depends('origin')
    def _compute_yg_desde_caja(self):
        cajas = set(self.env['pos.config'].sudo().search([]).mapped('name'))
        for order in self:
            order.yg_desde_caja = bool(order.origin) and order.origin in cajas


class SaleOrderLinePresupuestoCaja(models.Model):
    _inherit = 'sale.order.line'

    yg_price_unit_iva = fields.Monetary(
        string='Precio unitario con IVA', compute='_compute_yg_price_unit_iva',
        currency_field='currency_id')

    @api.depends('price_unit', 'tax_ids', 'product_id', 'order_id.partner_shipping_id')
    def _compute_yg_price_unit_iva(self):
        for line in self:
            if line.tax_ids:
                line.yg_price_unit_iva = line.tax_ids.compute_all(
                    line.price_unit, line.currency_id, 1.0, product=line.product_id,
                    partner=line.order_id.partner_shipping_id)['total_included']
            else:
                line.yg_price_unit_iva = line.price_unit
