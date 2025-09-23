import base64
import requests
from odoo import models, fields, _
from odoo.exceptions import UserError

class AccountMove(models.Model):
    _inherit = "account.move"

    sicofi_uuid = fields.Char(string="UUID Sicofi", readonly=True, copy=False)

    def _sicofi_client(self):
        ICP = self.env['ir.config_parameter'].sudo()
        return {
            "base": (ICP.get_param('sicofi.api.base_url') or '').rstrip('/'),
            "user": ICP.get_param('sicofi.api.user') or '',
            "pwd":  ICP.get_param('sicofi.api.password') or '',
            "timeout": int(ICP.get_param('sicofi.timeout') or '30'),
            "path_stamp":  (ICP.get_param('sicofi.api.path_stamp')  or 'CFDI40/Timbrar').lstrip('/'),
            "path_cancel": (ICP.get_param('sicofi.api.path_cancel') or 'CFDI40/Cancelar').lstrip('/'),
        }

    def action_sicofi_stamp(self):
        for move in self:
            if move.move_type not in ('out_invoice', 'out_refund'):
                raise UserError(_("Sólo aplica a facturas/NC de cliente."))
            if move.state != 'posted':
                raise UserError(_("La factura debe estar contabilizada."))

            cfg = move._sicofi_client()
            if not (cfg["base"] and cfg["user"] and cfg["pwd"]):
                raise UserError(_("Faltan credenciales/base_url de Sicofi."))

            # Variante A: enviar XML (si tu PAC acepta XMLBase64)
            xml_to_sign = move._l10n_mx_edi_create_cfdi_values()['cfdi']
            payload = {
                "Usuario": cfg["user"],
                "Contrasena": cfg["pwd"],
                "XMLBase64": base64.b64encode(xml_to_sign.encode("utf-8")).decode("ascii"),
            }
            url = f'{cfg["base"]}/{cfg["path_stamp"]}'
            resp = requests.post(url, json=payload, timeout=cfg["timeout"])
            try:
                data = resp.json()
            except Exception:
                raise UserError(_("Error Sicofi HTTP %s: %s") % (resp.status_code, resp.text[:500]))

            uuid   = data.get("UUID") or data.get("uuid")
            xml_b64 = data.get("XMLBase64") or data.get("xmlBase64")
            pdf_b64 = data.get("PDFBase64") or data.get("pdfBase64")

            if uuid:
                move.sudo().write({"sicofi_uuid": uuid})

            atts = []
            if xml_b64:
                atts.append((f"cfdi_{move.name}.xml", base64.b64decode(xml_b64), "application/xml"))
            if pdf_b64:
                atts.append((f"cfdi_{move.name}.pdf", base64.b64decode(pdf_b64), "application/pdf"))

            move.message_post(body=_("CFDI timbrado por Sicofi. UUID: %s") % (uuid or "—"), attachments=atts)
        return True

    def action_sicofi_cancel(self, motivo="02", uuid_a_sustituir=None):
        for move in self:
            if not move.sicofi_uuid:
                raise UserError(_("No hay UUID Sicofi en esta factura."))

            cfg = move._sicofi_client()
            payload = {
                "Usuario": cfg["user"],
                "Contrasena": cfg["pwd"],
                "UUID": move.sicofi_uuid,
                "Motivo": motivo,
                "UUIDSustitucion": uuid_a_sustituir or "",
            }
            url = f'{cfg["base"]}/{cfg["path_cancel"]}'
            resp = requests.post(url, json=payload, timeout=cfg["timeout"])
            if resp.status_code >= 300:
                raise UserError(_("Error Sicofi %s: %s") % (resp.status_code, resp.text[:400]))

            # Si el PAC devuelve acuse en base64, adjúntalo
            try:
                data = resp.json()
                acuse_b64 = data.get("AcuseBase64") or data.get("acuseBase64")
                if acuse_b64:
                    move.message_post(
                        body=_("Cancelación CFDI Sicofi (motivo %s).") % motivo,
                        attachments=[(f"acuse_cancel_{move.name}.xml",
                                      base64.b64decode(acuse_b64),
                                      "application/xml")]
                    )
            except Exception:
                pass
        return True

