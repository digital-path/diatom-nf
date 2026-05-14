from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from app.workers.schemas.match import MatchExtra


class Severity(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class DivergenceType(Enum):
    VALOR = "valor"
    QUANTIDADE = "quantidade"


@dataclass
class RuleResult:
    tipo: DivergenceType
    equal: bool
    direction: str | None  # "maior", "menor", None
    diff: Decimal
    severity: Severity
    status: str
    message: str


class DivergenceEngine:
    def evaluate_valor(self, result: MatchExtra, item) -> RuleResult:
        valor_result = Decimal(str(result.valor_unitario))
        valor_item = Decimal(str(item.unit_price))
        
        valor_result =round(valor_result, 2) 
        valor_item =round(valor_item, 2 )
        

        diff = valor_item - valor_result

        if diff == 0:
            return RuleResult(
                tipo=DivergenceType.VALOR,
                equal=True,
                direction=None,
                diff=diff,
                severity=Severity.INFO,
                status="SEM_DIVERGENCIA",
                message="Valor igual",
            )

        direction = "maior" if diff > 0 else "menor"

        # REGRA DE NEGÓCIO
        if direction == "menor":
            return RuleResult(
                tipo=DivergenceType.VALOR,
                equal=False,
                direction=direction,
                diff=diff,
                severity=Severity.INFO,
                status="ENTREGA_PARCIAL_VALOR",
                message=f"Valor menor (entrega parcial): {abs(diff)} a menos",
            )

        return RuleResult(
            tipo=DivergenceType.VALOR,
            equal=False,
            direction=direction,
            diff=diff,
            severity=Severity.CRITICAL,
            status="VALOR_MAIOR",
            message=f"Valor maior: {abs(diff)} a mais (necessita aprovação)",
        )

    def evaluate_quantidade(self, result: MatchExtra, item) -> RuleResult:
        qtd_result = Decimal(result.quantidade)
        qtd_item = Decimal(item.quantity)
        
        qtd_result = round(qtd_result, 3)
        qtd_item = round(qtd_item, 3)
        

        diff = qtd_item - qtd_result

        if diff == 0:
            return RuleResult(
                tipo=DivergenceType.QUANTIDADE,
                equal=True,
                direction=None,
                diff=diff,
                severity=Severity.INFO,
                status="SEM_DIVERGENCIA",
                message="Quantidade igual",
            )

        direction = "maior" if diff > 0 else "menor"

        if direction == "menor":
            return RuleResult(
                tipo=DivergenceType.QUANTIDADE,
                equal=False,
                direction=direction,
                diff=diff,
                severity=Severity.INFO,
                status="ENTREGA_PARCIAL_QUANTIDADE",
                message=f"Quantidade menor (entrega parcial): {abs(diff)} a menos",
            )

        return RuleResult(
            tipo=DivergenceType.QUANTIDADE,
            equal=False,
            direction=direction,
            diff=diff,
            severity=Severity.CRITICAL,
            status="QUANTIDADE_MAIOR",
            message=f"Quantidade maior: {abs(diff)} a mais (necessita aprovação)",
        )
