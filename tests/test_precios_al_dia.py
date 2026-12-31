from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'precios_al_dia')
class TestPreciosAlDia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmpl, cls.otro = cls.env['product.template'].create([
            {'name': n, 'standard_price': 100, 'available_in_pos': True} for n in ('A', 'B')])
        cls.lista, cls.ajena = cls.env['product.pricelist'].create([{'name': 'De la caja'}, {'name': 'Ajena'}])
        cls.regla = cls._regla(cls.lista, cls.tmpl)
        cls.config = cls.env['pos.config'].create({
            'name': 'Caja', 'use_pricelist': True, 'available_pricelist_ids': [(6, 0, cls.lista.ids)],
            'pricelist_id': cls.lista.id})
        cls.env.flush_all()
        # Todo lo anterior «viejo»: así sólo aparece lo que cambia cada prueba.
        for tabla in ('product_template', 'product_product', 'product_pricelist_item'):
            cls.env.cr.execute(f"UPDATE {tabla} SET write_date = '2020-01-01'")
        cls.env.invalidate_all()
        cls.desde = '2021-01-01 00:00:00'

    @classmethod
    def _regla(cls, lista, tmpl):
        return cls.env['product.pricelist.item'].create({
            'pricelist_id': lista.id, 'applied_on': '1_product', 'product_tmpl_id': tmpl.id,
            'compute_price': 'markup', 'base': 'standard_price', 'price_discount': -100})

    def _cambiados(self):
        return set(self.config.yg_precios_sellos(self.desde)['sellos'])

    def test_sin_cambios(self):
        self.assertFalse(self._cambiados())

    def test_cambia_regla(self):
        self.regla.price_discount = -150
        self.assertEqual(self._cambiados(), {self.tmpl.id})

    def test_cambia_costo(self):
        self.otro.standard_price = 120
        self.assertEqual(self._cambiados(), {self.otro.id})

    def test_borra_regla(self):
        self.regla.unlink()
        self.assertEqual(self._cambiados(), {self.tmpl.id})
        ids = {r['product_tmpl_id'] for r in self.config.yg_precios_datos(self.tmpl.ids)['product.pricelist.item']}
        self.assertNotIn(self.tmpl.id, ids)

    def test_lista_que_la_caja_no_usa(self):
        self._regla(self.ajena, self.otro)
        self.assertFalse(self._cambiados())

    def test_datos_con_usuario_de_caja(self):
        cajero = self.env['res.users'].create({
            'name': 'Cajero', 'login': 'cajero_precios',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, self.env.ref('point_of_sale.group_pos_user').id])]})
        config = self.config.with_user(cajero)
        self.regla.price_discount = -150
        self.assertIn(self.tmpl.id, config.yg_precios_sellos(self.desde)['sellos'])
        datos = config.yg_precios_datos(self.tmpl.ids)
        self.assertEqual([r['id'] for r in datos['product.pricelist.item'] if r['product_tmpl_id'] == self.tmpl.id], self.regla.ids)
        self.assertIn('write_date', datos['product.pricelist.item'][0])
        self.assertTrue(fields.Datetime.to_datetime(config.yg_precios_sellos()['ahora']))
