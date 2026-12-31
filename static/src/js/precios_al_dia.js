/**
 * Precios al día sin recargar la caja (lup-145).
 *
 * Odoo no avisa a las cajas abiertas que cambió un precio, y al abrir sólo actualiza los productos
 * precargados: los que el vendedor encontró buscando quedan con el precio viejo. Con la caja ya abierta y en
 * segundo plano se pregunta qué cambió, se traen sólo esos productos (de a tandas) y se aplican sin tocar la venta en
 * pantalla: los productos que están en ella esperan a que termine.
 */
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";
import { reindexarProductos } from "./indice_reglas";

const PRIMERA_MS = 300;
const CADA_MS = 2 * 60 * 1000;
const TANDA = 20; // más grande congela la pantalla (300 productos en tandas de 200: 2,2 s)
const MARGEN_MIN = 30; // una importación larga guarda la fecha en que empezó, no en la que terminó
const REGLA = "product.pricelist.item";
const esperar = (ms) => new Promise((ok) => setTimeout(ok, ms));

patch(PosStore.prototype, {
    async afterProcessServerData() {
        const res = await super.afterProcessServerData(...arguments);
        this.ygClave = `yg_precios_${odoo.info?.db}_${odoo.pos_config_id}`;
        const ciclo = async () => {
            try {
                await this.ygActualizarPrecios();
            } catch (e) {
                console.warn("Precios al día: se reintenta en la próxima vuelta", e);
            }
            setTimeout(ciclo, CADA_MS);
        };
        setTimeout(ciclo, PRIMERA_MS);
        return res;
    },

    /** Productos de la venta en pantalla: su precio no se toca hasta que esa venta termina. */
    ygEnVenta() {
        return new Set((this.getOrder()?.lines || []).map((l) => l.product_id?.product_tmpl_id?.id));
    },

    // Al llegar reglas nuevas, la caja recalcula la venta en pantalla. Mientras aplicamos, no.
    getOrder() {
        return this._ygAplicando ? undefined : super.getOrder(...arguments);
    },

    async ygActualizarPrecios() {
        const guardado = JSON.parse(localStorage.getItem(this.ygClave) || "{}");
        const { ahora, sellos } = await this.data.call("pos.config", "yg_precios_sellos", [
            [this.config.id],
            guardado.desde || false,
        ]);
        const aplicados = guardado.aplicados || {};
        const enCaja = this.models["product.template"];
        const reglas = {};
        for (const r of this.models[REGLA].getAll()) {
            const t = r.raw.product_tmpl_id;
            if (t && sellos[t] && !(reglas[t] > r.raw.write_date)) {
                reglas[t] = r.raw.write_date;
            }
        }
        const pendientes = [];
        for (const [id, sello] of Object.entries(sellos)) {
            const t = enCaja.get(Number(id));
            if (!t || aplicados[id] === sello) {
                continue;
            }
            const local = [t.raw.write_date, reglas[id], ...t.product_variant_ids.map((p) => p.raw.write_date)]
                .filter(Boolean)
                .sort()
                .at(-1);
            // Mismo sello y sin borrados posteriores = ya está al día.
            if (local !== sello) {
                pendientes.push(Number(id));
            }
        }
        const actualizar = async (ids) => {
            const enVenta = [];
            for (let i = 0; i < ids.length; i += TANDA) {
                const tanda = ids.slice(i, i + TANDA);
                const datos = await this.data.call("pos.config", "yg_precios_datos", [[this.config.id], tanda]);
                const ocupados = this.ygEnVenta();
                const libres = tanda.filter((id) => !ocupados.has(id));
                enVenta.push(...tanda.filter((id) => ocupados.has(id)));
                await this.ygAplicar(libres, datos);
                libres.forEach((id) => (aplicados[id] = sellos[id]));
                await esperar(150);
            }
            return enVenta;
        };
        let faltan = await actualizar(pendientes);
        while (faltan.length) {
            const ocupados = this.ygEnVenta();
            if (faltan.some((id) => ocupados.has(id))) {
                await esperar(1000);
            } else {
                faltan = await actualizar(faltan);
            }
        }
        const desde = luxon.DateTime.fromSQL(ahora, { zone: "utc" })
            .minus({ minutes: MARGEN_MIN })
            .toFormat("yyyy-MM-dd HH:mm:ss");
        const vigentes = Object.fromEntries(Object.entries(aplicados).filter(([, s]) => s >= desde));
        localStorage.setItem(this.ygClave, JSON.stringify({ desde, aplicados: vigentes }));
        this.ygUltima = { ahora, cambiados: Object.keys(sellos).length, actualizados: pendientes.length };
        return this.ygUltima;
    },

    async ygAplicar(ids, crudo) {
        if (!ids.length) {
            return;
        }
        const lote = new Set(ids);
        const datos = {
            "product.template": crudo["product.template"].filter((r) => lote.has(r.id)),
            "product.product": crudo["product.product"].filter((r) => lote.has(r.product_tmpl_id)),
            [REGLA]: crudo[REGLA].filter((r) => !r.product_tmpl_id || lote.has(r.product_tmpl_id)),
        };
        const vivas = new Set(datos[REGLA].map((r) => r.id));
        const viejas = this.models[REGLA].filter((r) => lote.has(r.raw.product_tmpl_id) && !vivas.has(r.id));
        const idsViejas = viejas.map((r) => r.id);
        this._ygAplicando = true;
        try {
            this.models[REGLA].deleteMany(viejas, { silent: true });
            this.models.connectNewData(datos);
            reindexarProductos(this.models, lote);
        } finally {
            this._ygAplicando = false;
        }
        await this.data.synchronizeServerDataInIndexedDB(datos);
        if (idsViejas.length) {
            await this.data.deleteRecordsInIndexedDB(REGLA, idsViejas);
        }
    },
});
