import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";

/**
 * «Guardar como presupuesto» en el menú ⋮ de la caja (pedido de Anael, 04/11/2026).
 *
 * La caja de O20 sólo trae una cotización existente («Cotización/orden»); no guarda el carrito
 * como cotización. Si el cajero deja el carrito guardado en la caja, queda como venta en curso:
 * no aparece en «Cotización/orden» y además impide cerrar la sesión (pasó con la 3008, 03/11).
 *
 * El botón manda el carrito al servidor (`sale.order.yg_crear_presupuesto_desde_caja`), que crea
 * el presupuesto en Ventas, y después saca el carrito de la caja con el mismo camino que usa el
 * botón de borrar orden (`deleteOrders`: si la orden ya estaba sincronizada, la cancela en el
 * servidor), así no queda nada pendiente. Las validaciones de fondo (cliente, cantidades) están en
 * el servidor; acá sólo se frena lo que se ve sin consultarlo.
 */
patch(ControlButtons.prototype, {
    async onClickGuardarPresupuesto() {
        const orden = this.pos.getOrder();
        if (!orden || !orden.lines.length) {
            this.notification.add(_t("El carrito está vacío."), { type: "warning" });
            return;
        }
        // Carrito que vino de un presupuesto («Cotización/orden»): se actualiza ese mismo
        // presupuesto en vez de crear otro (pedido de Lucas, 18/12/2026). Antes se frenaba acá.
        const origenes = new Set(
            orden.lines.filter((l) => l.sale_order_origin_id).map((l) => l.sale_order_origin_id.id)
        );
        if (origenes.size > 1) {
            this.notification.add(
                _t("El carrito mezcla productos de más de un presupuesto: no se puede actualizar. Guardalos por separado."),
                { type: "warning" }
            );
            return;
        }
        const anticipo = this.pos.config.down_payment_product_id;
        if (
            origenes.size &&
            orden.lines.some((l) => anticipo && l.product_id.id === anticipo.id)
        ) {
            this.notification.add(
                _t("El carrito tiene un anticipo: sacalo antes de actualizar el presupuesto."),
                { type: "warning" }
            );
            return;
        }
        if (!orden.partner_id) {
            this.notification.add(_t("Elegí el cliente antes de guardar el presupuesto."), {
                type: "warning",
            });
            return;
        }

        const datos = {
            partner_id: orden.partner_id.id,
            pricelist_id: orden.pricelist_id?.id || false,
            fiscal_position_id: orden.fiscal_position_id?.id || false,
            lines: orden.lines.map((l) => ({
                product_id: l.product_id.id,
                qty: l.qty,
                price_unit: l.price_unit,
                discount: l.discount || 0,
                tax_ids: (l.tax_ids || []).map((t) => t.id),
                sale_order_line_id: l.sale_order_line_id?.id || false,
            })),
        };

        // Si el servidor rechaza (cliente anónimo, cantidades, presupuesto ya confirmado), el
        // error se muestra solo y el carrito queda intacto en la caja: no se borra nada antes de
        // tener el presupuesto.
        const [origenId] = origenes;
        const presupuesto = origenId
            ? await this.pos.data.call("sale.order", "yg_actualizar_presupuesto_desde_caja", [
                  this.pos.config.id,
                  origenId,
                  datos,
              ])
            : await this.pos.data.call("sale.order", "yg_crear_presupuesto_desde_caja", [
                  this.pos.config.id,
                  datos,
              ]);

        await this.pos.deleteOrders([orden]);
        await this.pos.afterOrderDeletion();
        this.notification.add(
            origenId
                ? _t("Presupuesto %s actualizado.", presupuesto.name)
                : _t("Presupuesto %s guardado.", presupuesto.name),
            { type: "success" }
        );

        // Imprimir el presupuesto para dárselo al cliente (pedido de Anael, 19/11/2026). Va
        // después de guardarlo: si el PDF falla, el presupuesto ya existe y se reimprime desde
        // Ventas; por eso el error sólo avisa y no deshace nada.
        try {
            await this.env.services.report.doAction("sale.action_report_saleorder", [
                presupuesto.id,
            ]);
        } catch {
            this.notification.add(
                _t("El presupuesto %s quedó guardado, pero no se pudo abrir para imprimir. Lo podés imprimir desde Ventas.", presupuesto.name),
                { type: "warning" }
            );
        }
    },
});
