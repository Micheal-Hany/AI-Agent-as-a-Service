"""TEMPLATE (not imported). Copy per query after we have the REAL schema.

from datetime import date
from pydantic import BaseModel
from ..registry import capability
from ..executor import run_query

class In(BaseModel):
    customer_id: int
    from_date: date
    to_date: date

class Row(BaseModel):          # only these columns ever leave the backend
    month: date
    net_sales: float
    orders: int

SQL = '''
  select date_trunc('month', o.order_date)::date as month, ...
  from ... where o.customer_id = :customer_id and o.order_date >= :from_date and o.order_date < :to_date
  group by 1 order by 1
'''

@capability("get_monthly_customer_sales", "Monthly net sales for one customer (by id).", In, Row)
async def handler(ctx, p: In):
    return await run_query(SQL, p.model_dump())
"""
