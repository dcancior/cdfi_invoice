# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import format_amount

GRUPOS_SALDO_FAVOR = 'account.group_account_invoice,account.group_account_readonly'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    saldo_favor_cliente = fields.Monetary(
        string='Saldo a favor del cliente',
        currency_field='saldo_favor_currency_id',
        compute='_compute_saldo_favor_cliente',
        groups=GRUPOS_SALDO_FAVOR,
    )
    saldo_favor_pagos = fields.Integer(
        string='Pagos con saldo a favor',
        compute='_compute_saldo_favor_cliente',
        groups=GRUPOS_SALDO_FAVOR,
    )
    saldo_favor_detalle = fields.Html(
        string='Detalle del saldo a favor',
        compute='_compute_saldo_favor_cliente',
        sanitize=False,
        groups=GRUPOS_SALDO_FAVOR,
    )
    saldo_favor_currency_id = fields.Many2one(
        'res.currency',
        string='Moneda del saldo a favor',
        related='company_id.currency_id',
        groups=GRUPOS_SALDO_FAVOR,
    )

    @api.depends('partner_id', 'company_id')
    def _compute_saldo_favor_cliente(self):
        """Lee la misma consulta del menú Clientes con saldo a favor, para que el
        aviso de la cotización y el menú siempre den el mismo número. Junta las
        empresas con el mismo RFC y desglosa el saldo por RFC, porque cada pago
        solo se puede aplicar a facturas de su mismo RFC."""
        for order in self:
            order.saldo_favor_cliente = 0.0
            order.saldo_favor_pagos = 0
            order.saldo_favor_detalle = False
        for order in self.filtered('partner_id'):
            renglones = self.env['saldo.favor.cliente'].search([
                ('partner_id', 'in', order.partner_id._empresas_mismo_rfc().ids),
                ('company_id', '=', order.company_id.id),
            ])
            if not renglones:
                continue
            order.saldo_favor_cliente = sum(renglones.mapped('saldo_favor'))
            order.saldo_favor_pagos = len(renglones)

            por_rfc = {}
            for r in renglones:
                grupo = por_rfc.setdefault(r.rfc or '', {'contactos': [], 'saldo': 0.0, 'pagos': 0})
                if r.contacto_id.name not in grupo['contactos']:
                    grupo['contactos'].append(r.contacto_id.name)
                grupo['saldo'] += r.saldo_favor
                grupo['pagos'] += 1
            moneda = order.company_id.currency_id
            items = Markup('').join(
                Markup('<li>A nombre de <b>%s</b> (%s): <b>%s</b> en %s pago(s)</li>') % (
                    ', '.join(g['contactos']),
                    Markup('RFC %s') % rfc if rfc else Markup('<i>sin RFC</i>'),
                    format_amount(self.env, g['saldo'], moneda),
                    g['pagos'],
                )
                for rfc, g in sorted(por_rfc.items())
            )
            order.saldo_favor_detalle = Markup(
                '<ul class="mb-0 ps-4">%s</ul>'
                '<div class="text-muted" style="font-size:.9em;">Cada pago solo se puede aplicar '
                'a facturas de su mismo RFC.</div>') % items

    def action_ver_saldo_favor_cliente(self):
        self.ensure_one()
        partner = self.partner_id.commercial_partner_id
        action = self.env['ir.actions.act_window']._for_xml_id(
            'cdfi_invoice.action_saldo_favor_cliente')
        action['name'] = 'Saldo a favor de %s' % partner.display_name
        action['domain'] = [('partner_id', 'in', self.partner_id._empresas_mismo_rfc().ids),
                            ('company_id', '=', self.company_id.id)]
        action['context'] = {'default_partner_id': partner.id}
        return action
