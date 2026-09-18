import { useState } from "react";
import { Pagination } from "tgsell-ui";

export const WithRowsPerPage = () => {
  const [page, setPage] = useState(2);
  const [size, setSize] = useState(50);
  const total = 1204;
  return (
    <div className="border-t border-line bg-sunken px-3 py-1.5 text-xs text-muted">
      <Pagination
        page={page}
        pages={Math.ceil(total / size)}
        total={total}
        onPage={setPage}
        pageSize={size}
        onPageSize={setSize}
        unit="account"
      />
    </div>
  );
};

export const FirstPage = () => {
  const [page, setPage] = useState(1);
  return (
    <div className="border-t border-line bg-sunken px-3 py-1.5 text-xs text-muted">
      <Pagination page={page} pages={3} total={120} onPage={setPage} pageSize={50} unit="sale" />
    </div>
  );
};
