from decimal import Decimal

from lxml import etree

from app.modules.xml_import.handlers.base import BaseXMLHandler
from app.modules.xml_import.schemas.extract.base import BaseSchema
from app.modules.xml_import.schemas.nfe_55_schema import NFeSchema


class NFe55(BaseXMLHandler):
    def can_handle(self) -> bool:
        parser = etree.XMLParser(recover=True, remove_blank_text=True)
        root = etree.fromstring(self.xml_bytes, parser)

        model = root.xpath('//*[local-name()="ide"]/*[local-name()="mod"]')
        return bool(model and model[0].text == "55")

    def extract(self) -> BaseSchema:
        parser = etree.XMLParser(recover=True, remove_blank_text=True)
        root = etree.fromstring(self.xml_bytes, parser)

        def get_text(path: str) -> str | None:
            result = root.xpath(path)
            if not result:
                return None

            item = result[0]
            if hasattr(item, "text"):
                return item.text
            return str(item)

        def to_decimal(value: str | None) -> Decimal | None:
            if value is None or value == "":
                return None
            return Decimal(value)

        chave = get_text(
            '//*[local-name()="protNFe"]/*[local-name()="infProt"]/*[local-name()="chNFe"]'
        ) or (
            (root.xpath('//*[local-name()="infNFe"]/@Id') or [None])[0] or ""
        ).replace("NFe", "")

        itens = []
        dets = root.xpath('//*[local-name()="det"]')

        for det in dets:

            def det_text(path: str) -> str | None:
                result = det.xpath(path)
                if not result:
                    return None
                item = result[0]
                if hasattr(item, "text"):
                    return item.text
                return str(item)

            item_data = {
                "linha": int(det.get("nItem")) if det.get("nItem") else None,
                "codigo_produto": det_text('./*[local-name()="prod"]/*[local-name()="cProd"]'),
                "ean": det_text('./*[local-name()="prod"]/*[local-name()="cEAN"]'),
                "descricao": det_text(
                    './*[local-name()="prod"]/*[local-name()="xProd"]'
                ),
                "codigo": det_text('./*[local-name()="prod"]/*[local-name()="NCM"]'),
                "cest": det_text('./*[local-name()="prod"]/*[local-name()="CEST"]'),
                "cfop": det_text('./*[local-name()="prod"]/*[local-name()="CFOP"]'),
                "unidade": det_text('./*[local-name()="prod"]/*[local-name()="uCom"]'),
                "quantidade": to_decimal(
                    det_text('./*[local-name()="prod"]/*[local-name()="qCom"]')
                ),
                "valor_unitario": to_decimal(
                    det_text('./*[local-name()="prod"]/*[local-name()="vUnCom"]')
                ),
                "valor_total": to_decimal(
                    det_text('./*[local-name()="prod"]/*[local-name()="vProd"]')
                ),
            }

            itens.append(item_data)

        data = {
            "tipo_documento": "NFE",
            "modelo": get_text('//*[local-name()="ide"]/*[local-name()="mod"]'),
            "chave_nfe": chave,
            "numero_nfe": get_text('//*[local-name()="ide"]/*[local-name()="nNF"]'),
            "serie_nfe": get_text('//*[local-name()="ide"]/*[local-name()="serie"]'),
            "data_emissao": get_text('//*[local-name()="ide"]/*[local-name()="dhEmi"]'),
            "valor_total_nfe": to_decimal(
                get_text(
                    '//*[local-name()="total"]/*[local-name()="ICMSTot"]/*[local-name()="vNF"]'
                )
            ),
            "observacoes": get_text(
                '//*[local-name()="infAdic"]/*[local-name()="infCpl"]'
            ),
            "cnpj_emissor": get_text('//*[local-name()="emit"]/*[local-name()="CNPJ"]'),
            "razao_social_emissor": get_text(
                '//*[local-name()="emit"]/*[local-name()="xNome"]'
            ),
            "uf_emissor": get_text(
                '//*[local-name()="emit"]/*[local-name()="enderEmit"]/*[local-name()="UF"]'
            ),
            "uf_destinatario": get_text(
                '//*[local-name()="dest"]/*[local-name()="enderDest"]/*[local-name()="UF"]'
            ),
            "cnpj_destinatario": get_text(
                '//*[local-name()="dest"]/*[local-name()="CNPJ"]'
            )
            or get_text('//*[local-name()="dest"]/*[local-name()="CPF"]'),
            "razao_social_destinatario": get_text(
                '//*[local-name()="dest"]/*[local-name()="xNome"]'
            ),
            "itens": itens,
        }
        return NFeSchema.from_extracted_data(data)
