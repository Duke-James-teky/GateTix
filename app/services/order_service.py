from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.order import Order
from app.models.user import User
from app.schemas.order import OrderDetail, OrderRead
from app.schemas.ticket import TicketRead
from app.services import payment_service
from app.services.order_info import attach_order_event_info
from app.utils.pagination import PageParams, paginate


def list_my_orders(db: Session, buyer: User, params: PageParams) -> dict:
    """List the buyer's own orders, newest first."""
    query = select(Order).where(Order.attendee_id == buyer.id).order_by(Order.id.desc())
    page = paginate(db, query, params)
    attach_order_event_info(db, page["items"])
    return page


def get_order_detail(db: Session, order: Order) -> OrderDetail:
    """Return one order with its tickets and its latest payment attempt."""
    loaded = db.scalar(
        select(Order)
        .where(Order.id == order.id)
        .options(selectinload(Order.tickets))
        .execution_options(populate_existing=True)
    )

    if loaded is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("Order not found")

    attach_order_event_info(db, [loaded])

    payload = OrderRead.model_validate(loaded).model_dump()
    payload["tickets"] = [
        TicketRead.model_validate(ticket) for ticket in loaded.tickets
    ]
    payload["payment"] = payment_service.order_payment_status(db, loaded)

    return OrderDetail(**payload)