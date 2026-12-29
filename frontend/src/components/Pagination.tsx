import { ChevronLeft, ChevronRight } from 'lucide-react';

interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
  pageSizeOptions?: number[];
  unitLabel?: string;
  onPageChange: (nextPage: number) => void;
  onPageSizeChange?: (nextSize: number) => void;
  compact?: boolean;
}

export function Pagination({
  page,
  pageSize,
  total,
  totalPages,
  pageSizeOptions = [5, 10, 20, 50],
  unitLabel = '条',
  onPageChange,
  onPageSizeChange,
  compact = false,
}: PaginationProps) {
  if (total === 0) return null;

  const safeTotalPages = Math.max(1, totalPages);
  const pages: Array<number | 'ellipsis'> = [];
  if (safeTotalPages <= 7) {
    for (let i = 1; i <= safeTotalPages; i++) pages.push(i);
  } else {
    pages.push(1);
    if (page > 3) pages.push('ellipsis');
    const start = Math.max(2, page - 1);
    const end = Math.min(safeTotalPages - 1, page + 1);
    for (let i = start; i <= end; i++) pages.push(i);
    if (page < safeTotalPages - 2) pages.push('ellipsis');
    pages.push(safeTotalPages);
  }

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-3 ${
        compact ? 'pt-2.5 text-[11px]' : 'px-5 py-3 border-t border-slate-200 bg-slate-50/70 text-xs'
      } text-slate-600`}
    >
      <div className="flex items-center gap-2.5">
        <span>
          共 <strong className="text-slate-900">{total}</strong> {unitLabel} · 第{' '}
          <strong className="text-slate-900">{page}</strong> / {safeTotalPages} 页
        </span>
        {onPageSizeChange && (
          <select
            value={pageSize}
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700 focus:outline-none focus:ring-1 focus:ring-blue-500"
          >
            {pageSizeOptions.map((sz) => (
              <option key={sz} value={sz}>
                {sz} {unitLabel}/页
              </option>
            ))}
          </select>
        )}
      </div>

      <div className="flex items-center gap-1">
        <button
          type="button"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          className="inline-flex items-center gap-0.5 px-2 py-1 rounded-md border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed text-slate-700"
        >
          <ChevronLeft className="w-3.5 h-3.5" />
          上一页
        </button>

        {pages.map((p, idx) =>
          p === 'ellipsis' ? (
            <span key={`el-${idx}`} className="px-1.5 text-slate-400">
              ...
            </span>
          ) : (
            <button
              key={p}
              type="button"
              onClick={() => onPageChange(p)}
              className={`min-w-[28px] px-2 py-1 rounded-md border font-medium transition-colors ${
                p === page
                  ? 'bg-blue-600 text-white border-blue-600 shadow-sm'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
              }`}
            >
              {p}
            </button>
          )
        )}

        <button
          type="button"
          disabled={page >= safeTotalPages}
          onClick={() => onPageChange(page + 1)}
          className="inline-flex items-center gap-0.5 px-2 py-1 rounded-md border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-40 disabled:cursor-not-allowed text-slate-700"
        >
          下一页
          <ChevronRight className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
}
