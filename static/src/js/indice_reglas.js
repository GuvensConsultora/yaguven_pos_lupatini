/**
 * Índice de reglas de cada lista, rearmado desde las reglas que están en memoria.
 *
 * No se usa `lista.item_ids`: la lista guardada en el navegador puede traer una copia vieja y las reglas nuevas
 * quedarían afuera (el producto caería a la regla general = costo). Si hay dos reglas para el mismo producto y
 * cantidad gana la más nueva, igual que en Ventas (`_order` termina en `id desc`).
 */
import { ProductPricelist } from "@point_of_sale/app/models/product_pricelist";
import { patch } from "@web/core/utils/patch";

const REGLA = "product.pricelist.item";

export function reindexarListas(models, listas = models["product.pricelist"].getAll()) {
    const porLista = new Map(listas.map((l) => [l.id, []]));
    for (const regla of models[REGLA].getAll()) {
        porLista.get(regla.raw.pricelist_id)?.push(regla);
    }
    for (const lista of listas) {
        lista.rulesByProductId = {};
        lista.rulesByTmplId = {};
        lista.uiState.generalRulesIdsByCateg = {};
        lista.uiState.generalRulesIds = {};
        porLista
            .get(lista.id)
            .sort((x, y) => y.id - x.id)
            .forEach((regla, i) => lista.addRuleIndex(regla, i));
    }
}

/** Lo mismo, sólo para algunos productos: con listas grandes, rearmar todo en cada tanda se nota. */
export function reindexarProductos(models, tmplIds) {
    const listas = models["product.pricelist"].getAll();
    const reglas = models[REGLA].filter((r) => tmplIds.has(r.raw.product_tmpl_id)).sort((x, y) => y.id - x.id);
    for (const lista of listas) {
        for (const id of tmplIds) {
            delete lista.rulesByTmplId[id];
            for (const p of models["product.template"].get(id)?.product_variant_ids || []) {
                delete lista.rulesByProductId[p.id];
            }
        }
    }
    const porId = new Map(listas.map((l) => [l.id, l]));
    reglas.forEach((r, i) => porId.get(r.raw.pricelist_id)?.addRuleIndex(r, i));
}

// La lista vuelve a llegar (presupuesto traído acá o en la otra computadora de la caja) y su `setup()` vacía el
// índice: se rearma ahí mismo, antes de que la caja recalcule la orden abierta.
patch(ProductPricelist.prototype, {
    setup() {
        super.setup(...arguments);
        reindexarListas(this.models, [this]);
    },
    addRuleIndex(item, index) {
        const { product_id, product_tmpl_id } = item.raw;
        const ya = product_id ? this.rulesByProductId[product_id] : this.rulesByTmplId[product_tmpl_id];
        if (!ya?.includes(item)) {
            super.addRuleIndex(...arguments);
        }
    },
});
