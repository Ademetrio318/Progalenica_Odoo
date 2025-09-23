from odoo import models, fields

class AccountMove(models.Model):
    _inherit = "account.move"

    sicofi_uuid = fields.Char(string="UUID Sicofi", readonly=True, copy=False)
