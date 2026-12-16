from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.database import Base
from models.member import Member


class UniteBirthday(Base):
    """One birthday in an annual UNITE roster, separate from group membership."""

    __tablename__ = "unite_birthdays"

    year: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), primary_key=True)
    planner_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    day: Mapped[int]
    month: Mapped[int]

    member: Mapped[Member] = relationship(foreign_keys=[member_id], lazy="joined")
    planner: Mapped[Member] = relationship(foreign_keys=[planner_id], lazy="joined")
