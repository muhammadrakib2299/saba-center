import { CountryCell, money, PriceHeat } from "tgsell-ui";

const BUYERS = ["TG GET", "TG-LioN", "NewOne"];
const PRICES: { iso: string; cents: (number | null)[] }[] = [
  { iso: "DE", cents: [140, 125, null] },
  { iso: "VE", cents: [48, 62, 55] },
  { iso: "UZ", cents: [55, 40, 52] },
  { iso: "GB", cents: [90, 90, 70] },
];

/** A buyer-by-country matrix: the best price in each row is stamped green, prices within 15%
 *  of it stay in ink, the rest fall back to muted. */
export const Matrix = () => (
  <div className="panel overflow-hidden" style={{ maxWidth: 520 }}>
    <table className="w-full border-collapse text-sm">
      <thead className="thead">
        <tr>
          <th className="border-b border-line px-3 py-2 text-left">Country</th>
          {BUYERS.map((buyer) => (
            <th key={buyer} className="border-b border-line px-3 py-2 text-right">
              {buyer}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {PRICES.map((row) => {
          const best = Math.max(...row.cents.map((value) => value ?? 0));
          return (
            <tr key={row.iso} className="border-b border-line last:border-0">
              <td className="px-3 py-1.5">
                <CountryCell iso={row.iso} compact />
              </td>
              {row.cents.map((value, index) => (
                <td key={BUYERS[index]} className="px-3 py-1.5 text-right">
                  <PriceHeat value={value} best={best}>
                    {value === null ? "—" : money(value)}
                  </PriceHeat>
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  </div>
);
