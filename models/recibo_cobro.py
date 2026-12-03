from collections import OrderedDict

from odoo import models


class AccountPaymentGroup(models.Model):
    _inherit = "account.payment.group"

    def _yg_recibo_datos(self):
        """Datos del RECIBO / ORDEN DE PAGO impreso (pedido de Anael y Horacio, 03/12/2026).

        - facturas: lo que cancela ESTE recibo en cada factura y el saldo que le queda.
          Confirmado: sale de la conciliación real de los pagos del recibo, y no de
          `to_pay_move_line_ids`, que en los recibos migrados del sistema anterior está vacío
          (47.592 de 47.652 al 03/12) y los hacía figurar como «anticipo». En borrador: lo que
          se eligió cancelar.
        - medios: una línea por medio de pago, con nombre claro y su detalle; los cheques, uno
          por línea; las retenciones, como medios aparte.
        """
        self.ensure_one()
        facturas = OrderedDict()
        if self.state == "posted":
            nombres = set(self.payment_ids.move_id.mapped("name"))
            invoices = (self.payment_ids.reconciled_invoice_ids
                        | self.payment_ids.reconciled_bill_ids)
            for inv in invoices.sorted(lambda m: (m.invoice_date or m.date, m.name)):
                pagado = sum(r["amount_invoice"]
                             for r in inv._get_reconciled_invoices_partials_for_receipt()
                             if r["name"] in nombres)
                if not inv.currency_id.is_zero(pagado):
                    facturas[inv] = {"fecha": inv.invoice_date or inv.date, "numero": inv.name,
                                     "pagado": abs(pagado), "saldo": abs(inv.amount_residual)}
        else:
            for line in self.to_pay_move_line_ids.sorted(lambda l: (l.date, l.move_id.name)):
                pagado = self._get_line_cancelled_amount(line)
                facturas[line] = {"fecha": line.date, "numero": line.move_id.name,
                                  "pagado": pagado,
                                  "saldo": max(abs(line.amount_residual) - abs(pagado), 0.0)}

        medios = []
        for p in self.payment_ids.sorted(lambda p: (p.journal_id.name or "", p.id)):
            cheques = p.l10n_latam_new_check_ids | p.l10n_latam_move_check_ids
            if cheques:
                for ch in cheques:
                    detalle = [x for x in (
                        ch.yaguven_bank_display,
                        "echeq" if ch.is_echeq else "",
                        ("vence %s" % ch.payment_date.strftime("%d/%m/%Y")) if ch.payment_date else "",
                    ) if x]
                    medios.append({"nombre": "Cheque Nº %s" % ch.name, "detalle": " · ".join(detalle),
                                   "importe": ch.amount})
                continue
            # El nombre del diario es lo que reconocen (Mercado Pago, Tarjetas de crédito Padua,
            # Retención de Ganancia…). Ojo: los diarios de retención son de tipo «cash», así que
            # no se puede deducir «Efectivo» del tipo; sólo se traduce el «Cash» genérico.
            nombre = p.journal_id.name
            if nombre in ("Cash", "Efectivo"):
                nombre = "Efectivo"
            detalle = []
            if p.is_card_journal or p.card_brand or p.card_last_digits:
                marca = dict(p._fields["card_brand"]._description_selection(self.env)).get(p.card_brand)
                if marca:
                    detalle.append(marca)
                if p.card_last_digits:
                    detalle.append("terminada en %s" % p.card_last_digits)
                if p.card_installments and p.card_installments > 1:
                    detalle.append("%s cuotas" % p.card_installments)
                if p.card_voucher_number:
                    detalle.append("cupón %s" % p.card_voucher_number)
            if not detalle and p.memo:
                detalle.append(p.memo)
            medios.append({"nombre": nombre, "detalle": " · ".join(detalle), "importe": p.amount,
                           "es_retencion": (p.journal_id.name or "").lower().startswith("reten")})
        # En los recibos/OP migrados del sistema anterior la retención quedó dos veces: como pago
        # en el diario de retenciones y como registro de retención (para el certificado). Se
        # muestra una sola vez: si coincide en importe con un pago de diario de retención, va
        # en esa línea. En los nuevos el pago va neto y la retención aparte (no hay doble).
        pagos_retencion = [m for m in medios if m.get("es_retencion")]
        for w in self.withholding_ids:
            gemelo = next((m for m in pagos_retencion
                           if self.currency_id.compare_amounts(m["importe"], w.amount) == 0), None)
            if gemelo:
                pagos_retencion.remove(gemelo)
                if w.name:
                    gemelo["detalle"] = " · ".join(x for x in (gemelo["detalle"], "certificado %s" % w.name) if x)
                continue
            medios.append({"nombre": "Retención %s" % (w.tax_id.name or ""),
                           "detalle": ("certificado %s" % w.name) if w.name else "",
                           "importe": w.amount})

        total_medios = sum(m["importe"] for m in medios)
        total_facturas = sum(f["pagado"] for f in facturas.values())
        a_cuenta = self.currency_id.round(total_medios - total_facturas)
        return {
            "facturas": list(facturas.values()),
            "medios": medios,
            "total_medios": total_medios,
            "total_facturas": total_facturas,
            "a_cuenta": a_cuenta if a_cuenta > 0 else 0.0,
        }
