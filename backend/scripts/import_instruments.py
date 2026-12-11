"""Import operator-verified exchange metadata into the local research account."""
import argparse
from pathlib import Path

from pydantic import TypeAdapter
from sqlalchemy import delete, select

from app.db import engine
from app.planning_db import Instrument, Plan, Reservation
from app.planning_store import audit, write
from app.planning_types import ReferenceInstrument


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    references = TypeAdapter(list[ReferenceInstrument]).validate_json(args.file.read_text())
    if len({item.symbol for item in references}) != len(references):
        parser.error("duplicate instrument codes")
    with write(engine) as (db, now):
        for reference in references:
            item = reference.model_dump(mode="json")
            old = db.get(Instrument, reference.symbol)
            if old and all(getattr(old, key) == value for key, value in item.items()):
                continue
            db.merge(Instrument(**item))
            audit(db, "IMPORT_DAILY_REFERENCE", "instrument", reference.symbol, item, now)
            for plan in db.scalars(select(Plan).where(Plan.symbol == reference.symbol, Plan.status == "VALIDATED")):
                db.execute(delete(Reservation).where(Reservation.plan_id == plan.id))
                plan.status = "DRAFT"
                plan.revision += 1
                plan.updated_at = now.isoformat()
                audit(db, "REQUIRE_REVALIDATION", "plan", plan.id, {"reason": "证券参考数据更新"}, now)
    print(f"Processed {len(references)} instrument references")


if __name__ == "__main__":
    main()
