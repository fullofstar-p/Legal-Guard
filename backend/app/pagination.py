import math
from typing import Any, List, Tuple


def paginate_query(query, page: int = 1, page_size: int = 10) -> Tuple[List[Any], dict]:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    total = query.count()
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    if page > total_pages:
        page = total_pages
    items = query.offset((page - 1) * page_size).limit(page_size).all()
    meta = {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }
    return items, meta
