# -*- coding: utf-8 -*-
from odoo import models
from odoo.osv import expression
from odoo.tools.translate import code_translations

RFC_GENERICOS = ('XAXX010101000', 'XEXX010101000')


def _rfc(vat):
    return (vat or '').strip().upper()


def rfc_efectivo(partner):
    """RFC con el que se factura a este contacto: el suyo o, si no tiene, el
    de su empresa."""
    return _rfc(partner.vat) or _rfc(partner.commercial_partner_id.vat)


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _empresas_mismo_rfc(self):
        """Empresas que el aviso de saldo a favor revisa para este contacto.

        Odoo junta a cada contacto con su empresa (commercial_partner_id).
        Aquí además se juntan las empresas dadas de alta más de una vez con el
        mismo RFC, por ejemplo un duplicado marcado como empresa debajo de la
        original. Los RFC genéricos no juntan nada, porque los comparten
        clientes que no tienen relación entre sí.
        """
        empresas = self.commercial_partner_id
        rfcs = {_rfc(vat) for vat in empresas.mapped('vat')} - {''} - set(RFC_GENERICOS)
        if not rfcs:
            return empresas
        dominio = expression.OR([[('vat', '=ilike', rfc)] for rfc in rfcs])
        mismas = self.with_context(active_test=False).search(dominio).commercial_partner_id
        return empresas | mismas.filtered(lambda p: _rfc(p.vat) in rfcs)


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _compute_payments_widget_to_reconcile_info(self):
        """El botón AGREGAR ofrece solo pagos del mismo RFC que la factura.

        Un pago registrado a una razón social no puede liquidar la factura de
        otra: el complemento de pago no cuadraría y el estado de cuenta de cada
        RFC tampoco. Por eso:
        - Se quitan los pagos que Odoo ofrece y son de otro RFC (Odoo junta por
          empresa, y aquí un contacto hijo suele ser otra razón social).
        - Se agregan los pagos de contactos con el mismo RFC que Odoo no
          ofrece: contactos hijos (cdfi_invoice registra el pago al hijo) y
          empresas duplicadas con el mismo RFC.
        Los RFC genéricos no juntan pagos de otros contactos.
        """
        super()._compute_payments_widget_to_reconcile_info()
        Line = self.env['account.move.line']
        for move in self:
            if move.state != 'posted' \
                    or move.payment_state not in ('not_paid', 'partial') \
                    or not move.is_invoice(include_receipts=True):
                continue
            rfc = rfc_efectivo(move.partner_id)
            if not rfc:
                continue

            widget = move.invoice_outstanding_credits_debits_widget or {}
            ofrecidas = Line.browse([item['id'] for item in widget.get('content', [])])
            otro_rfc = ofrecidas.filtered(
                lambda l: rfc_efectivo(l.partner_id) and rfc_efectivo(l.partner_id) != rfc)
            content = [item for item in widget.get('content', []) if item['id'] not in otro_rfc.ids]

            if rfc not in RFC_GENERICOS:
                pay_term_lines = move.line_ids.filtered(
                    lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable'))
                domain = [
                    ('account_id', 'in', pay_term_lines.account_id.ids),
                    ('parent_state', '=', 'posted'),
                    ('id', 'not in', ofrecidas.ids),
                    ('reconciled', '=', False),
                    '|', ('amount_residual', '!=', 0.0), ('amount_residual_currency', '!=', 0.0),
                    ('balance', '<', 0.0) if move.is_inbound() else ('balance', '>', 0.0),
                    '|', ('partner_id.vat', '=ilike', rfc),
                    '&', ('partner_id.vat', 'in', [False, '']),
                    ('partner_id.commercial_partner_id.vat', '=ilike', rfc),
                ]
                for line in Line.search(domain):
                    if line.currency_id == move.currency_id:
                        amount = abs(line.amount_residual_currency)
                    else:
                        amount = line.company_currency_id._convert(
                            abs(line.amount_residual), move.currency_id, move.company_id, line.date)
                    if move.currency_id.is_zero(amount):
                        continue
                    content.append({
                        # Se agrega el contacto para que se vea de quién es el pago.
                        'journal_name': '%s (%s)' % (line.ref or line.move_id.name, line.partner_id.name),
                        'amount': amount,
                        'currency_id': move.currency_id.id,
                        'id': line.id,
                        'move_id': line.move_id.id,
                        'date': line.date.isoformat(),
                        'account_payment_id': line.payment_id.id,
                    })

            if content == widget.get('content', []):
                continue
            if not content:
                move.invoice_outstanding_credits_debits_widget = False
                move.invoice_has_outstanding = False
                continue
            if not widget:
                titulo = 'Outstanding credits' if move.is_inbound() else 'Outstanding debits'
                traducciones = code_translations.get_python_translations('account', self.env.lang or 'en_US')
                widget = {'outstanding': True, 'move_id': move.id, 'title': traducciones.get(titulo, titulo)}
            move.invoice_outstanding_credits_debits_widget = dict(widget, content=content)
            move.invoice_has_outstanding = True
