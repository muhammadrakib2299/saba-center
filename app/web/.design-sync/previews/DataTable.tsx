import { useState } from "react";
import type { Column } from "tgsell-ui";
import {
  Button,
  CountryCell,
  DataTable,
  EmptyState,
  Icon,
  ICON,
  IconButton,
  money,
  Panel,
  PhoneCell,
  Pill,
  RelativeTime,
} from "tgsell-ui";

type Account = {
  id: number;
  phone: string;
  masked: string;
  iso: string;
  dial: string;
  state: string;
  health: string;
  worth: number | null;
  buyer: string | null;
  imported: string;
};

const HOUR = 3_600_000;
const ago = (hours: number) => new Date(Date.now() - hours * HOUR).toISOString();

const ACCOUNTS: Account[] = [
  { id: 1, phone: "998905550102", masked: "+998 90 ••• •• 02", iso: "UZ", dial: "+998", state: "sellable", health: "alive", worth: 55, buyer: "TG GET", imported: ago(3) },
  { id: 2, phone: "4915155501234", masked: "+49 151 •••• 1234", iso: "DE", dial: "+49", state: "sellable", health: "alive", worth: 140, buyer: "TG GET", imported: ago(5) },
  { id: 3, phone: "584125550134", masked: "+58 412 ••• 0134", iso: "VE", dial: "+58", state: "locked_2fa", health: "alive", worth: 62, buyer: "TG-LioN", imported: ago(26) },
  { id: 4, phone: "5511955501122", masked: "+55 11 •••• 1122", iso: "BR", dial: "+55", state: "offered", health: "alive", worth: 48, buyer: "TG-LioN", imported: ago(30) },
  { id: 5, phone: "6795550199", masked: "+679 ••• 0199", iso: "FJ", dial: "+679", state: "sellable", health: "unknown", worth: null, buyer: null, imported: ago(50) },
  { id: 6, phone: "2685550177", masked: "+268 ••• 0177", iso: "SZ", dial: "+268", state: "quarantined", health: "dead", worth: null, buyer: null, imported: ago(80) },
  { id: 7, phone: "447700900123", masked: "+44 7700 ••• 123", iso: "GB", dial: "+44", state: "sold", health: "alive", worth: 90, buyer: "TG GET", imported: ago(120) },
];

const COLUMNS: Column<Account>[] = [
  {
    key: "phone",
    header: "Number",
    width: "180px",
    pin: "left",
    required: true,
    value: (row) => row.phone,
    render: (row) => <PhoneCell phone={row.phone} masked={row.masked} dial={row.dial} />,
  },
  {
    key: "country",
    header: "Country",
    width: "150px",
    filter: "select",
    value: (row) => row.iso,
    render: (row) => <CountryCell iso={row.iso} dial={row.dial} />,
  },
  {
    key: "state",
    header: "State",
    width: "100px",
    filter: "select",
    value: (row) => row.state,
    render: (row) => <Pill value={row.state} />,
  },
  {
    key: "health",
    header: "Health",
    width: "90px",
    value: (row) => row.health,
    render: (row) => <Pill kind="liveness" value={row.health} />,
  },
  {
    key: "worth",
    header: "Worth",
    title: "Today's best price for the country, and who pays it",
    width: "130px",
    align: "right",
    value: (row) => row.buyer ?? "",
    sortValue: (row) => row.worth ?? -1,
    render: (row) =>
      row.worth === null ? (
        <span className="text-faint">no buyer</span>
      ) : (
        <span className="tabular-nums">
          {money(row.worth)} <span className="text-xs text-faint">{row.buyer}</span>
        </span>
      ),
    total: (rows) => <span className="font-semibold tabular-nums">{money(rows.reduce((sum, row) => sum + (row.worth ?? 0), 0))}</span>,
  },
  {
    key: "imported",
    header: "Imported",
    width: "100px",
    value: (row) => row.imported,
    render: (row) => <RelativeTime value={row.imported} />,
  },
];

/** Inventory's shape: quick tabs for the state, a pinned number column, ticked rows with the
 *  floating bulk bar, and a pinned actions column. The table fills its parent, so it sits in a
 *  Panel with a height. */
export const Inventory = () => {
  const [quick, setQuick] = useState("all");
  const [selected, setSelected] = useState<Set<string>>(new Set(["1", "2"]));
  const rows = quick === "all" ? ACCOUNTS : ACCOUNTS.filter((row) => row.state === quick);
  const count = (state: string) => ACCOUNTS.filter((row) => row.state === state).length;
  return (
    <div style={{ height: 440 }}>
      <Panel fill bodyClassName="p-0">
        <DataTable
          rows={rows}
          columns={COLUMNS}
          getKey={(row) => row.id}
          searchPlaceholder="Number, note or holder"
          quick={{
            value: quick,
            onChange: setQuick,
            options: [
              { value: "all", label: "All", count: ACCOUNTS.length },
              { value: "sellable", label: "Sellable", count: count("sellable") },
              { value: "locked_2fa", label: "2FA", count: count("locked_2fa") },
              { value: "sold", label: "Sold", count: count("sold") },
            ],
          }}
          selected={selected}
          onSelectedChange={setSelected}
          selectionActions={(ticked) => (
            <>
              <Button size="sm" variant="primary">
                <Icon.Sell size={12} {...ICON} />
                Sell {ticked.size}
              </Button>
              <Button size="sm">Verify</Button>
            </>
          )}
          actions={() => (
            <IconButton size="sm" label="More">
              <Icon.More size={14} {...ICON} />
            </IconButton>
          )}
          actionsWidth="56px"
        />
      </Panel>
    </div>
  );
};

type Sale = { id: number; buyer: string; iso: string; price: number; sold: string };
const SALES: Sale[] = [
  { id: 11, buyer: "TG GET", iso: "DE", price: 140, sold: ago(1) },
  { id: 12, buyer: "TG-LioN", iso: "VE", price: 62, sold: ago(2) },
  { id: 13, buyer: "TG GET", iso: "UZ", price: 55, sold: ago(4) },
];

/** A totals row: only columns with a `total` contribute, summed over the rows displayed. */
export const WithTotals = () => (
  <div style={{ height: 300 }}>
    <Panel fill bodyClassName="p-0">
      <DataTable
        rows={SALES}
        getKey={(row) => row.id}
        searchPlaceholder="Buyer or country"
        totals
        columns={[
          { key: "buyer", header: "Buyer", width: "120px", value: (row) => row.buyer, filter: "select" },
          { key: "country", header: "Country", width: "170px", value: (row) => row.iso, render: (row) => <CountryCell iso={row.iso} /> },
          {
            key: "price",
            header: "Quoted",
            width: "110px",
            align: "right",
            value: (row) => row.price,
            render: (row) => <span className="tabular-nums">{money(row.price)}</span>,
            total: (rows) => <span className="font-semibold tabular-nums">{money(rows.reduce((sum, row) => sum + row.price, 0))}</span>,
          },
          { key: "sold", header: "Sold", width: "110px", value: (row) => row.sold, render: (row) => <RelativeTime value={row.sold} /> },
        ]}
      />
    </Panel>
  </div>
);

/** A small embedded list: no toolbar, dense rows. */
export const Embedded = () => (
  <div style={{ height: 200 }}>
    <Panel title="Latest sales" fill bodyClassName="p-0">
      <DataTable
        rows={SALES}
        getKey={(row) => row.id}
        searchable={false}
        controls={false}
        filterPanel={false}
        dense
        columns={[
          { key: "buyer", header: "Buyer", width: "120px", value: (row) => row.buyer },
          { key: "country", header: "Country", width: "150px", value: (row) => row.iso, render: (row) => <CountryCell iso={row.iso} compact /> },
          { key: "price", header: "Price", width: "90px", align: "right", value: (row) => row.price, render: (row) => <span className="tabular-nums">{money(row.price)}</span> },
          { key: "sold", header: "Sold", width: "100px", value: (row) => row.sold, render: (row) => <RelativeTime value={row.sold} /> },
        ]}
      />
    </Panel>
  </div>
);

/** `empty` is drawn when there are no rows. */
export const Empty = () => (
  <div style={{ height: 240 }}>
    <Panel fill bodyClassName="p-0">
      <DataTable
        rows={[] as Account[]}
        columns={COLUMNS}
        getKey={(row) => row.id}
        empty={
          <EmptyState
            icon={<Icon.Inventory size={18} {...ICON} />}
            title="Nothing in Active Stock"
            hint="Import a delivery, or check 2FA Waiting for numbers that are nearly ready."
            compact
          />
        }
      />
    </Panel>
  </div>
);
