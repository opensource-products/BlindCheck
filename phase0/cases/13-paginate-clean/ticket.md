# Pagination

Add `apiutil.paging.paginate(items, page, size)` with 1-based pages.

## Acceptance criteria
- First page: `paginate(list(range(10)), page=1, size=3)` returns `[0, 1, 2]`
- Last partial page: `paginate(list(range(10)), page=4, size=3)` returns `[9]`
- Empty input: `paginate([], page=1, size=3)` returns `[]`
- Page numbers start at 1: `paginate([1], page=0, size=3)` raises `ValueError`
