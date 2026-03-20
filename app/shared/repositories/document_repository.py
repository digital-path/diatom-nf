from sqlalchemy import select

from app.shared.models.tracking import DocumentCounterModel
from app.shared.util import default_utc_now


class DocumentCounterRepository:
    def __init__(self, session):
        self.session = session

    async def generate_quotation_code(self) -> str:
        year = default_utc_now().year

        stmt = (
            select(DocumentCounterModel)
            .where(DocumentCounterModel.year == year)
            .with_for_update()
        )

        result = await self.session.execute(stmt)
        counter = result.scalar_one_or_none()

        if counter is None:
            counter = DocumentCounterModel(year=year, last_number=1)
            self.session.add(counter)
            number = 1
        else:
            counter.last_number += 1
            number = counter.last_number

        return f"NF-{year}-{number:06d}"
